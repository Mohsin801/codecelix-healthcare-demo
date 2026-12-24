"""The clinic's practice management system (PMS), behind an interface.

The demo uses MockPMS on our own PostgreSQL. A real system such as Cliniko would be another
class with the same methods.
"""

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Protocol
from zoneinfo import ZoneInfo

from pydantic import AfterValidator, BaseModel, Field, StringConstraints, computed_field
from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Appointment,
    AppointmentStatus,
    Branch,
    Channel,
    ChatSession,
    Doctor,
    Language,
    Patient,
    Slot,
    Specialty,
)
from app.services.redact import mask_number

# Whatever the caller sends, only the last 4 digits are saved.
MaskedNumber = Annotated[str, StringConstraints(max_length=30), AfterValidator(mask_number)]

# PostgreSQL integer range. A larger number would otherwise fail inside the database driver.
RowId = Annotated[int, Field(gt=0, le=2_147_483_647)]

# No 0/O or 1/I/L, so a reference is easy to read out on a call.
REFERENCE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"


class SlotInfo(BaseModel):
    slot_id: int
    doctor_name_en: str
    doctor_name_ar: str
    branch_name_en: str
    branch_name_ar: str
    timezone: str
    start_at: datetime  # UTC
    end_at: datetime  # UTC

    @computed_field
    @property
    def start_local(self) -> datetime:
        return self.start_at.astimezone(ZoneInfo(self.timezone))


class SpecialtyInfo(BaseModel):
    id: int
    code: str
    name_en: str
    name_ar: str


class BranchInfo(SpecialtyInfo):
    country_code: str
    timezone: str
    maps_url: str
    latitude: float | None
    longitude: float | None
    specialties: list[SpecialtyInfo]  # only those with a doctor at this branch


class PatientDetails(BaseModel):
    """Fake people only. Never enter a real patient."""

    full_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)
    ]
    phone: Annotated[str, StringConstraints(pattern=r"^\+[1-9][0-9]{7,14}$")]
    language: Language
    national_id: MaskedNumber | None = None
    insurance_provider: Annotated[str, StringConstraints(max_length=100)] | None = None
    insurance_number: MaskedNumber | None = None


class NewBooking(BaseModel):
    slot_id: RowId
    session_id: uuid.UUID
    channel: Channel = Channel.WEB
    reason: Annotated[str, StringConstraints(max_length=1000)] | None = None
    patient: PatientDetails


class Booking(BaseModel):
    booking_reference: str
    status: AppointmentStatus
    # Left out of API responses, because this id is the key to the session's slot lock.
    session_id: uuid.UUID | None = Field(exclude=True)
    slot: SlotInfo


class AppointmentInfo(BaseModel):
    """One line of the staff appointment list."""

    booking_reference: str
    status: AppointmentStatus
    channel: Channel
    patient_name: str
    phone: str
    specialty_name_en: str
    specialty_name_ar: str
    specialty_code: str
    branch_code: str
    reason: str | None
    slot: SlotInfo


class PMSAdapter(Protocol):
    async def list_branches(self) -> list[BranchInfo]:
        """Return every branch with the specialties it offers."""

    async def list_free_slots(self, specialty_id: int, branch_id: int) -> list[SlotInfo]:
        """Return future slots without an active appointment, earliest first."""

    async def get_slot(self, slot_id: int) -> SlotInfo | None: ...

    async def find_booking(self, slot_id: int) -> Booking | None:
        """Return the active booking of this slot, if there is one."""

    async def create_booking(self, new: NewBooking) -> None:
        """Save the booking, or do nothing if the slot already has an active one."""

    async def list_appointments(self, session_id: uuid.UUID | None = None) -> list[AppointmentInfo]:
        """Return active appointments from today on, or all those made in one chat."""

    async def list_coming(self, session_id: uuid.UUID) -> list[AppointmentInfo]:
        """Return the appointments of one chat that have not started, earliest first."""

    async def cancel_booking(self, reference: str, session_id: uuid.UUID) -> bool:
        """Cancel a coming booking of this chat. Return False if there is none."""

    async def confirm_booking(self, reference: str, session_id: uuid.UUID) -> bool:
        """Mark a coming booking of this chat as confirmed. Return False if there is none."""

    async def move_booking(self, reference: str, session_id: uuid.UUID, slot_id: int) -> bool:
        """Give a coming booking of this chat another slot. Return False if that failed."""


SLOT_QUERY = (
    select(
        Slot.id.label("slot_id"),
        Doctor.name_en.label("doctor_name_en"),
        Doctor.name_ar.label("doctor_name_ar"),
        Branch.name_en.label("branch_name_en"),
        Branch.name_ar.label("branch_name_ar"),
        Branch.timezone,
        Slot.start_at,
        Slot.end_at,
    )
    .join(Slot.doctor)
    .join(Doctor.branch)
)


# The same condition as the unique index uq_appointments_active_slot.
IS_ACTIVE = Appointment.status != AppointmentStatus.CANCELLED
# A patient can still change these.
CHANGEABLE = (AppointmentStatus.BOOKED, AppointmentStatus.CONFIRMED)


MAX_APPOINTMENTS = 300  # more than the staff list can sensibly show


def new_reference() -> str:
    return "CC-" + "".join(secrets.choice(REFERENCE_ALPHABET) for _ in range(8))


def _columns(row: Branch | Specialty) -> dict:
    return {column.key: getattr(row, column.key) for column in row.__table__.columns}


class MockPMS:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_branches(self) -> list[BranchInfo]:
        rows = await self.session.execute(
            select(Branch, Specialty)
            .select_from(Doctor)
            .join(Doctor.branch)
            .join(Doctor.specialty)
            .distinct()
            .order_by(Branch.id, Specialty.id)
        )
        branches: dict[int, BranchInfo] = {}
        for branch, specialty in rows:
            if branch.id not in branches:
                branches[branch.id] = BranchInfo(**_columns(branch), specialties=[])
            branches[branch.id].specialties.append(SpecialtyInfo(**_columns(specialty)))
        return list(branches.values())

    async def list_free_slots(self, specialty_id: int, branch_id: int) -> list[SlotInfo]:
        has_active_appointment = (
            select(Appointment.id).where(Appointment.slot_id == Slot.id, IS_ACTIVE).exists()
        )
        rows = await self.session.execute(
            SLOT_QUERY.where(
                Doctor.specialty_id == specialty_id,
                Doctor.branch_id == branch_id,
                Slot.start_at > func.now(),
                ~has_active_appointment,
            ).order_by(Slot.start_at, Slot.id)
        )
        return [SlotInfo.model_validate(dict(row)) for row in rows.mappings()]

    async def get_slot(self, slot_id: int) -> SlotInfo | None:
        rows = await self.session.execute(SLOT_QUERY.where(Slot.id == slot_id))
        row = rows.mappings().one_or_none()
        return SlotInfo.model_validate(dict(row)) if row else None

    async def find_booking(self, slot_id: int) -> Booking | None:
        rows = await self.session.execute(
            select(Appointment.booking_reference, Appointment.status, Appointment.session_id).where(
                Appointment.slot_id == slot_id, IS_ACTIVE
            )
        )
        row = rows.mappings().one_or_none()
        if row is None:
            return None
        return Booking(**row, slot=await self.get_slot(slot_id))

    async def create_booking(self, new: NewBooking) -> None:
        # The appointment points at its chat session, which may not have been saved yet.
        await self.session.execute(
            insert(ChatSession)
            .values(id=new.session_id, channel=new.channel, language=new.patient.language)
            .on_conflict_do_nothing()
        )
        patient = Patient(**new.patient.model_dump())
        self.session.add(patient)
        await self.session.flush()
        # The unique index decides who wins when two bookings arrive at the same moment.
        appointment_id = await self.session.scalar(
            insert(Appointment)
            .values(
                booking_reference=new_reference(),
                slot_id=new.slot_id,
                patient_id=patient.id,
                session_id=new.session_id,
                channel=new.channel,
                reason=new.reason,
                time_set_at=datetime.now(UTC),
            )
            .on_conflict_do_nothing(
                index_elements=[Appointment.slot_id], index_where=text("status != 'cancelled'")
            )
            .returning(Appointment.id)
        )
        if appointment_id is None:
            await self.session.rollback()  # also removes the patient row added above
        else:
            await self.session.commit()

    async def list_appointments(self, session_id: uuid.UUID | None = None) -> list[AppointmentInfo]:
        query = (
            SLOT_QUERY.add_columns(
                Appointment.booking_reference,
                Appointment.status,
                Appointment.channel,
                Appointment.reason,
                Patient.full_name.label("patient_name"),
                Patient.phone,
                Specialty.name_en.label("specialty_name_en"),
                Specialty.name_ar.label("specialty_name_ar"),
                Specialty.code.label("specialty_code"),
                Branch.code.label("branch_code"),
            )
            .join(Appointment, Appointment.slot_id == Slot.id)
            .join(Appointment.patient)
            .join(Doctor.specialty)
            .where(IS_ACTIVE)
            .order_by(Slot.start_at, Appointment.id)
        )
        now = datetime.now(UTC)
        if session_id:
            query = query.where(Appointment.session_id == session_id)
        else:
            # Roughly today. The exact start of the day depends on each clinic's timezone.
            query = query.where(Slot.start_at > now - timedelta(days=1)).limit(MAX_APPOINTMENTS)
        rows = (await self.session.execute(query)).mappings()
        found = [AppointmentInfo(**row, slot=SlotInfo(**row)) for row in rows]
        if session_id:
            return found
        return [
            item
            for item in found
            if item.slot.start_local.date() >= now.astimezone(ZoneInfo(item.slot.timezone)).date()
        ]

    async def list_coming(self, session_id: uuid.UUID) -> list[AppointmentInfo]:
        now = datetime.now(UTC)
        found = await self.list_appointments(session_id)
        return [item for item in found if item.status in CHANGEABLE and item.slot.start_at > now]

    async def cancel_booking(self, reference: str, session_id: uuid.UUID) -> bool:
        return await self._set_status(reference, session_id, AppointmentStatus.CANCELLED)

    async def confirm_booking(self, reference: str, session_id: uuid.UUID) -> bool:
        return await self._set_status(reference, session_id, AppointmentStatus.CONFIRMED)

    async def _set_status(
        self, reference: str, session_id: uuid.UUID, status: AppointmentStatus
    ) -> bool:
        changed = await self.session.scalar(
            _coming_booking(reference, session_id).values(status=status).returning(Appointment.id)
        )
        await self.session.commit()
        return changed is not None

    async def move_booking(self, reference: str, session_id: uuid.UUID, slot_id: int) -> bool:
        try:
            # One statement: the booking always has either the old time or the new one.
            moved = await self.session.scalar(
                _coming_booking(reference, session_id)
                .values(
                    slot_id=slot_id,
                    status=AppointmentStatus.BOOKED,
                    time_set_at=datetime.now(UTC),  # new reminders for the new time
                )
                .returning(Appointment.id)
            )
            await self.session.commit()
        except IntegrityError:  # the unique index: somebody else has the new slot
            await self.session.rollback()
            return False
        return moved is not None


def _coming_booking(reference: str, session_id: uuid.UUID):
    """An UPDATE that only finds a booking of this chat that has not started."""
    not_started = select(Slot.id).where(Slot.id == Appointment.slot_id, Slot.start_at > func.now())
    return update(Appointment).where(
        Appointment.booking_reference == reference,
        Appointment.session_id == session_id,
        Appointment.status.in_(CHANGEABLE),
        not_started.exists(),
    )

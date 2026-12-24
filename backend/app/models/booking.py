import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, CreatedAtMixin, enum_column
from app.models.clinic import Doctor
from app.models.enums import Channel, Language


class AppointmentStatus(StrEnum):
    BOOKED = "booked"
    CONFIRMED = "confirmed"  # patient pressed Confirm on a reminder
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    NO_SHOW = "no_show"


class Slot(Base):
    __tablename__ = "slots"
    __table_args__ = (
        UniqueConstraint("doctor_id", "start_at"),
        CheckConstraint("end_at > start_at", name="end_after_start"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"))
    start_at: Mapped[datetime] = mapped_column(index=True)
    end_at: Mapped[datetime]

    doctor: Mapped[Doctor] = relationship()


class Patient(CreatedAtMixin, Base):
    """Fake people only. Never store a real patient, ID or insurance number."""

    __tablename__ = "patients"

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(200))
    # Not unique: family members often share one phone.
    phone: Mapped[str] = mapped_column(String(20), index=True)
    language: Mapped[Language] = mapped_column(enum_column(Language, "language"))
    national_id: Mapped[str | None] = mapped_column(String(30))
    insurance_provider: Mapped[str | None] = mapped_column(String(100))
    insurance_number: Mapped[str | None] = mapped_column(String(50))


class Appointment(CreatedAtMixin, Base):
    __tablename__ = "appointments"

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_reference: Mapped[str] = mapped_column(String(20), unique=True)
    slot_id: Mapped[int] = mapped_column(ForeignKey("slots.id"))
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), index=True)
    session_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("chat_sessions.id"))
    channel: Mapped[Channel] = mapped_column(enum_column(Channel, "channel"))
    status: Mapped[AppointmentStatus] = mapped_column(
        enum_column(AppointmentStatus, "status"), default=AppointmentStatus.BOOKED
    )
    reason: Mapped[str | None] = mapped_column(Text)
    # When the current time was booked or moved. A new value means new reminders.
    time_set_at: Mapped[datetime] = mapped_column(server_default=func.now())

    slot: Mapped[Slot] = relationship()
    patient: Mapped[Patient] = relationship()


# Final guard against double booking: one active appointment per slot.
# Cancelled rows are left out, so a cancelled slot can be booked again.
Index(
    "uq_appointments_active_slot",
    Appointment.slot_id,
    unique=True,
    postgresql_where=Appointment.status != AppointmentStatus.CANCELLED.value,
)


class ReminderKind(StrEnum):
    DAY_BEFORE = "24h"
    HOURS_BEFORE = "2h"


class Reminder(CreatedAtMixin, Base):
    """A reminder that was sent, or skipped for good. The unique rule prevents a second one."""

    __tablename__ = "reminders"
    __table_args__ = (UniqueConstraint("appointment_id", "kind", "time_set_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    appointment_id: Mapped[int] = mapped_column(ForeignKey("appointments.id"))
    kind: Mapped[ReminderKind] = mapped_column(enum_column(ReminderKind, "kind"))
    time_set_at: Mapped[datetime]  # copied from the appointment, so a moved visit starts again
    message_id: Mapped[int | None] = mapped_column(ForeignKey("messages.id"))
    skipped: Mapped[str | None] = mapped_column(String(50))  # why no message was made

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import (
    Appointment,
    AppointmentStatus,
    Branch,
    Channel,
    Doctor,
    Language,
    Patient,
    Slot,
    Specialty,
)

START = datetime(2030, 1, 5, 6, 0, tzinfo=UTC)


@pytest.fixture
async def slot(session):
    doctor = Doctor(
        code="test-doctor",
        name_en="Dr. Test",
        name_ar="د. اختبار",
        branch=Branch(
            code="test-branch",
            name_en="Test",
            name_ar="اختبار",
            country_code="AE",
            timezone="Asia/Dubai",
            maps_url="https://example.com",
        ),
        specialty=Specialty(code="test-specialty", name_en="Test", name_ar="اختبار"),
    )
    slot = Slot(doctor=doctor, start_at=START, end_at=START + timedelta(minutes=30))
    session.add(slot)
    await session.flush()
    return slot


def book(slot: Slot, reference: str) -> Appointment:
    patient = Patient(full_name="Fake Patient", phone="+971500000000", language=Language.ENGLISH)
    return Appointment(booking_reference=reference, slot=slot, patient=patient, channel=Channel.WEB)


@pytest.mark.parametrize(
    "first_status",
    [status for status in AppointmentStatus if status != AppointmentStatus.CANCELLED],
)
async def test_database_rejects_a_second_active_appointment(session, slot, first_status):
    first = book(slot, "REF-1")
    first.status = first_status
    session.add(first)
    await session.flush()

    session.add(book(slot, "REF-2"))
    with pytest.raises(IntegrityError, match="uq_appointments_active_slot"):
        await session.flush()


async def test_cancelled_slot_can_be_booked_again(session, slot):
    first = book(slot, "REF-1")
    session.add(first)
    await session.flush()
    first.status = AppointmentStatus.CANCELLED
    await session.flush()

    second = book(slot, "REF-2")
    session.add(second)
    await session.flush()

    assert second.status == AppointmentStatus.BOOKED


async def test_doctor_cannot_have_two_slots_at_the_same_time(session, slot):
    session.add(Slot(doctor=slot.doctor, start_at=START, end_at=START + timedelta(minutes=30)))
    with pytest.raises(IntegrityError, match="uq_slots_doctor_id"):
        await session.flush()

"""Build fake rows for tests."""

from datetime import UTC, datetime, timedelta
from itertools import count

from app.models import (
    Appointment,
    Branch,
    Channel,
    Doctor,
    Language,
    Patient,
    Slot,
    Specialty,
)

_numbers = count(1)


def make_doctor(**overrides) -> Doctor:
    number = next(_numbers)
    values = {
        "code": f"test-doctor-{number}",
        "name_en": "Dr. Test",
        "name_ar": "د. اختبار",
        "branch": Branch(
            code=f"test-branch-{number}",
            name_en="Test",
            name_ar="اختبار",
            country_code="AE",
            timezone="Asia/Dubai",
            maps_url="https://example.com",
        ),
        "specialty": Specialty(code=f"test-specialty-{number}", name_en="Test", name_ar="اختبار"),
    }
    return Doctor(**(values | overrides))


def make_slot(doctor: Doctor, starts_in: timedelta = timedelta(days=1)) -> Slot:
    start = datetime.now(UTC) + starts_in
    return Slot(doctor=doctor, start_at=start, end_at=start + timedelta(minutes=30))


def make_appointment(slot: Slot, **overrides) -> Appointment:
    values = {
        "booking_reference": f"REF-{next(_numbers)}",
        "slot": slot,
        "patient": Patient(
            full_name="Fake Patient", phone="+971500000000", language=Language.ENGLISH
        ),
        "channel": Channel.WEB,
    }
    return Appointment(**(values | overrides))

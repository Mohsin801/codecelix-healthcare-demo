import json
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from app.config import ROOT
from app.models import Appointment, Branch, Doctor, Slot, Specialty
from app.seed import DAYS_AHEAD, FRIDAY, seed
from tests.factories import make_appointment

NOW = datetime(2030, 1, 5, 12, 0, tzinfo=UTC)  # a Saturday


async def count_rows(session) -> dict[str, int]:
    return {
        model.__tablename__: await session.scalar(select(func.count()).select_from(model))
        for model in (Branch, Specialty, Doctor, Slot)
    }


async def test_seed_twice_gives_the_same_rows(session):
    await seed(session, NOW)
    first = await count_rows(session)
    await seed(session, NOW)

    # 10 doctors x 12 open days (14 minus 2 Fridays) x 14 slots a day
    assert first == {"branches": 3, "specialties": 5, "doctors": 10, "slots": 1680}
    assert await count_rows(session) == first


@pytest.mark.parametrize(
    ("branch_code", "first_slot_utc"),
    [("dubai", time(5)), ("riyadh", time(6)), ("doha", time(6))],
)
async def test_slots_are_stored_in_utc_and_open_at_nine_local(session, branch_code, first_slot_utc):
    await seed(session, NOW)
    rows = await session.execute(
        select(Slot.start_at, Branch.timezone)
        .join(Slot.doctor)
        .join(Doctor.branch)
        .where(Branch.code == branch_code)
        .order_by(Slot.start_at)
    )
    slots = rows.all()
    local_times = [start.astimezone(ZoneInfo(timezone)) for start, timezone in slots]

    assert slots[0][0].astimezone(UTC).time() == first_slot_utc
    assert local_times[0].time() == time(9)
    assert max(local.time() for local in local_times) == time(16, 30)
    assert not any(local.time() in (time(13), time(13, 30)) for local in local_times)
    assert not any(local.weekday() == FRIDAY for local in local_times)


async def test_seeding_a_week_later_adds_new_slots_and_keeps_bookings(session):
    async def all_slots() -> dict[int, tuple]:
        rows = await session.execute(select(Slot.id, Slot.doctor_id, Slot.start_at, Slot.end_at))
        return {slot_id: tuple(rest) for slot_id, *rest in rows}

    await seed(session, NOW)
    before = await all_slots()
    booked_slot = await session.scalar(select(Slot).order_by(Slot.start_at.desc()).limit(1))
    session.add(make_appointment(booked_slot, booking_reference="KEEP-ME"))
    await session.flush()

    await seed(session, NOW + timedelta(days=7))
    after = await all_slots()

    # Any 7 days in a row contain one Friday, when the clinic is closed.
    first_new_day = NOW.date() + timedelta(days=DAYS_AHEAD)
    new_days = [first_new_day + timedelta(days=offset) for offset in range(7)]
    open_days = {day for day in new_days if day.weekday() != FRIDAY}
    new_slots = [after[slot_id] for slot_id in after.keys() - before.keys()]
    assert len(new_slots) == len(open_days) * 14 * 10  # 14 slots a day x 10 doctors
    # Clinic hours fall on the same date in UTC, so no timezone conversion is needed here.
    assert {start.astimezone(UTC).date() for _, start, _ in new_slots} == open_days

    assert {slot_id: after[slot_id] for slot_id in before} == before
    assert len({(doctor_id, start) for doctor_id, start, _ in after.values()}) == len(after)
    bookings = await session.execute(select(Appointment.booking_reference, Appointment.slot_id))
    assert bookings.all() == [("KEEP-ME", booked_slot.id)]


def test_every_faq_has_both_languages():
    faqs = json.loads((ROOT / "data" / "faqs.json").read_text(encoding="utf-8"))

    assert len({faq["id"] for faq in faqs}) == len(faqs) == 15
    for faq in faqs:
        assert all(
            faq[f"{part}_{lang}"] for part in ("question", "answer") for lang in ("en", "ar")
        )

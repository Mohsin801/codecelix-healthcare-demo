import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models import Appointment, AppointmentStatus, Patient
from app.services.slot_lock import SlotLock, lock_key
from tests.factories import make_appointment, make_doctor, make_slot

API = "/api/v1/pms"
ALICE = uuid.UUID("00000000-0000-4000-8000-00000000000a")
BOB = uuid.UUID("00000000-0000-4000-8000-00000000000b")


@pytest.fixture
async def slot(session):
    slot = make_slot(make_doctor())
    session.add(slot)
    await session.commit()
    return slot


async def free_slot_ids(client, doctor) -> list[int]:
    response = await client.get(
        f"{API}/slots",
        params={"specialty_id": doctor.specialty_id, "branch_id": doctor.branch_id},
    )
    assert response.status_code == 200
    return [slot["slot_id"] for slot in response.json()]


async def reserve(client, slot_id: int, session_id: uuid.UUID):
    body = {"slot_id": slot_id, "session_id": str(session_id)}
    return await client.post(f"{API}/reserve", json=body)


def booking_body(slot_id: int, session_id: uuid.UUID, phone: str = "+971500000000") -> dict:
    return {
        "slot_id": slot_id,
        "session_id": str(session_id),
        "reason": "Tooth pain",
        "patient": {"full_name": "Fake Patient", "phone": phone, "language": "ar"},
    }


async def book(client, slot_id: int, session_id: uuid.UUID):
    return await client.post(f"{API}/booking", json=booking_body(slot_id, session_id))


def assert_error(response, status_code: int, code: str) -> None:
    assert response.status_code == status_code
    assert response.json()["error"]["code"] == code
    assert response.json()["error"]["message"]


async def test_slots_show_the_doctor_and_both_times(client, slot):
    response = await client.get(
        f"{API}/slots",
        params={"specialty_id": slot.doctor.specialty_id, "branch_id": slot.doctor.branch_id},
    )

    [found] = response.json()
    assert found["slot_id"] == slot.id
    assert found["doctor_name_en"] == "Dr. Test"
    assert found["doctor_name_ar"] == "د. اختبار"
    assert datetime.fromisoformat(found["start_at"]).utcoffset() == timedelta(0)
    assert datetime.fromisoformat(found["start_local"]).utcoffset() == timedelta(hours=4)
    assert datetime.fromisoformat(found["start_local"]) == slot.start_at.astimezone(UTC)


async def test_slots_leave_out_booked_and_past_ones(client, session, slot):
    doctor = slot.doctor
    booked = make_slot(doctor, timedelta(days=2))
    cancelled = make_slot(doctor, timedelta(days=3))
    past = make_slot(doctor, timedelta(minutes=-1))
    session.add_all(
        [
            past,
            make_appointment(booked),
            make_appointment(cancelled, status=AppointmentStatus.CANCELLED),
        ]
    )
    await session.commit()

    assert await free_slot_ids(client, doctor) == [slot.id, cancelled.id]


async def test_slots_leave_out_other_branches_and_specialties(client, session, slot):
    doctor = slot.doctor
    other_branch = make_doctor(specialty=doctor.specialty)
    other_specialty = make_doctor(branch=doctor.branch)
    session.add_all([make_slot(other_branch), make_slot(other_specialty)])
    await session.commit()

    assert await free_slot_ids(client, doctor) == [slot.id]


async def test_reserve_locks_the_slot_for_five_minutes(client, redis, slot):
    response = await reserve(client, slot.id, ALICE)

    assert response.status_code == 200
    assert response.json() == {"slot_id": slot.id, "expires_in_seconds": 300}
    assert 295 <= await redis.ttl(lock_key(slot.id)) <= 300
    assert await free_slot_ids(client, slot.doctor) == []


async def test_another_session_cannot_reserve_a_locked_slot(client, redis, slot):
    await reserve(client, slot.id, ALICE)

    response = await reserve(client, slot.id, BOB)

    assert_error(response, 409, "SLOT_TAKEN")
    assert str(ALICE) not in response.text
    assert await redis.get(lock_key(slot.id)) == str(ALICE)


async def test_reserving_again_does_not_extend_the_lock(client, redis, slot):
    await reserve(client, slot.id, ALICE)
    await redis.expire(lock_key(slot.id), 100)

    response = await reserve(client, slot.id, ALICE)

    assert response.status_code == 200
    assert 95 <= response.json()["expires_in_seconds"] <= 100


async def test_slot_is_free_again_after_the_lock_expires(client, redis, slot):
    await reserve(client, slot.id, ALICE)
    await redis.pexpire(lock_key(slot.id), 0)

    assert await free_slot_ids(client, slot.doctor) == [slot.id]
    assert (await reserve(client, slot.id, BOB)).status_code == 200


async def test_reserve_refuses_a_booked_slot_and_leaves_no_lock(client, session, redis, slot):
    session.add(make_appointment(slot))
    await session.commit()

    assert_error(await reserve(client, slot.id, ALICE), 409, "SLOT_TAKEN")
    assert await redis.exists(lock_key(slot.id)) == 0


async def test_reserve_refuses_past_and_unknown_slots(client, session, slot):
    past = make_slot(slot.doctor, timedelta(minutes=-1))
    session.add(past)
    await session.commit()

    assert_error(await reserve(client, past.id, ALICE), 400, "SLOT_IN_PAST")
    assert_error(await reserve(client, 2_147_483_647, ALICE), 404, "SLOT_NOT_FOUND")


async def test_booking_saves_the_appointment_and_returns_a_reference(client, session, redis, slot):
    await reserve(client, slot.id, ALICE)

    response = await book(client, slot.id, ALICE)

    assert response.status_code == 201
    booking = response.json()
    assert booking["booking_reference"].startswith("CC-")
    assert booking["status"] == "booked"
    assert booking["slot"]["slot_id"] == slot.id
    assert "session_id" not in booking

    saved = await session.scalar(select(Appointment).where(Appointment.slot_id == slot.id))
    patient = await session.get(Patient, saved.patient_id)
    assert saved.booking_reference == booking["booking_reference"]
    assert saved.session_id == ALICE
    assert saved.reason == "Tooth pain"
    assert (patient.full_name, patient.phone, patient.language) == (
        "Fake Patient",
        "+971500000000",
        "ar",
    )
    assert await redis.exists(lock_key(slot.id)) == 0
    assert await free_slot_ids(client, slot.doctor) == []


async def test_booking_without_a_reservation_is_refused(client, slot):
    assert_error(await book(client, slot.id, ALICE), 410, "RESERVATION_EXPIRED")


async def test_booking_after_the_lock_expires_is_refused(client, redis, slot):
    await reserve(client, slot.id, ALICE)
    await redis.pexpire(lock_key(slot.id), 0)

    assert_error(await book(client, slot.id, ALICE), 410, "RESERVATION_EXPIRED")


async def test_another_session_cannot_use_or_open_the_lock(client, redis, slot):
    await reserve(client, slot.id, ALICE)

    assert_error(await book(client, slot.id, BOB), 409, "SLOT_TAKEN")
    await SlotLock(redis).release(slot.id, BOB)

    assert await redis.get(lock_key(slot.id)) == str(ALICE)
    assert (await book(client, slot.id, ALICE)).status_code == 201


async def test_booking_a_booked_slot_is_refused(client, slot):
    await reserve(client, slot.id, ALICE)
    await book(client, slot.id, ALICE)

    assert_error(await book(client, slot.id, BOB), 409, "SLOT_TAKEN")


async def test_booking_is_refused_when_the_slot_starts_during_the_hold(client, session, slot):
    await reserve(client, slot.id, ALICE)
    slot.start_at = datetime.now(UTC) - timedelta(seconds=1)
    await session.commit()

    assert_error(await book(client, slot.id, ALICE), 400, "SLOT_IN_PAST")


async def test_booking_an_unknown_slot_is_refused(client):
    assert_error(await book(client, 2_147_483_647, ALICE), 404, "SLOT_NOT_FOUND")


async def test_sending_the_same_booking_twice_returns_the_same_reference(client, session, slot):
    await reserve(client, slot.id, ALICE)

    first = await book(client, slot.id, ALICE)
    second = await book(client, slot.id, ALICE)

    assert second.status_code == 201
    assert second.json() == first.json()
    assert await session.scalar(select(func.count()).select_from(Appointment)) == 1


async def test_a_cancelled_slot_can_be_booked_by_someone_else(client, session, slot):
    session.add(make_appointment(slot, status=AppointmentStatus.CANCELLED))
    await session.commit()

    assert (await reserve(client, slot.id, BOB)).status_code == 200
    assert (await book(client, slot.id, BOB)).status_code == 201


@pytest.mark.parametrize("phone", ["0501234567", "+97150", "+971 50 000 0000", "abc"])
async def test_booking_needs_an_international_phone_number(client, slot, phone):
    response = await client.post(f"{API}/booking", json=booking_body(slot.id, ALICE, phone))

    assert response.status_code == 422

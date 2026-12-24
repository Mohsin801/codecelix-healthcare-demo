"""Two users want the same slot at the same moment.

These tests use real commits on separate database connections, so nothing is rolled back.
The tables are emptied afterwards instead.
"""

import asyncio
import uuid

import httpx
import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.main import app
from app.models import Appointment, Base, Patient
from app.redis_client import get_redis
from app.services.booking import BookingService, SlotTaken
from app.services.pms import Booking, MockPMS, NewBooking
from tests.factories import make_doctor, make_slot


@pytest.fixture
async def slot_id(test_engine):
    async with AsyncSession(test_engine, expire_on_commit=False) as session:
        slot = make_slot(make_doctor())
        session.add(slot)
        await session.commit()
        slot_id = slot.id
    yield slot_id
    async with test_engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):  # children before parents
            await connection.execute(delete(table))


@pytest.fixture
async def client(test_engine, redis):
    """An API client where every request gets its own database connection."""

    async def new_session():
        async with AsyncSession(test_engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_session] = new_session
    app.dependency_overrides[get_redis] = lambda: redis
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


def new_booking(slot_id: int, session_id: uuid.UUID) -> NewBooking:
    patient = {"full_name": "Fake Patient", "phone": "+971500000000", "language": "en"}
    return NewBooking(slot_id=slot_id, session_id=session_id, patient=patient)


async def count_rows(test_engine, model) -> int:
    async with AsyncSession(test_engine) as session:
        return await session.scalar(select(func.count()).select_from(model))


# A race can pass by luck, so it runs many times.
@pytest.mark.parametrize("attempt", range(20))
async def test_two_users_race_and_only_one_books(client, test_engine, slot_id, attempt):
    async def reserve_then_book() -> list[httpx.Response]:
        new = new_booking(slot_id, uuid.uuid4())
        reserved = await client.post(
            "/api/v1/pms/reserve", json={"slot_id": slot_id, "session_id": str(new.session_id)}
        )
        if reserved.status_code != 200:
            return [reserved]
        booked = await client.post("/api/v1/pms/booking", json=new.model_dump(mode="json"))
        return [reserved, booked]

    results = await asyncio.gather(reserve_then_book(), reserve_then_book())

    loser, winner = sorted(results, key=len)
    assert [response.status_code for response in winner] == [200, 201]
    assert [response.status_code for response in loser] == [409]
    assert loser[0].json()["error"]["code"] == "SLOT_TAKEN"
    assert await count_rows(test_engine, Appointment) == 1


class OpenLock:
    """A broken lock that tells every session it is the owner."""

    def __init__(self, session_id: uuid.UUID) -> None:
        self.session_id = session_id

    async def owner(self, slot_id: int) -> uuid.UUID:
        return self.session_id

    async def release(self, slot_id: int, session_id: uuid.UUID) -> None:
        pass


async def race_without_lock(test_engine, slot_id, session_ids) -> list:
    """Book from each session at once, with only the database left to stop a double booking."""
    all_checked = asyncio.Barrier(len(session_ids))

    class WaitingPMS(MockPMS):
        async def create_booking(self, new: NewBooking) -> None:
            await all_checked.wait()  # every session has already seen the slot as free
            await super().create_booking(new)

    async def book(session_id: uuid.UUID) -> Booking:
        async with AsyncSession(test_engine, expire_on_commit=False) as session:
            service = BookingService(WaitingPMS(session), OpenLock(session_id))
            return await service.book(new_booking(slot_id, session_id))

    return await asyncio.gather(*map(book, session_ids), return_exceptions=True)


@pytest.mark.parametrize("attempt", range(20))
async def test_database_stops_a_double_booking_without_the_lock(test_engine, slot_id, attempt):
    results = await race_without_lock(test_engine, slot_id, [uuid.uuid4(), uuid.uuid4()])

    assert sum(isinstance(result, Booking) for result in results) == 1
    assert [type(result) for result in results if not isinstance(result, Booking)] == [SlotTaken]
    assert await count_rows(test_engine, Appointment) == 1
    assert await count_rows(test_engine, Patient) == 1


async def test_double_click_gives_one_booking_to_both_requests(test_engine, slot_id):
    session_id = uuid.uuid4()

    first, second = await race_without_lock(test_engine, slot_id, [session_id, session_id])

    assert first == second
    assert await count_rows(test_engine, Appointment) == 1
    assert await count_rows(test_engine, Patient) == 1

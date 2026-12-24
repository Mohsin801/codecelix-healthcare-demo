"""Two staff members press "Take chat" at the same moment, on separate database connections."""

import asyncio
import uuid

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AlertOutcome, AlertReason, Base, Channel, ChatSession, SessionState
from app.services.booking import BookingService
from app.services.chat_store import ChatStore
from app.services.pms import MockPMS
from app.services.slot_lock import SlotLock
from app.services.staff_chats import StaffChats, StaffError


@pytest.fixture
async def session_id(test_engine):
    session_id = uuid.uuid4()
    async with AsyncSession(test_engine) as session:
        store = ChatStore(session)
        await store.open(session_id, Channel.WEB)
        await store.hand_off(session_id, AlertReason.PATIENT_REQUEST)
        await store.commit()
    yield session_id
    async with test_engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):  # children before parents
            await connection.execute(delete(table))


def staff_chats(session, redis) -> StaffChats:
    return StaffChats(ChatStore(session), BookingService(MockPMS(session), SlotLock(redis)))


# A race can pass by luck, so it runs many times.
@pytest.mark.parametrize("attempt", range(20))
async def test_two_staff_race_and_only_one_gets_the_chat(test_engine, redis, session_id, attempt):
    both_ready = asyncio.Barrier(2)

    async def take(staff: str) -> str:
        async with AsyncSession(test_engine) as session:
            await session.execute(select(1))  # connect first, so both really start together
            await both_ready.wait()
            await staff_chats(session, redis).take(session_id, staff, None)
            return staff

    results = await asyncio.gather(take("Sara"), take("Omar"), return_exceptions=True)

    [winner] = [result for result in results if isinstance(result, str)]
    [error] = [result for result in results if isinstance(result, StaffError)]
    assert (error.code, error.taken_by) == ("TAKEN", winner)
    async with AsyncSession(test_engine) as session:
        assert (await ChatStore(session).find(session_id)).taken_by == winner


@pytest.mark.parametrize("attempt", range(10))
async def test_an_emergency_is_never_lost_while_staff_close_the_chat(
    test_engine, redis, session_id, attempt
):
    async with AsyncSession(test_engine) as session:
        await staff_chats(session, redis).take(session_id, "Sara", None)
        seen = (await staff_chats(session, redis).detail(session_id)).last_alert_id
    both_ready = asyncio.Barrier(2)

    async def close() -> None:
        async with AsyncSession(test_engine) as session:
            await session.execute(select(1))
            await both_ready.wait()
            await staff_chats(session, redis).finish(session_id, "Sara", AlertOutcome.CLOSED, seen)

    async def emergency() -> None:
        async with AsyncSession(test_engine) as session:
            store = ChatStore(session)
            await session.execute(select(1))
            await both_ready.wait()
            await store.open(session_id, Channel.WEB)
            await store.hand_off(session_id, AlertReason.EMERGENCY, "heart")
            await store.commit()

    await asyncio.gather(close(), emergency(), return_exceptions=True)

    # Whoever came first, the chat waits for staff with an open emergency.
    async with AsyncSession(test_engine) as session:
        state = await session.scalar(select(ChatSession.state))
        [row] = (await staff_chats(session, redis).overview()).open
    assert state == SessionState.HUMAN_HANDOFF and row.emergency

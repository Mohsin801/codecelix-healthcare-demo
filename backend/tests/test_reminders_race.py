"""Two runs at the same moment, on separate database connections with real commits."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Base, Channel, ChatSession, Language, Message, Reminder
from app.services.reminders import Reminders
from tests.factories import make_appointment, make_doctor, make_slot

UNIQUE = "uq_reminders_appointment_id_kind_time_set_at"


@pytest.fixture
async def due_reminder(test_engine, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)
    now = datetime.now(UTC)
    chat = ChatSession(
        id=uuid.uuid4(),
        channel=Channel.WHATSAPP,
        language=Language.ENGLISH,
        external_id="971500000067",
        last_patient_message_at=now,
        context={},
    )
    async with AsyncSession(test_engine) as session:
        session.add(chat)
        await session.flush()
        session.add(
            make_appointment(
                make_slot(make_doctor()),
                channel=Channel.WHATSAPP,
                session_id=chat.id,
                time_set_at=now - timedelta(seconds=70),
            )
        )
        await session.commit()
    yield
    async with test_engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):  # children before parents
            await connection.execute(delete(table))


async def two_runs(test_engine, redis) -> tuple[int, int]:
    """Both see the reminder as due before either of them claims it. Returns rows and messages."""
    both_looked = asyncio.Barrier(2)

    class Together(Reminders):
        async def _due(self):
            found = await super()._due()
            await both_looked.wait()
            return found

    class NoLock:
        """Without the chat lock, so that only the database is left to stop a second one."""

        eval = publish = set = lambda self, *args, **kwargs: asyncio.sleep(0, True)
        connection_pool = redis.connection_pool

    async def run() -> int:
        async with AsyncSession(test_engine) as session:
            return (await Together(session, NoLock()).run()).queued

    queued = await asyncio.gather(run(), run())
    async with AsyncSession(test_engine) as session:
        messages = await session.scalar(select(func.count()).select_from(Message))
        assert messages == sum(queued)
        return await session.scalar(select(func.count()).select_from(Reminder)), messages


# A race can pass by luck, so it runs many times.
@pytest.mark.parametrize("attempt", range(20))
async def test_two_overlapping_runs_send_one_reminder(test_engine, redis, due_reminder, attempt):
    assert await two_runs(test_engine, redis) == (1, 1)


async def test_the_unique_rule_is_what_stops_the_second_one(test_engine, redis, due_reminder):
    """Shows that the test above can fail: without the rule, the patient gets two messages."""
    async with test_engine.begin() as connection:
        await connection.execute(text(f"ALTER TABLE reminders DROP CONSTRAINT {UNIQUE}"))
    try:
        assert await two_runs(test_engine, redis) == (2, 2)
    finally:
        async with test_engine.begin() as connection:
            await connection.execute(delete(Reminder))
            await connection.execute(
                text(
                    f"ALTER TABLE reminders ADD CONSTRAINT {UNIQUE} "
                    "UNIQUE (appointment_id, kind, time_set_at)"
                )
            )

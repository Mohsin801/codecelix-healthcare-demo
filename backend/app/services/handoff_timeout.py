"""Gives quiet handoffs back to the AI, also when the patient does not write again."""

import asyncio
import logging

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.handoff import tell_patient
from app.db import SessionLocal
from app.models import AlertOutcome
from app.redis_client import redis_client
from app.services.booking import BookingService
from app.services.chat_lock import ChatBusy, ChatLock
from app.services.chat_store import ChatStore
from app.services.live import Live
from app.services.pms import MockPMS
from app.services.slot_lock import SlotLock
from app.whatsapp.runtime import whatsapp

logger = logging.getLogger(__name__)
CHECK_SECONDS = 30


async def return_quiet_chats(session: AsyncSession, redis: Redis) -> None:
    store = ChatStore(session)
    booking = BookingService(MockPMS(session), SlotLock(redis))
    for session_id in await store.quiet_handoffs():
        lock = ChatLock(redis)
        try:
            await lock.acquire(session_id)
            if await store.end_quiet_handoff(session_id):
                await tell_patient(store, booking, session_id, AlertOutcome.TIMEOUT)
            await store.commit()
        except ChatBusy:
            continue  # the patient is writing right now
        finally:
            await lock.release()
        whatsapp.wake()
        await Live(redis).publish(session_id)


async def keep_checking() -> None:
    while True:
        await asyncio.sleep(CHECK_SECONDS)
        try:
            async with SessionLocal() as session:
                await return_quiet_chats(session, redis_client)
        except Exception:
            logger.exception("The handoff timeout check failed. It runs again soon.")

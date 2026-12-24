"""Sends the messages that are waiting in the database, whoever wrote them: AI, staff or timeout.

The queue is the "delivery" column of the messages table. Nothing is lost when the server stops,
and the dashboard can show what happened to each message.
"""

import asyncio
import logging
import uuid
from collections.abc import Callable
from datetime import datetime

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.state import Option, Visit
from app.models import ChatSession, Delivery, Message
from app.services.live import Live
from app.services.redact import mask_phone
from app.services.reminders import is_outdated, utc_now
from app.services.slot_lock import SlotLock
from app.whatsapp.client import (
    BROKEN_SETUP,
    NO_CONNECTION,
    OUTDATED,
    WINDOW_CLOSED,
    SendError,
    WhatsAppSender,
)
from app.whatsapp.format import MAX_TEXT
from app.whatsapp.format import messages as whatsapp_messages
from app.whatsapp.incoming import DeliveryUpdate
from app.whatsapp.window import is_open

logger = logging.getLogger(__name__)

WAIT_BEFORE_RETRY = (2, 8)  # seconds, so three tries in all
# Without internet the next message could not leave either, so waiting longer blocks nothing.
WAIT_WITHOUT_INTERNET = (2, 8, 30, 60)
# Meta did not accept the form of a message. Plain text still works, with the numbers to type.
BAD_FORM = {"100", "131008", "131009", "not_built"}
LOOK_AGAIN_SECONDS = 5  # finds a message whose wake-up call was lost
PROBLEM_KEY = "whatsapp_problem"

# What a new status may replace. Meta can send them late and in the wrong order.
MAY_REPLACE = {
    Delivery.SENT: [Delivery.PENDING],
    Delivery.DELIVERED: [Delivery.PENDING, Delivery.SENT, Delivery.FAILED],
    Delivery.READ: [Delivery.PENDING, Delivery.SENT, Delivery.DELIVERED, Delivery.FAILED],
    Delivery.FAILED: [Delivery.PENDING, Delivery.SENT],
}


class Outbox:
    def __init__(
        self,
        sessions,
        redis: Redis,
        client: WhatsAppSender,
        wait=asyncio.sleep,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.sessions = sessions
        self.redis = redis
        self.client = client
        self.wait = wait  # tests do not really wait
        self.clock = clock
        self._woken = asyncio.Event()
        self._sending: dict[uuid.UUID, asyncio.Task] = {}

    def wake(self) -> None:
        """Call this after a commit that may have added a message."""
        self._woken.set()

    async def run(self) -> None:
        while True:
            try:
                await self.start_sending()
            except Exception:
                logger.exception("The WhatsApp queue could not be read. It is read again soon.")
            try:
                await asyncio.wait_for(self._woken.wait(), LOOK_AGAIN_SECONDS)
            except TimeoutError:
                pass
            self._woken.clear()

    async def start_sending(self) -> None:
        """One task for each chat: the order stays right, and a slow chat does not stop others."""
        async with self.sessions() as session:
            waiting = await session.scalars(
                select(Message.session_id).where(Message.delivery == Delivery.PENDING).distinct()
            )
            chats = list(waiting)
        for session_id in chats:
            if session_id not in self._sending:
                task = asyncio.create_task(self._send_chat_safely(session_id))
                self._sending[session_id] = task
                task.add_done_callback(lambda _, chat=session_id: self._sending.pop(chat, None))

    async def stop(self) -> None:
        for task in list(self._sending.values()):
            task.cancel()

    async def _send_chat_safely(self, session_id: uuid.UUID) -> None:
        try:
            await self.send_chat(session_id)
        except Exception:
            logger.exception("Sending to chat %s stopped. It is tried again soon.", session_id)

    async def send_chat(self, session_id: uuid.UUID) -> None:
        """Send everything that waits in this chat, oldest first."""
        async with self.sessions() as session:
            while await self._send_next(session, session_id):
                await Live(self.redis).publish(session_id)

    async def _send_next(self, session: AsyncSession, session_id: uuid.UUID) -> bool:
        row = (
            await session.execute(
                select(
                    Message.id,
                    Message.text,
                    Message.data,
                    Message.created_at,
                    ChatSession.language,
                    ChatSession.external_id,
                    ChatSession.last_patient_message_at,
                )
                .join(ChatSession, ChatSession.id == Message.session_id)
                .where(Message.session_id == session_id, Message.delivery == Delivery.PENDING)
                .order_by(Message.id)
                .limit(1)
            )
        ).one_or_none()
        data, more = (row.data if row else None) or {}, []
        reminder = data.get("reminder")
        outdated = bool(reminder) and await is_outdated(session, reminder, self.clock())
        await session.commit()  # no transaction stays open while Meta answers
        if row is None:
            return False

        try:
            if not is_open(row.last_patient_message_at, self.clock()):
                raise SendError(WINDOW_CLOSED)
            if outdated:
                raise SendError(OUTDATED)
            more = await self._send_reply(row, data)
        except SendError as error:
            logger.warning(
                "WhatsApp message %s to %s failed: %s",
                *(row.id, mask_phone(row.external_id), error.code),
            )
            # Saved first: an error after this line must not send the message a second time.
            await self._save(session, row.id, Delivery.FAILED, error.code)
            if error.code in BROKEN_SETUP:
                await self._safely(self.redis.set(PROBLEM_KEY, error.code))
            return True
        await self._save(session, row.id, Delivery.SENT)
        seconds = (self.clock() - row.created_at).total_seconds()
        logger.warning("WhatsApp message %s accepted by Meta after %.1f s", row.id, seconds)
        await self._safely(self.redis.delete(PROBLEM_KEY))
        if slot_id := data.get("held_slot"):
            await self._safely(SlotLock(self.redis).restart(slot_id, session_id))
        for extra in more:  # location and calendar: nice to have, so a failure is only logged
            try:
                await self._send_with_retries(extra)
            except SendError as error:
                logger.warning("WhatsApp %s was not sent: %s", extra["type"], error.code)
        return True

    async def _send_reply(self, row, data: dict) -> list[dict]:
        """Send the reply and return the extra messages that belong to it."""
        text = row.text
        try:
            try:
                visit = data.get("visit")
                first, *more = whatsapp_messages(
                    row.external_id,
                    row.id,
                    row.text,
                    row.language,
                    [Option(**option) for option in data.get("options") or []],
                    Visit(**visit) if visit else None,
                    numbered=data.get("numbered", True),
                )
            except Exception as error:
                # Only the kind of error, because its text could repeat the message.
                logger.error("Message %s could not be built: %s", row.id, type(error).__name__)
                raise SendError("not_built") from None
            text = first.get("interactive", {}).get("body", {}).get("text", text)
            await self._send_with_retries(first)
            return more
        except SendError as error:
            if error.code not in BAD_FORM:
                raise
            logger.error("Message %s is sent as plain text, because of %s", row.id, error.code)
        plain = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": row.external_id,
            "type": "text",
            "text": {"body": text[:MAX_TEXT], "preview_url": False},
            "biz_opaque_callback_data": str(row.id),
        }
        await self._send_with_retries(plain)
        return []

    async def _send_with_retries(self, payload: dict) -> None:
        tries = 0
        while True:
            try:
                return await self.client.send(payload)
            except SendError as error:
                offline = error.code == NO_CONNECTION
                waits = WAIT_WITHOUT_INTERNET if offline else WAIT_BEFORE_RETRY
                if not error.try_again or tries >= len(waits):
                    raise
                await self.wait(waits[tries])
                tries += 1

    async def _safely(self, work) -> None:
        """For things in Redis that are useful, but must not disturb the queue."""
        try:
            await work
        except Exception:
            logger.exception("Redis did not answer while a WhatsApp message was sent")

    async def _save(
        self, session: AsyncSession, message_id: int, delivery: Delivery, error: str | None = None
    ) -> None:
        # Meta's own update can arrive before this one, and it knows more.
        await session.execute(
            update(Message)
            .where(Message.id == message_id, Message.delivery == Delivery.PENDING)
            .values(delivery=delivery, delivery_error=error)
        )
        await session.commit()


async def save_update(session: AsyncSession, redis: Redis, new: DeliveryUpdate) -> uuid.UUID | None:
    """Store what Meta says about a sent message. Returns the chat if something changed."""
    changed = (
        await session.execute(
            update(Message)
            .where(Message.id == new.message_id, Message.delivery.in_(MAY_REPLACE[new.delivery]))
            .values(delivery=new.delivery, delivery_error=new.error)
            .returning(Message.session_id, Message.data)
        )
    ).one_or_none()
    if changed is None:
        return None
    # The 5 minutes start again when the phone has the message, so a slow delivery costs the
    # patient nothing. "read" does not count, or a patient could start them at any time.
    slot_id = (changed.data or {}).get("held_slot")
    if slot_id and new.delivery == Delivery.DELIVERED:
        await SlotLock(redis).restart(slot_id, changed.session_id)
    return changed.session_id

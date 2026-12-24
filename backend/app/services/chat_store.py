"""Saves chats and handoffs in PostgreSQL."""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import (
    AlertOutcome,
    AlertReason,
    Channel,
    ChatSession,
    Delivery,
    Language,
    Message,
    Sender,
    SessionState,
    StaffAlert,
)

logger = logging.getLogger(__name__)


class WrongChannel(Exception):
    """This chat belongs to another channel. The website must never open a WhatsApp chat.

    Only a voice call may go on in the chat of the website, because it was made on that page.
    """


class ChatInfo(BaseModel):
    channel: Channel
    external_id: str | None = None
    state: SessionState
    language: Language
    context: dict
    taken_by: str | None = None

    @property
    def phone(self) -> str | None:
        """The patient's own number on WhatsApp, such as +971500000000."""
        return f"+{self.external_id}" if self.channel == Channel.WHATSAPP else None


class SavedMessage(BaseModel):
    id: int
    sender: Sender
    text: str
    data: dict | None
    created_at: datetime
    delivery: Delivery | None = None
    delivery_error: str | None = None


class ChatStore:
    # Plain statements instead of ORM objects: a lost booking race rolls the session back, and
    # that would leave any loaded object unusable.
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def open(self, session_id: uuid.UUID, channel: Channel) -> ChatInfo:
        """Load the chat for a new patient message, creating it for a new id.

        The AI takes over again after a timed out handoff, and in a chat that staff have closed.
        """
        await self.session.execute(
            insert(ChatSession)
            .values(id=session_id, channel=channel, language=Language.ENGLISH)
            .on_conflict_do_nothing()
        )
        own = (await self.find(session_id)).channel
        after_a_call = own == Channel.VOICE and channel == Channel.WEB
        if own != channel and not after_a_call:
            raise WrongChannel
        await self.end_quiet_handoff(session_id)
        await self.session.execute(
            update(ChatSession)
            .where(ChatSession.id == session_id, ChatSession.state == SessionState.CLOSED)
            .values(
                state=SessionState.AI_ACTIVE,
                context=func.jsonb_build_object("country", ChatSession.context["country"]),
            )
        )
        await self.touch(session_id)
        return await self.find(session_id)

    async def touch(self, session_id: uuid.UUID) -> None:
        """Somebody did something in this chat, so the handoff timeout starts again."""
        await self.session.execute(
            update(ChatSession)
            .where(ChatSession.id == session_id)
            .values(last_activity_at=func.now())
        )

    async def find(self, session_id: uuid.UUID) -> ChatInfo | None:
        """Read a chat without changing it."""
        rows = await self.session.execute(
            select(
                ChatSession.channel,
                ChatSession.external_id,
                ChatSession.state,
                ChatSession.language,
                ChatSession.context,
                ChatSession.taken_by,
            ).where(ChatSession.id == session_id)
        )
        row = rows.mappings().one_or_none()
        return ChatInfo(**row) if row else None

    async def messages(self, session_id: uuid.UUID) -> list[SavedMessage]:
        rows = await self.session.execute(
            select(
                Message.id,
                Message.sender,
                Message.text,
                Message.data,
                Message.created_at,
                Message.delivery,
                Message.delivery_error,
            )
            .where(Message.session_id == session_id)
            .order_by(Message.id)
        )
        return [SavedMessage(**row) for row in rows.mappings()]

    async def set_language(self, session_id: uuid.UUID, language: Language) -> None:
        await self.session.execute(
            update(ChatSession).where(ChatSession.id == session_id).values(language=language)
        )

    async def add_message(
        self, session_id: uuid.UUID, sender: Sender, text: str, data: dict | None = None
    ) -> int:
        """Save a message and return its id."""
        delivery = None
        if sender != Sender.PATIENT:
            channel = await self.session.scalar(
                select(ChatSession.channel).where(ChatSession.id == session_id)
            )
            # The queue in app/whatsapp/outbox.py sends it after the commit.
            delivery = Delivery.PENDING if channel == Channel.WHATSAPP else None
        message = Message(
            session_id=session_id, sender=sender, text=text, data=data, delivery=delivery
        )
        self.session.add(message)
        await self.session.flush()
        return message.id

    async def save_context(self, session_id: uuid.UUID, context: dict) -> None:
        # The state is not touched here. An emergency may have changed it a moment ago.
        await self.session.execute(
            update(ChatSession).where(ChatSession.id == session_id).values(context=context)
        )

    async def hand_off(
        self, session_id: uuid.UUID, reason: AlertReason, detail: str | None = None
    ) -> None:
        """Stop the AI in this chat and alert the staff."""
        await self.session.execute(
            update(ChatSession)
            .where(ChatSession.id == session_id)
            .values(state=SessionState.HUMAN_HANDOFF)
        )
        self.session.add(StaffAlert(session_id=session_id, reason=reason, detail=detail))
        await self.session.flush()
        logger.warning("Staff alert: %s in chat %s", reason.value, session_id)

    async def close_handoff(
        self, session_id: uuid.UUID, outcome: AlertOutcome, closed_by: str | None = None
    ) -> None:
        """End the handoff. For an emergency, only a staff member may do this."""
        closed = outcome == AlertOutcome.CLOSED
        await self.session.execute(
            update(ChatSession)
            .where(ChatSession.id == session_id)
            .values(
                state=SessionState.CLOSED if closed else SessionState.AI_ACTIVE,
                taken_by=None,
                taken_at=None,
            )
        )
        await self.session.execute(
            update(StaffAlert)
            .where(StaffAlert.session_id == session_id, StaffAlert.closed_at.is_(None))
            .values(closed_at=func.now(), closed_by=closed_by, outcome=outcome)
        )

    async def quiet_handoffs(self) -> list[uuid.UUID]:
        """Chats that have been waiting for staff without a new message for too long."""
        return list(await self.session.scalars(select(ChatSession.id).where(*_is_quiet())))

    async def end_quiet_handoff(self, session_id: uuid.UUID) -> bool:
        """Give the chat back to the AI if its handoff has timed out."""
        # One statement checks and locks the row, so a staff reply sent right now is not lost.
        found = await self.session.scalar(
            select(ChatSession.id)
            .where(ChatSession.id == session_id, *_is_quiet())
            .with_for_update()
        )
        if not found:
            return False
        await self.close_handoff(session_id, AlertOutcome.TIMEOUT)
        return True

    async def commit(self) -> None:
        await self.session.commit()

    async def rollback(self) -> None:
        await self.session.rollback()


def _is_quiet() -> tuple:
    """The rule for a handoff that has timed out. An open emergency never does."""
    open_emergency = (
        select(StaffAlert.id)
        .where(
            StaffAlert.session_id == ChatSession.id,
            StaffAlert.reason == AlertReason.EMERGENCY,
            StaffAlert.closed_at.is_(None),
        )
        .exists()
    )
    silent_since = datetime.now(UTC) - timedelta(minutes=settings.handoff_timeout_minutes)
    return (
        ChatSession.state == SessionState.HUMAN_HANDOFF,
        ChatSession.last_activity_at < silent_since,
        ~open_emergency,
    )

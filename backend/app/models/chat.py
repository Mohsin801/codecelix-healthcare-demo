import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import ForeignKey, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, CreatedAtMixin, enum_column
from app.models.enums import Channel, Language


class SessionState(StrEnum):
    AI_ACTIVE = "AI_ACTIVE"
    HUMAN_HANDOFF = "HUMAN_HANDOFF"
    CLOSED = "CLOSED"


class Sender(StrEnum):
    PATIENT = "patient"
    AI = "ai"
    STAFF = "staff"


class AlertReason(StrEnum):
    EMERGENCY = "emergency"
    PATIENT_REQUEST = "patient_request"
    LOW_CONFIDENCE = "low_confidence"
    CHANGE_BOOKING = "change_booking"


class AlertOutcome(StrEnum):
    """How a handoff ended."""

    RETURNED_TO_AI = "returned_to_ai"
    CLOSED = "closed"
    TIMEOUT = "timeout"


class Delivery(StrEnum):
    """What happened to a message that goes out through WhatsApp."""

    PENDING = "pending"
    SENT = "sent"
    DELIVERED = "delivered"
    READ = "read"
    FAILED = "failed"


class ChatSession(CreatedAtMixin, Base):
    __tablename__ = "chat_sessions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    channel: Mapped[Channel] = mapped_column(enum_column(Channel, "channel"))
    language: Mapped[Language] = mapped_column(enum_column(Language, "language"))
    state: Mapped[SessionState] = mapped_column(
        enum_column(SessionState, "state"), default=SessionState.AI_ACTIVE, index=True
    )
    patient_id: Mapped[int | None] = mapped_column(ForeignKey("patients.id"))
    # The sender's id on the channel, such as a WhatsApp number. Empty for web chat.
    external_id: Mapped[str | None] = mapped_column(String(100), index=True)
    last_activity_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # Only for WhatsApp: free replies are allowed for 24 hours after this.
    last_patient_message_at: Mapped[datetime | None]
    # Where the patient is in the booking flow. See app/agents/state.py.
    context: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    # The staff member who has this chat. Empty while it is waiting, or when the AI has it.
    taken_by: Mapped[str | None] = mapped_column(String(50))
    taken_at: Mapped[datetime | None]

    messages: Mapped[list["Message"]] = relationship(
        back_populates="session", order_by="Message.id"
    )


# One chat for each WhatsApp number, also when two messages arrive at the same moment.
Index(
    "uq_chat_sessions_whatsapp_number",
    ChatSession.external_id,
    unique=True,
    postgresql_where=text("channel = 'whatsapp'"),
)


class Message(CreatedAtMixin, Base):
    __tablename__ = "messages"
    __table_args__ = (
        Index(None, "session_id", "id"),
        Index(
            "ix_messages_pending",
            "session_id",
            "id",
            postgresql_where=text("delivery = 'pending'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chat_sessions.id"))
    sender: Mapped[Sender] = mapped_column(enum_column(Sender, "sender"))
    text: Mapped[str] = mapped_column(Text)
    # Buttons, notice and card of an AI reply, so the widget can show them again after a refresh.
    # For a staff message: who wrote it. Only other staff see that.
    data: Mapped[dict | None] = mapped_column(JSONB)
    # Only for WhatsApp messages of the AI or staff. "pending" is the queue that sends them.
    delivery: Mapped[Delivery | None] = mapped_column(enum_column(Delivery, "delivery"))
    delivery_error: Mapped[str | None] = mapped_column(String(50))

    session: Mapped[ChatSession] = relationship(back_populates="messages")


class StaffAlert(CreatedAtMixin, Base):
    """Tells the front desk that a chat needs a person. It is open until closed_at is set."""

    __tablename__ = "staff_alerts"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chat_sessions.id"), index=True)
    reason: Mapped[AlertReason] = mapped_column(enum_column(AlertReason, "reason"))
    detail: Mapped[str | None] = mapped_column(String(50))  # the emergency type
    closed_at: Mapped[datetime | None]
    closed_by: Mapped[str | None] = mapped_column(String(50))  # empty after a timeout
    outcome: Mapped[AlertOutcome | None] = mapped_column(enum_column(AlertOutcome, "outcome"))


class WhatsAppInbox(CreatedAtMixin, Base):
    """Ids of received messages. Meta may send one again for 7 days, and it must not run twice."""

    __tablename__ = "whatsapp_inbox"

    message_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chat_sessions.id"))
    finished: Mapped[bool] = mapped_column(server_default=text("false"))

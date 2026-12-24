"""WhatsApp reminders before a visit. n8n only calls run() every 30 seconds; the rules are here.

A reminder is claimed by a row in the reminders table, in the same transaction that puts its message
in the send queue. The unique rule of that table makes a second one impossible, also when two runs
overlap or the server restarts.
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.replies import appointment_label, label, name_of, say
from app.agents.state import ChatContext, Option
from app.config import settings
from app.models import (
    Appointment,
    Channel,
    ChatSession,
    Message,
    Patient,
    Reminder,
    ReminderKind,
    Sender,
    SessionState,
    Slot,
)
from app.services.chat_lock import ChatBusy, ChatLock
from app.services.chat_store import ChatStore
from app.services.live import Live
from app.services.pms import CHANGEABLE, MockPMS
from app.whatsapp.window import is_open

logger = logging.getLogger(__name__)

BEFORE_VISIT = {
    ReminderKind.DAY_BEFORE: timedelta(hours=24),
    ReminderKind.HOURS_BEFORE: timedelta(hours=2),
}
DEMO_AFTER_BOOKING = {
    ReminderKind.DAY_BEFORE: timedelta(minutes=1),
    ReminderKind.HOURS_BEFORE: timedelta(minutes=2),
}
# Without this, switching on the demo mode would send a reminder for every old booking.
DEMO_MAX_LATE = timedelta(minutes=10)
# A patient who is answering a question is not interrupted, unless they stopped this long ago.
SILENCE = timedelta(minutes=5)

BUTTONS = ("reminder:confirm", "reminder:move", "reminder:cancel")
WINDOW_CLOSED = "window_closed"
LAST_RUN_KEY = "reminders_last_run"
N8N_IS_QUIET_SECONDS = 300

# Only visits booked in a WhatsApp chat. The number comes from Meta (external_id), never from what
# somebody typed, so a made-up number on the website or in the API cannot get a message.
ON_WHATSAPP = and_(
    Appointment.channel == Channel.WHATSAPP,
    ChatSession.channel == Channel.WHATSAPP,
    ChatSession.external_id.is_not(None),
)


def utc_now() -> datetime:
    return datetime.now(UTC)


# When


@dataclass(frozen=True)
class Planned:
    kind: ReminderKind
    due_at: datetime
    until: datetime  # too late from here on


def plan(start_at: datetime, time_set_at: datetime, demo: bool) -> list[Planned]:
    """The reminders of one visit, earliest first. Only one of them can be due at any moment."""
    if demo:
        due = {kind: time_set_at + wait for kind, wait in DEMO_AFTER_BOOKING.items()}
        end = min(start_at, due[ReminderKind.HOURS_BEFORE] + DEMO_MAX_LATE)
    else:
        due = {kind: start_at - before for kind, before in BEFORE_VISIT.items()}
        end = start_at
    first, second = due[ReminderKind.DAY_BEFORE], due[ReminderKind.HOURS_BEFORE]
    planned = [
        Planned(ReminderKind.DAY_BEFORE, first, min(second, end)),
        Planned(ReminderKind.HOURS_BEFORE, second, end),
    ]
    # A visit booked 5 hours ahead needs no reminder "24 hours before".
    return [item for item in planned if time_set_at <= item.due_at < item.until]


# Sending


class RunResult(BaseModel):
    """What n8n gets back and keeps in its history: numbers only."""

    queued: int = 0
    skipped: int = 0  # not allowed by WhatsApp, see the dashboard
    waiting: int = 0  # the patient or staff are busy in the chat, so it is tried again
    failed: int = 0


class Reminders:
    def __init__(
        self, session: AsyncSession, redis: Redis, clock: Callable[[], datetime] = utc_now
    ) -> None:
        self.session = session
        self.redis = redis
        self.clock = clock

    async def run(self) -> RunResult:
        """Put every due reminder in the send queue. Safe to call at any time and twice at once."""
        result = RunResult()
        for appointment_id, session_id, kind in await self._due():
            lock = ChatLock(self.redis)
            try:
                await lock.acquire(session_id)
                outcome = await self._send(appointment_id, kind)
                await self.session.commit()
            except ChatBusy:
                outcome = "waiting"  # an answer to this patient is being written right now
            except Exception:
                logger.exception("A reminder for appointment %s failed", appointment_id)
                await self.session.rollback()
                outcome = "failed"
            finally:
                await lock.release()
            if outcome:
                setattr(result, outcome, getattr(result, outcome) + 1)
            if outcome in ("queued", "skipped"):
                logger.warning("Reminder %s of appointment %s: %s", kind, appointment_id, outcome)
                await Live(self.redis).publish(session_id)
        await self.redis.set(LAST_RUN_KEY, self.clock().isoformat(), ex=N8N_IS_QUIET_SECONDS)
        return result

    async def _due(self) -> list[tuple[int, uuid.UUID, ReminderKind]]:
        now = self.clock()
        rows = await self.session.execute(
            select(Appointment.id, Appointment.session_id, Appointment.time_set_at, Slot.start_at)
            .join(Appointment.slot)
            .join(ChatSession, ChatSession.id == Appointment.session_id)
            .where(ON_WHATSAPP, Appointment.status.in_(CHANGEABLE), Slot.start_at > now)
            .order_by(Slot.start_at, Appointment.id)
        )
        due = [
            (row, item.kind)
            for row in rows
            for item in plan(row.start_at, row.time_set_at, settings.demo_mode)
            if item.due_at <= now < item.until
        ]
        done = set(
            await self.session.execute(
                select(Reminder.appointment_id, Reminder.kind, Reminder.time_set_at).where(
                    Reminder.appointment_id.in_([row.id for row, _ in due])
                )
            )
        )
        await self.session.commit()
        return [
            (row.id, row.session_id, kind)
            for row, kind in due
            if (row.id, kind, row.time_set_at) not in done
        ]

    async def _send(self, appointment_id: int, kind: ReminderKind) -> str | None:
        """Claim one reminder and write its message. The caller commits both together."""
        now = self.clock()
        # Read again with the chat locked: the patient may have just cancelled or moved the visit.
        row = (
            await self.session.execute(
                select(
                    Appointment.booking_reference,
                    Appointment.time_set_at,
                    Appointment.slot_id,
                    Slot.start_at,
                    Patient.full_name,
                    ChatSession.id.label("session_id"),
                    ChatSession.state,
                    ChatSession.language,
                    ChatSession.context,
                    ChatSession.last_activity_at,
                    ChatSession.last_patient_message_at,
                )
                .join(Appointment.slot)
                .join(Appointment.patient)
                .join(ChatSession, ChatSession.id == Appointment.session_id)
                .where(Appointment.id == appointment_id, Appointment.status.in_(CHANGEABLE))
                .with_for_update(of=Appointment)
            )
        ).one_or_none()
        if row is None:
            return None
        planned = plan(row.start_at, row.time_set_at, settings.demo_mode)
        if not any(item.kind == kind and item.due_at <= now < item.until for item in planned):
            return None
        context = ChatContext.model_validate(row.context)
        asking = row.state == SessionState.AI_ACTIVE and context.step is not None
        if row.state == SessionState.HUMAN_HANDOFF:
            return "waiting"
        if asking and row.last_activity_at > now - SILENCE:
            return "waiting"

        window_is_open = is_open(row.last_patient_message_at, now)
        reminder_id = await self.session.scalar(
            insert(Reminder)
            .values(
                appointment_id=appointment_id,
                kind=kind,
                time_set_at=row.time_set_at,
                skipped=None if window_is_open else WINDOW_CLOSED,
            )
            .on_conflict_do_nothing()
            .returning(Reminder.id)
        )
        if reminder_id is None:
            return None  # another run was faster
        if not window_is_open:
            return "skipped"

        slot = await MockPMS(self.session).get_slot(row.slot_id)
        language = row.language
        text = say(
            "reminder",
            language,
            name=row.full_name,
            doctor=name_of(slot, language, "doctor_name"),
            branch=name_of(slot, language, "branch_name"),
            time=appointment_label(slot.start_local, slot.timezone, language),
            reference=row.booking_reference,
        )
        options = [
            Option(value=f"{value}:{reminder_id}", label=label(value, language))
            for value in BUTTONS
        ]
        # A typed "1" always answers the open question, so then the reminder shows no numbers.
        numbered = row.state == SessionState.AI_ACTIVE and not asking
        store = ChatStore(self.session)
        if numbered:
            context.options = options
            await store.save_context(row.session_id, context.model_dump(mode="json"))
        data = {
            "options": [option.model_dump() for option in options],
            "reminder": reminder_id,
            "numbered": numbered,
        }
        message_id = await store.add_message(row.session_id, Sender.AI, text, data)
        reminder = await self.session.get(Reminder, reminder_id)
        reminder.message_id = message_id
        await self.session.flush()
        return "queued"


# After sending


class SentReminder(BaseModel):
    booking_reference: str
    is_current: bool  # false when the visit has been moved to another time since


async def find_reminder(
    session: AsyncSession, reminder_id: int, session_id: uuid.UUID
) -> SentReminder | None:
    """The visit behind a pressed button, only if this chat made the booking."""
    row = (
        await session.execute(
            select(
                Appointment.booking_reference,
                (Appointment.time_set_at == Reminder.time_set_at).label("is_current"),
            )
            .select_from(Reminder)
            .join(Appointment, Appointment.id == Reminder.appointment_id)
            .where(Reminder.id == reminder_id, Appointment.session_id == session_id)
        )
    ).one_or_none()
    return SentReminder(**row._mapping) if row else None


async def is_outdated(session: AsyncSession, reminder_id: int, now: datetime) -> bool:
    """Asked just before sending: the visit may have been cancelled while the message waited."""
    valid = await session.scalar(
        select(Reminder.id)
        .join(Appointment, Appointment.id == Reminder.appointment_id)
        .join(Appointment.slot)
        .where(
            Reminder.id == reminder_id,
            Reminder.time_set_at == Appointment.time_set_at,
            Appointment.status.in_(CHANGEABLE),
            Slot.start_at > now,
        )
    )
    return valid is None


# For the dashboard


class ReminderInfo(BaseModel):
    kind: ReminderKind
    due_at: datetime | None
    # planned, waiting, missed, skipped, or the delivery status of the message
    status: str
    reason: str | None = None


class ReminderOverview(BaseModel):
    demo_mode: bool
    n8n_is_running: bool
    # By booking reference. Visits from the website never get a reminder and are left out.
    appointments: dict[str, list[ReminderInfo]]


async def overview(
    session: AsyncSession, redis: Redis, clock: Callable[[], datetime] = utc_now
) -> ReminderOverview:
    now = clock()
    visits = (
        await session.execute(
            select(
                Appointment.id,
                Appointment.booking_reference,
                Appointment.time_set_at,
                Slot.start_at,
            )
            .join(Appointment.slot)
            .join(ChatSession, ChatSession.id == Appointment.session_id)
            .where(
                ON_WHATSAPP,
                Appointment.status.in_(CHANGEABLE),
                Slot.start_at > now - timedelta(days=1),
            )
        )
    ).all()
    sent = {
        (row.appointment_id, row.time_set_at, row.kind): row
        for row in await session.execute(
            select(
                Reminder.appointment_id,
                Reminder.time_set_at,
                Reminder.kind,
                Reminder.skipped,
                Message.delivery,
                Message.delivery_error,
            )
            .outerjoin(Message, Message.id == Reminder.message_id)
            .where(Reminder.appointment_id.in_([visit.id for visit in visits]))
        )
    }
    found = {}
    for visit in visits:
        planned = {
            item.kind: item for item in plan(visit.start_at, visit.time_set_at, settings.demo_mode)
        }
        lines = []
        for kind in ReminderKind:
            item = planned.get(kind)
            row = sent.get((visit.id, visit.time_set_at, kind))
            due_at = item.due_at if item else None
            if row and row.skipped:
                info = ReminderInfo(kind=kind, due_at=due_at, status="skipped", reason=row.skipped)
            elif row:
                info = ReminderInfo(
                    kind=kind, due_at=due_at, status=row.delivery, reason=row.delivery_error
                )
            elif item:
                late = "waiting" if now < item.until else "missed"
                status = "planned" if now < item.due_at else late
                info = ReminderInfo(kind=kind, due_at=due_at, status=status)
            else:
                continue
            lines.append(info)
        found[visit.booking_reference] = lines
    return ReminderOverview(
        demo_mode=settings.demo_mode,
        n8n_is_running=bool(await redis.exists(LAST_RUN_KEY)),
        appointments=found,
    )

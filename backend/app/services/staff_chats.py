"""What staff see and do on the dashboard: the chat list, one chat, take, reply and finish."""

import uuid
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel
from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import distinct_on

from app.agents.handoff import tell_patient
from app.agents.replies import LABELS, say
from app.agents.state import Card, ChatContext, Notice
from app.models import (
    AlertOutcome,
    AlertReason,
    Appointment,
    Channel,
    ChatSession,
    Delivery,
    Language,
    Message,
    Patient,
    Sender,
    SessionState,
    StaffAlert,
)
from app.services.booking import BookingService
from app.services.chat_store import ChatStore
from app.services.insurance import MockInsurance
from app.services.pms import AppointmentInfo
from app.services.redact import mask_ids, mask_known_phone, mask_number
from app.services.tunnel_check import DOWN_KEY
from app.whatsapp.outbox import PROBLEM_KEY
from app.whatsapp.window import WINDOW, is_open

ENDED_CHATS = 20


class StaffError(Exception):
    """Something the staff member can act on. The API turns it into a JSON error."""

    def __init__(self, status_code: int, code: str, message: str, taken_by: str | None = None):
        self.status_code = status_code
        self.code = code
        self.message = message
        self.taken_by = taken_by


def _not_found() -> StaffError:
    return StaffError(404, "CHAT_NOT_FOUND", "This chat does not exist or never needed staff.")


def _ended() -> StaffError:
    return StaffError(409, "CHAT_ENDED", "This chat is no longer waiting for staff.")


def _not_yours(taken_by: str | None) -> StaffError:
    if taken_by is None:
        return StaffError(409, "NOT_TAKEN", "Take this chat first.")
    return StaffError(409, "TAKEN", f"{taken_by} has this chat.", taken_by)


class Words(BaseModel):
    en: str
    ar: str


class OpenChat(BaseModel):
    session_id: uuid.UUID
    channel: Channel
    language: Language
    patient_name: str | None
    emergency: bool
    reason: AlertReason  # the first reason, or emergency if there is one
    waiting_seconds: int
    taken_by: str | None
    last_text: str | None  # the last message of the patient or staff
    needs_reply: bool  # the patient wrote last


class EndedChat(BaseModel):
    session_id: uuid.UUID
    channel: Channel
    patient_name: str | None
    reason: AlertReason
    outcome: AlertOutcome | None
    closed_by: str | None
    closed_at: datetime
    answered: bool  # false when the patient never got a reply from staff


class ChatList(BaseModel):
    open: list[OpenChat]
    ended: list[EndedChat]
    # Meta's error code while nothing can be sent, such as 190 for an expired token
    whatsapp_problem: str | None = None
    tunnel_down: bool = False  # the public address has stopped, so nothing arrives either


class TranscriptMessage(BaseModel):
    id: int
    sender: Sender
    text: str
    created_at: datetime
    staff_name: str | None = None
    notice: Notice | None = None
    card: Card | None = None
    delivery: Delivery | None = None  # only on WhatsApp
    delivery_error: str | None = None


class PatientInfo(BaseModel):
    """Everything known about the patient. ID and policy numbers are masked.

    The phone is complete, because staff may need to call. The dashboard shows it only after a
    click on "Show", and the rest of the answer has only its last 4 digits.
    """

    name: str | None
    phone: str | None
    national_id: str | None
    insurance: Words | None
    insurance_number: str | None
    symptoms: str | None
    duration: Words | None
    age: Words | None
    specialty: Words | None
    branch: Words | None


class ChatDetail(BaseModel):
    session_id: uuid.UUID
    channel: Channel
    language: Language
    state: SessionState
    taken_by: str | None
    emergency: bool
    reason: AlertReason
    last_alert_id: int | None  # sent back when the chat is finished
    reply_until: datetime | None  # WhatsApp allows replies only until then
    messages: list[TranscriptMessage]
    patient: PatientInfo
    appointments: list[AppointmentInfo]


class StaffChats:
    def __init__(self, store: ChatStore, booking: BookingService) -> None:
        self.store = store
        self.session = store.session
        self.booking = booking

    # Reading

    async def overview(self) -> ChatList:
        return ChatList(
            open=await self._open_chats(),
            ended=await self._ended_chats(),
            whatsapp_problem=await self.booking.lock.redis.get(PROBLEM_KEY),
            tunnel_down=bool(await self.booking.lock.redis.exists(DOWN_KEY)),
        )

    async def _open_chats(self) -> list[OpenChat]:
        chats = (
            await self.session.execute(
                select(
                    ChatSession.id,
                    ChatSession.channel,
                    ChatSession.language,
                    ChatSession.context,
                    ChatSession.external_id,
                    ChatSession.taken_by,
                ).where(ChatSession.state == SessionState.HUMAN_HANDOFF)
            )
        ).all()
        ids = [chat.id for chat in chats]
        alerts: dict[uuid.UUID, list[StaffAlert]] = {}
        for alert in await self.session.scalars(
            select(StaffAlert)
            .where(StaffAlert.session_id.in_(ids), StaffAlert.closed_at.is_(None))
            .order_by(StaffAlert.id)
        ):
            alerts.setdefault(alert.session_id, []).append(alert)
        last_messages = {
            row.session_id: row
            for row in await self.session.execute(
                select(Message.session_id, Message.sender, Message.text)
                .where(Message.session_id.in_(ids), Message.sender != Sender.AI)
                .ext(distinct_on(Message.session_id))
                .order_by(Message.session_id, Message.id.desc())
            )
        }
        names = await self._booked_names(ids)
        now = datetime.now(UTC)
        found = []
        for chat in chats:
            open_alerts, last = alerts.get(chat.id, []), last_messages.get(chat.id)
            since = open_alerts[0].created_at if open_alerts else now
            reason = _main_reason(open_alerts)
            phone = chat.context.get("phone") or chat.external_id
            found.append(
                OpenChat(
                    session_id=chat.id,
                    channel=chat.channel,
                    language=chat.language,
                    patient_name=chat.context.get("full_name") or names.get(chat.id),
                    emergency=reason == AlertReason.EMERGENCY,
                    reason=reason,
                    waiting_seconds=max(int((now - since).total_seconds()), 0),
                    taken_by=chat.taken_by,
                    last_text=mask_known_phone(last.text, phone) if last else None,
                    needs_reply=last is not None and last.sender == Sender.PATIENT,
                )
            )
        # Emergencies first, then chats that nobody has, then the longest waiting time.
        found.sort(key=lambda c: (not c.emergency, c.taken_by is not None, -c.waiting_seconds))
        return found

    async def _ended_chats(self) -> list[EndedChat]:
        """Handoffs of the last 24 hours, so one that timed out without a reply stays visible."""
        answered = (
            select(Message.id)
            .where(
                Message.session_id == StaffAlert.session_id,
                Message.sender == Sender.STAFF,
                Message.created_at >= StaffAlert.created_at,
            )
            .exists()
        )
        latest = (
            select(
                StaffAlert.session_id,
                ChatSession.channel,
                StaffAlert.reason,
                StaffAlert.outcome,
                StaffAlert.closed_by,
                StaffAlert.closed_at,
                answered.label("answered"),
                ChatSession.context["full_name"].astext.label("patient_name"),
            )
            .join(ChatSession, ChatSession.id == StaffAlert.session_id)
            .where(
                StaffAlert.closed_at > datetime.now(UTC) - timedelta(days=1),
                ChatSession.state != SessionState.HUMAN_HANDOFF,
            )
            .ext(distinct_on(StaffAlert.session_id))
            .order_by(StaffAlert.session_id, StaffAlert.closed_at.desc(), StaffAlert.id)
            .subquery()
        )
        rows = await self.session.execute(
            select(latest).order_by(latest.c.closed_at.desc()).limit(ENDED_CHATS)
        )
        ended = [EndedChat(**row) for row in rows.mappings()]
        names = await self._booked_names([chat.session_id for chat in ended])
        for chat in ended:
            chat.patient_name = chat.patient_name or names.get(chat.session_id)
        return ended

    async def _booked_names(self, session_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
        """After a booking the chat forgets the name, but the appointment has it."""
        rows = await self.session.execute(
            select(Appointment.session_id, Patient.full_name)
            .join(Appointment.patient)
            .where(Appointment.session_id.in_(session_ids))
            .order_by(Appointment.id)
        )
        return {row.session_id: row.full_name for row in rows}

    async def detail(self, session_id: uuid.UUID) -> ChatDetail:
        row = (
            await self.session.execute(
                select(
                    ChatSession.channel,
                    ChatSession.language,
                    ChatSession.state,
                    ChatSession.taken_by,
                    ChatSession.context,
                    ChatSession.external_id,
                    ChatSession.last_patient_message_at,
                ).where(ChatSession.id == session_id)
            )
        ).one_or_none()
        alerts = list(
            await self.session.scalars(
                select(StaffAlert)
                .where(StaffAlert.session_id == session_id)
                .order_by(StaffAlert.id)
            )
        )
        if row is None or not alerts:  # staff only see chats that were handed to them
            raise _not_found()
        waiting = [alert for alert in alerts if alert.closed_at is None]
        reason = _main_reason(waiting or alerts[-1:])
        patient = await self._patient(session_id, ChatContext.model_validate(row.context))
        on_whatsapp = row.channel == Channel.WHATSAPP
        if on_whatsapp:
            patient.phone = f"+{row.external_id}"
        return ChatDetail(
            session_id=session_id,
            channel=row.channel,
            language=row.language,
            state=row.state,
            taken_by=row.taken_by,
            emergency=bool(waiting) and reason == AlertReason.EMERGENCY,
            reason=reason,
            last_alert_id=alerts[-1].id,
            reply_until=row.last_patient_message_at + WINDOW if on_whatsapp else None,
            messages=[
                TranscriptMessage(
                    **_hide_phone(m.data or {}, patient.phone),
                    id=m.id,
                    sender=m.sender,
                    text=mask_known_phone(m.text, patient.phone),
                    created_at=m.created_at,
                    delivery=m.delivery,
                    delivery_error=m.delivery_error,
                )
                for m in await self.store.messages(session_id)
            ],
            patient=patient,
            appointments=await self.booking.pms.list_appointments(session_id),
        )

    async def _patient(self, session_id: uuid.UUID, context: ChatContext) -> PatientInfo:
        booked = await self.session.scalar(
            select(Patient)
            .join(Appointment, Appointment.patient_id == Patient.id)
            .where(Appointment.session_id == session_id)
            .order_by(Appointment.id.desc())
            .limit(1)
        )
        branches = await self.booking.pms.list_branches()
        names = {branch.code: branch for branch in branches}
        names |= {item.code: item for branch in branches for item in branch.specialties}
        names |= {provider.code: provider for provider in MockInsurance().providers()}

        def name(code: str | None) -> Words | None:
            item = names.get(code)
            return Words(en=item.name_en, ar=item.name_ar) if item else None

        self_pay = Words(en=say("self_pay", Language.ENGLISH), ar=say("self_pay", Language.ARABIC))
        insurance = name(context.insurance)
        if context.insurance == "none":
            insurance = self_pay
        if not context.insurance and booked:
            provider = booked.insurance_provider
            insurance = name(provider) or Words(en=provider, ar=provider) if provider else self_pay
        national_id = context.national_id or (booked and booked.national_id)
        policy = context.insurance_number or (booked and booked.insurance_number)
        return PatientInfo(
            name=context.full_name or (booked and booked.full_name),
            phone=context.phone or (booked and booked.phone),
            # Already masked when saved. Masked again, so a mistake there cannot show a number.
            national_id=mask_number(national_id) if national_id else None,
            insurance=insurance,
            insurance_number=mask_number(policy) if policy else None,
            symptoms=context.reason,
            duration=_label("duration", context.duration),
            age=_label("age", context.age),
            specialty=name(context.specialty),
            branch=name(context.branch),
        )

    # Working on a chat

    async def take(self, session_id: uuid.UUID, staff: str, taken_from: str | None) -> None:
        """Give the chat to one staff member.

        `taken_from` is who has the chat on the caller's screen. A single UPDATE compares it with
        the database, so when two people press the button at the same moment only one wins.
        """
        taken = await self.session.scalar(
            update(ChatSession)
            .where(
                ChatSession.id == session_id,
                ChatSession.state == SessionState.HUMAN_HANDOFF,
                or_(
                    ChatSession.taken_by.is_not_distinct_from(taken_from),
                    ChatSession.taken_by == staff,  # a double click
                ),
            )
            .values(taken_by=staff, taken_at=func.now(), last_activity_at=func.now())
            .returning(ChatSession.id)
        )
        if taken is None:
            chat = await self.store.find(session_id)
            if chat is None:
                raise _not_found()
            if chat.state != SessionState.HUMAN_HANDOFF:
                raise _ended()
            raise _not_yours(chat.taken_by)
        await self.store.commit()

    async def reply(self, session_id: uuid.UUID, staff: str, text: str) -> None:
        await self._lock_own_chat(session_id, staff)
        await self._check_window(session_id)
        await self.store.add_message(
            session_id, Sender.STAFF, mask_ids(text), {"staff_name": staff}
        )
        await self.store.touch(session_id)
        await self.store.commit()

    async def send_again(self, session_id: uuid.UUID, staff: str, message_id: int) -> None:
        """Put a WhatsApp message that failed back in the queue."""
        await self._lock_own_chat(session_id, staff)
        await self._check_window(session_id)
        await self.session.execute(
            update(Message)
            .where(
                Message.id == message_id,
                Message.session_id == session_id,
                Message.delivery == Delivery.FAILED,
            )
            .values(delivery=Delivery.PENDING, delivery_error=None)
        )
        await self.store.commit()

    async def _check_window(self, session_id: uuid.UUID) -> None:
        chat = (
            await self.session.execute(
                select(ChatSession.channel, ChatSession.last_patient_message_at).where(
                    ChatSession.id == session_id
                )
            )
        ).one()
        if chat.channel == Channel.WHATSAPP and not is_open(chat.last_patient_message_at):
            raise StaffError(409, "WINDOW_CLOSED", "WhatsApp allows a reply only within 24 hours.")

    async def finish(
        self, session_id: uuid.UUID, staff: str, outcome: AlertOutcome, last_alert_id: int
    ) -> None:
        """Give the chat back to the AI, or close it. This also closes an emergency."""
        await self._lock_own_chat(session_id, staff)
        new_emergency = await self.session.scalar(
            select(StaffAlert.id)
            .where(
                StaffAlert.session_id == session_id,
                StaffAlert.id > last_alert_id,
                StaffAlert.reason == AlertReason.EMERGENCY,
                StaffAlert.closed_at.is_(None),
            )
            .limit(1)
        )
        if new_emergency:
            raise StaffError(409, "NEW_EMERGENCY", "A new emergency message has just arrived.")
        await self.store.close_handoff(session_id, outcome, staff)
        await tell_patient(self.store, self.booking, session_id, outcome)
        await self.store.commit()

    async def release_all(self, staff: str) -> list[uuid.UUID]:
        """After a logout, this person's chats wait for somebody else again."""
        released = await self.session.scalars(
            update(ChatSession)
            .where(ChatSession.taken_by == staff)
            .values(taken_by=None, taken_at=None)
            .returning(ChatSession.id)
        )
        found = list(released)
        await self.store.commit()
        return found

    async def _lock_own_chat(self, session_id: uuid.UUID, staff: str) -> None:
        """Lock the row, so the chat cannot change hands or time out until the commit."""
        chat = (
            await self.session.execute(
                select(ChatSession.state, ChatSession.taken_by)
                .where(ChatSession.id == session_id)
                .with_for_update()
            )
        ).one_or_none()
        if chat is None:
            raise _not_found()
        if chat.state != SessionState.HUMAN_HANDOFF:
            raise _ended()
        if chat.taken_by != staff:
            raise _not_yours(chat.taken_by)


def _main_reason(alerts: list[StaffAlert]) -> AlertReason:
    reasons = [alert.reason for alert in alerts]
    if AlertReason.EMERGENCY in reasons:
        return AlertReason.EMERGENCY
    return reasons[0] if reasons else AlertReason.PATIENT_REQUEST


def _label(kind: str, value: str | None) -> Words | None:
    """The words of a pressed button, or the patient's own words."""
    if not value:
        return None
    label = LABELS.get(f"{kind}:{value}")
    return (
        Words(en=label[Language.ENGLISH], ar=label[Language.ARABIC])
        if label
        else Words(en=value, ar=value)
    )


def _hide_phone(data: dict, phone: str | None) -> dict:
    """The booking card of a message repeats the phone, once alone and once inside its text."""
    card = data.get("card")
    if not card:
        return data
    hidden = {key: mask_known_phone(card[key], phone) for key in ("phone", "replaces")}
    return data | {"card": card | hidden}

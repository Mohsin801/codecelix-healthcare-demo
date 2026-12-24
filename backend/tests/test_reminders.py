"""When a reminder is sent, and when it is not. The clock is fake, and so is Meta."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from app.agents.state import Step
from app.config import settings
from app.models import (
    AlertOutcome,
    Appointment,
    AppointmentStatus,
    ChatSession,
    Delivery,
    Patient,
    Reminder,
    ReminderKind,
    Slot,
)
from app.services.chat_store import ChatStore
from app.services.reminders import Reminders, plan
from app.whatsapp.client import SendError
from tests.whatsapp_helpers import buttons_of, text_of

DAY, HOURS = ReminderKind.DAY_BEFORE, ReminderKind.HOURS_BEFORE
NOW = datetime(2026, 12, 27, 12, tzinfo=UTC)
NOTHING = {"queued": 0, "skipped": 0, "waiting": 0, "failed": 0}


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)


async def visit_in(session, hours: float) -> None:
    """Move the only booked slot, without the chat knowing. The fake clinic opens tomorrow."""
    start = datetime.now(UTC) + timedelta(hours=hours)
    slot_id = await session.scalar(select(Appointment.slot_id))
    await session.execute(
        update(Slot)
        .where(Slot.id == slot_id)
        .values(start_at=start, end_at=start + timedelta(minutes=30))
    )


async def rows(session) -> list[Reminder]:
    found = await session.scalars(
        select(Reminder).order_by(Reminder.id).execution_options(populate_existing=True)
    )
    return list(found)


# The rules, without a database


def due(start_in: timedelta, booked_ago: timedelta, demo: bool = False) -> list[ReminderKind]:
    planned = plan(NOW + start_in, NOW - booked_ago, demo)
    return [item.kind for item in planned if item.due_at <= NOW < item.until]


H, M, S = timedelta(hours=1), timedelta(minutes=1), timedelta(seconds=1)


@pytest.mark.parametrize(
    ("start_in", "expected"),
    [
        (24 * H + S, []),
        (24 * H, [DAY]),
        (2 * H + S, [DAY]),  # the server was off, and the second one is not due yet
        (2 * H, [HOURS]),  # never both
        (S, [HOURS]),
        (0 * H, []),
        (-H, []),
    ],
)
def test_normal_times(start_in, expected):
    assert due(start_in, booked_ago=72 * H) == expected


def test_a_visit_booked_late_has_no_first_reminder():
    assert due(5 * H, booked_ago=H) == []
    assert due(2 * H, booked_ago=4 * H) == [HOURS]
    assert due(H, booked_ago=10 * M) == []


@pytest.mark.parametrize(
    ("booked_ago", "expected"),
    [
        (59 * S, []),
        (60 * S, [DAY]),
        (119 * S, [DAY]),
        (120 * S, [HOURS]),
        (12 * M - S, [HOURS]),
        (12 * M, []),  # an old booking, when the demo mode is switched on
        (72 * H, []),
    ],
)
def test_demo_times(booked_ago, expected):
    assert due(100 * H, booked_ago, demo=True) == expected


def test_no_demo_reminder_after_the_visit_has_started():
    assert due(-S, 90 * S, demo=True) == []


# Sending


async def test_two_reminders_in_the_demo(phone, session, demo):
    await phone.book()
    assert (await phone.remind(seconds=50)).model_dump() == NOTHING
    result = await phone.remind(seconds=70)
    assert result.model_dump() == NOTHING | {"queued": 1}
    message = phone.meta.sent[-1]
    text = text_of(message)
    reference = await session.scalar(select(Appointment.booking_reference))
    assert all(part in text for part in ("Reminder", "Sara Test", "Dubai Clinic", reference))
    assert "(Dubai time)" in text
    assert [value.rpartition(":")[0] for value in buttons_of(message)] == [
        *("reminder:confirm", "reminder:move", "reminder:cancel")
    ]
    assert message["to"] == phone.number
    sent = len(phone.meta.sent)
    assert (await phone.remind(seconds=100)).model_dump() == NOTHING
    assert len(phone.meta.sent) == sent
    assert (await phone.remind(seconds=130)).queued == 1
    assert (await phone.remind(seconds=160)).model_dump() == NOTHING
    assert [row.kind for row in await rows(session)] == [DAY, HOURS]


async def test_an_arabic_patient_gets_an_arabic_reminder(phone, demo):
    await phone.book()
    await phone.write("شكرا")
    await phone.remind(seconds=70)
    assert "تذكير" in text_of(phone.meta.sent[-1]) and "بتوقيت دبي" in text_of(phone.meta.sent[-1])


async def test_24_and_2_hours_before(phone, session):
    await phone.book()
    await visit_in(session, 30)
    assert (await phone.remind(hours=5.9)).model_dump() == NOTHING
    assert (await phone.remind(hours=6.1)).queued == 1
    assert (await phone.remind(hours=6.2)).model_dump() == NOTHING
    # The patient answers, which opens the window again for the second one.
    await session.execute(
        update(ChatSession).values(last_patient_message_at=datetime.now(UTC) + 7 * H)
    )
    assert (await phone.remind(hours=28.1)).queued == 1
    assert (await phone.remind(hours=30.1)).model_dump() == NOTHING


async def test_after_24_hours_nothing_is_sent_and_the_reason_is_saved(phone, session):
    await phone.book()
    await visit_in(session, 72)
    before = len(phone.meta.sent)
    assert (await phone.remind(hours=48.1)).model_dump() == NOTHING | {"skipped": 1}
    assert (await phone.remind(hours=48.2)).model_dump() == NOTHING  # decided once
    assert len(phone.meta.sent) == before
    [row] = await rows(session)
    assert (row.skipped, row.message_id) == ("window_closed", None)


async def test_a_cancelled_visit_gets_nothing(phone, session, demo):
    await phone.book()
    await phone.write("cancel")
    await phone.press("change:cancel")
    await phone.press("change:yes_cancel")
    assert (await phone.remind(seconds=70)).model_dump() == NOTHING
    assert await rows(session) == []


async def move(phone, slot: str | None = None) -> str:
    """Move the only visit. Returns the button of the old time."""
    old = await phone.session.scalar(select(Appointment.slot_id))
    await phone.write("my appointments")
    await phone.press("change:move")
    await phone.press(phone.first("day"))
    await phone.press(slot or phone.first("slot"))
    await phone.press("change:yes_move")
    assert await phone.session.scalar(select(Appointment.slot_id)) != old
    return f"slot:{old}"


async def test_a_moved_visit_gets_new_reminders_also_when_it_moves_back(phone, session, demo):
    await phone.book()
    assert (await phone.remind(seconds=70)).queued == 1
    first_slot = await move(phone)
    assert (await phone.remind(seconds=30)).model_dump() == NOTHING  # counted from the move
    assert (await phone.remind(seconds=70)).queued == 1
    await move(phone, first_slot)
    assert (await phone.remind(seconds=70)).queued == 1
    found = await rows(session)
    assert [row.kind for row in found] == [DAY] * 3
    assert len({row.time_set_at for row in found}) == 3


async def test_an_old_booking_gets_nothing_when_the_demo_starts(phone, session, demo):
    await phone.book()
    assert (await phone.remind(hours=3)).model_dump() == NOTHING


# Between the claim and the sending


async def claim_only(phone, **later) -> None:
    """The run is saved, but the server stops before the queue has sent anything."""
    phone.later = timedelta(**later)
    result = await Reminders(phone.session, phone.redis, phone.clock).run()
    assert result.queued == 1


async def test_a_restart_sends_the_claimed_reminder_once(phone, session, demo):
    await phone.book()
    await claim_only(phone, seconds=70)
    before = len(phone.meta.sent)
    assert (await phone.remind(seconds=80)).queued == 0  # a new server: the queue still has it
    await phone.deliver()
    assert len(phone.meta.sent) == before + 1


@pytest.mark.parametrize("change", ["cancelled", "moved", "started"])
async def test_a_reminder_that_waited_too_long_is_not_sent(phone, session, demo, change):
    await phone.book()
    await claim_only(phone, seconds=70)
    if change == "cancelled":
        await session.execute(update(Appointment).values(status=AppointmentStatus.CANCELLED))
    elif change == "moved":
        await session.execute(update(Appointment).values(time_set_at=datetime.now(UTC) + S))
    else:
        await visit_in(session, -0.1)
    before = len(phone.meta.sent)
    await phone.deliver()
    assert len(phone.meta.sent) == before
    last = (await phone.transcript())[-1]
    assert (last.delivery, last.delivery_error) == (Delivery.FAILED, "outdated")


async def test_no_answer_from_meta_is_not_sent_again(phone, demo):
    await phone.book()
    phone.meta.errors = [SendError("no_answer")]
    before = len(phone.meta.sent)
    await phone.remind(seconds=70)
    await phone.remind(seconds=90)
    assert len(phone.meta.sent) == before
    assert (await phone.transcript())[-1].delivery_error == "no_answer"


async def test_one_broken_reminder_does_not_stop_the_others(phone, session, demo, monkeypatch):
    await phone.book()
    await phone.second_phone("971500000068").book("Omar Test")
    real, calls = ChatStore.add_message, []

    async def fails_once(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError
        return await real(*args, **kwargs)

    monkeypatch.setattr(ChatStore, "add_message", fails_once)
    result = await phone.remind(seconds=70)
    assert (result.failed, result.queued) == (1, 1)
    assert (await phone.remind(seconds=80)).queued == 1  # the broken one was not claimed


# Who


async def test_a_website_booking_gets_nothing(client, session, phone, demo):
    """Also when somebody calls the API and says that a made-up number is on WhatsApp."""
    slots = list(await session.scalars(select(Slot.id).order_by(Slot.id).limit(2)))
    for slot_id, channel in zip(slots, ("web", "whatsapp"), strict=True):
        ids = {"slot_id": slot_id, "session_id": str(uuid.uuid4())}
        assert (await client.post("/api/v1/pms/reserve", json=ids)).status_code == 200
        patient = {"full_name": "Fake Person", "phone": "+971500000099", "language": "en"}
        body = ids | {"channel": channel, "patient": patient}
        assert (await client.post("/api/v1/pms/booking", json=body)).status_code == 201
    assert (await phone.remind(seconds=70)).model_dump() == NOTHING
    assert phone.meta.sent == []


async def test_the_number_of_meta_is_used_not_a_saved_one(phone, session, demo):
    await phone.book()
    await session.execute(update(Patient).values(phone="+971500000099"))
    await phone.remind(seconds=70)
    assert phone.meta.sent[-1]["to"] == phone.number


# While somebody is busy in the chat


async def test_it_waits_while_the_patient_answers_a_question(phone, session, demo):
    await phone.book()
    await phone.write("book")
    assert (await phone.remind(seconds=70)).model_dump() == NOTHING | {"waiting": 1}
    assert await rows(session) == []
    # Five minutes of silence: it comes now, and only by button, as "1" belongs to the question.
    assert (await phone.remind(minutes=6)).queued == 1
    text = text_of(phone.meta.sent[-1])
    assert "Reminder" in text and "1." not in text
    await phone.write("1")
    assert (await phone.chat()).context["step"] == Step.BRANCH  # "1" chose the department


async def test_it_waits_while_staff_have_the_chat(phone, session, demo):
    await phone.book()
    await phone.write("I want to talk to a person")
    assert (await phone.remind(seconds=70)).model_dump() == NOTHING | {"waiting": 1}
    chat = await phone.chat()
    await ChatStore(session).close_handoff(chat.id, AlertOutcome.CLOSED, "Sara")
    assert (await phone.remind(seconds=80)).queued == 1


async def test_it_waits_while_an_answer_is_being_written(phone, session, redis, demo):
    await phone.book()
    await redis.set(f"chat_lock:{(await phone.chat()).id}", "somebody")
    assert (await phone.remind(seconds=70)).waiting == 1
    assert await session.scalar(select(func.count()).select_from(Reminder)) == 0

"""Confirm, Reschedule and Cancel on a reminder, also when the button is old."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select, update

from app.config import settings
from app.models import Appointment, AppointmentStatus, SessionState, Slot
from tests.chat_helpers import Chat


@pytest.fixture(autouse=True)
def demo(monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)


@pytest.fixture
async def reminded(phone):
    """A patient who has booked and just got the first reminder."""
    await phone.book()
    assert (await phone.remind(seconds=70)).queued == 1
    return phone


async def visit(session, name: str | None = None) -> Appointment:
    found = await session.scalars(
        select(Appointment).order_by(Appointment.id).execution_options(populate_existing=True)
    )
    return list(found)[0]


def button(phone, action: str) -> str:
    """The id that the phone keeps, so it can be pressed later."""
    return phone.buttons[phone.first(f"reminder:{action}")]


async def test_confirm(reminded, session):
    old = button(reminded, "confirm")
    answer = await reminded.press("", old)
    assert "your appointment is confirmed" in answer
    assert (await visit(session)).status == AppointmentStatus.CONFIRMED
    [*_, pressed, _] = await reminded.transcript()
    assert pressed.text == "Confirm"
    assert "already confirmed" in await reminded.press("", old)
    assert (await visit(session)).status == AppointmentStatus.CONFIRMED
    assert (await reminded.remind(seconds=130)).queued == 1  # the second one still comes


@pytest.mark.parametrize("typed", ["1", "confirm", "yes", "ok", "نعم", "١"])
async def test_confirm_by_typing(reminded, session, typed):
    await reminded.write(typed)
    assert (await visit(session)).status == AppointmentStatus.CONFIRMED


async def test_cancel_asks_first(reminded, session):
    old = button(reminded, "cancel")
    assert "Cancel this appointment?" in await reminded.press("", old)
    assert (await visit(session)).status == AppointmentStatus.BOOKED
    assert "is cancelled" in await reminded.press("change:yes_cancel")
    assert (await visit(session)).status == AppointmentStatus.CANCELLED
    for action in ("cancel", "confirm", "move"):
        answer = await reminded.press("", old.replace("cancel", action))
        assert "I changed nothing" in answer
    assert (await visit(session)).status == AppointmentStatus.CANCELLED


async def test_reschedule_to_the_end(reminded, session):
    before = await visit(session)
    old_slot, old_buttons = before.slot_id, reminded.buttons
    assert "Which day" in await reminded.press(reminded.first("reminder:move"))
    await reminded.press(reminded.first("day"))
    await reminded.press(reminded.first("slot"))
    assert "Your appointment is changed" in await reminded.press("change:yes_move")
    after = await visit(session)
    assert after.slot_id != old_slot and after.status == AppointmentStatus.BOOKED

    # The buttons of the old reminder are still on the phone.
    for value, old in old_buttons.items():
        answer = await reminded.press("", old)
        assert "belongs to an old time" in answer, value
        assert "Change the time" in answer  # and the patient can go on from here
    await reminded.write("book")
    answer = await reminded.press("", old)
    assert "is now" in answer and "Which department" in answer  # the open question stays
    now = await visit(session)
    assert (now.slot_id, now.status) == (after.slot_id, AppointmentStatus.BOOKED)


async def test_a_confirmed_visit_that_moves_must_be_confirmed_again(reminded, session):
    old = button(reminded, "move")
    await reminded.press(reminded.first("reminder:confirm"))
    await reminded.press("", old)
    await reminded.press(reminded.first("day"))
    await reminded.press(reminded.first("slot"))
    await reminded.press("change:yes_move")
    assert (await visit(session)).status == AppointmentStatus.BOOKED


async def test_a_visit_that_has_started_does_not_change(reminded, session):
    slot_id = (await visit(session)).slot_id
    await session.execute(
        update(Slot).where(Slot.id == slot_id).values(start_at=datetime(2026, 1, 1, tzinfo=UTC))
    )
    assert "I changed nothing" in await reminded.press(reminded.first("reminder:confirm"))
    assert (await visit(session)).status == AppointmentStatus.BOOKED


async def test_another_patient_cannot_use_the_button(reminded, session):
    stranger = reminded.second_phone("971500000068")
    await stranger.write("hello")
    for action in ("confirm", "cancel", "move"):
        assert "I changed nothing" in await stranger.press("", button(reminded, action))
    assert (await visit(session)).status == AppointmentStatus.BOOKED


async def test_the_website_cannot_use_the_button(reminded, session, client):
    chat = Chat(client)
    await chat.say("hello")
    await chat.press(reminded.first("reminder:confirm"))
    assert (await visit(session)).status == AppointmentStatus.BOOKED


async def test_confirm_in_the_middle_of_another_booking(reminded, session):
    old = button(reminded, "confirm")
    await reminded.write("book")
    await reminded.press("specialty:general")
    answer = await reminded.press("", old)
    assert "your appointment is confirmed" in answer and "Which branch" in answer
    context = (await reminded.chat()).context
    assert (context["step"], context["specialty"]) == ("branch", "general")


async def test_a_reminder_does_not_make_an_open_yes_old(phone, session):
    """The reminder is the newest message, but the "Yes" still belongs to the open question."""
    await phone.book()
    await phone.write("cancel")
    await phone.press("change:cancel")
    yes = phone.buttons["change:yes_cancel"]
    assert (await phone.remind(minutes=6)).queued == 1
    assert "is cancelled" in await phone.press("", yes)
    assert (await visit(session)).status == AppointmentStatus.CANCELLED


async def test_while_staff_have_the_chat_a_button_only_shows_in_the_transcript(reminded, session):
    old = button(reminded, "confirm")
    await reminded.write("I want to talk to a person")
    assert await reminded.press("", old) == ""
    assert (await visit(session)).status == AppointmentStatus.BOOKED
    assert (await reminded.transcript())[-1].text == "Confirm"
    assert (await reminded.chat()).state == SessionState.HUMAN_HANDOFF

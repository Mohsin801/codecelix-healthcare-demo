"""The staff side of a handoff: the list, the transcript, taking, answering and finishing."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, update

from app.config import settings
from app.models import Channel, ChatSession, Message, Sender, StaffAlert
from app.services.booking import BookingService
from app.services.chat_store import ChatStore
from app.services.handoff_timeout import return_quiet_chats
from app.services.pms import MockPMS
from app.services.slot_lock import SlotLock
from app.services.staff_chats import StaffChats
from tests.chat_helpers import Chat, make_clinic
from tests.factories import make_appointment, make_doctor, make_slot
from tests.staff_helpers import StaffBrowser, error_code, set_accounts


@pytest.fixture
async def chat(client, llm, session, monkeypatch):
    set_accounts(monkeypatch)
    session.add_all(make_clinic())
    await session.flush()
    return Chat(client)


@pytest.fixture
async def sara(chat):
    browser = StaffBrowser()
    await browser.log_in("Sara")
    return browser


@pytest.fixture
async def omar(chat):
    browser = StaffBrowser()
    await browser.log_in("Omar")
    return browser


async def saved_chat(chat) -> dict:
    """What the patient's own window shows after a refresh."""
    return (await chat.client.get(f"/api/v1/chat/sessions/{chat.session_id}")).json()


async def set_times(session, chat, *, silent=None, waiting=None):
    """Move this chat back in time, in minutes."""
    now, session_id = datetime.now(UTC), uuid.UUID(chat.session_id)
    if silent is not None:
        silent_since = now - timedelta(minutes=silent)
        await session.execute(
            update(ChatSession)
            .where(ChatSession.id == session_id)
            .values(last_activity_at=silent_since)
        )
    if waiting is not None:
        await session.execute(
            update(StaffAlert)
            .where(StaffAlert.session_id == session_id)
            .values(created_at=now - timedelta(minutes=waiting))
        )


async def talk_to_staff_while_giving_details(chat) -> None:
    """Stops at the question for the national ID and asks for a person."""
    await chat.press("action:symptoms")
    await chat.press("symptom:tooth")
    await chat.press("duration:days")
    await chat.press("age:adult")
    await chat.press(chat.first("branch"))
    await chat.press(chat.first("day"))
    await chat.press(chat.first("slot"))
    await chat.say("Sara Test")
    await chat.say("0501234567")
    assert chat.last["step"] == "national_id"
    await chat.press("action:staff")


# The list


async def test_list_shows_emergencies_first_then_the_longest_waiting(chat, sara, session):
    waiting = {}
    for name, first_message, minutes in [
        ("new", "I want to talk to a person", 1),
        ("old", "I want to talk to a person", 20),
        ("taken", "I want to talk to a person", 25),
        ("emergency", "I have chest pain", 0),
    ]:
        waiting[name] = Chat(chat.client)
        await waiting[name].say(first_message)
        await set_times(session, waiting[name], waiting=minutes)
    await sara.take(waiting["taken"])
    await Chat(chat.client).press("action:book")  # the AI has this one

    rows = (await sara.chats())["open"]

    names = {item.session_id: name for name, item in waiting.items()}
    order = [names[row["session_id"]] for row in rows]
    assert order == ["emergency", "old", "new", "taken"]
    assert [row["emergency"] for row in rows] == [True, False, False, False]
    assert rows[1]["waiting_seconds"] // 60 == 20
    assert rows[3]["taken_by"] == "Sara"


async def test_list_line_of_one_chat(chat, sara):
    await talk_to_staff_while_giving_details(chat)
    await chat.say("هل يوجد أحد؟")

    [row] = (await sara.chats())["open"]

    assert row["patient_name"] == "Sara Test"
    assert row["reason"] == "patient_request"
    assert row["language"] == "ar"
    assert row["last_text"] == "هل يوجد أحد؟"
    assert row["needs_reply"] is True
    await sara.take(chat)
    await sara.reply(chat, "نعم، تفضل")
    [row] = (await sara.chats())["open"]
    assert row["last_text"] == "نعم، تفضل" and row["needs_reply"] is False


async def test_an_emergency_during_a_normal_handoff_moves_to_the_top(chat, sara):
    await chat.say("I want to talk to a person")
    await sara.take(chat)
    await chat.say("I have chest pain")

    [row] = (await sara.chats())["open"]

    assert row["emergency"] and row["reason"] == "emergency"
    assert row["taken_by"] == "Sara"  # she keeps the chat


# One chat


async def test_detail_shows_the_transcript_and_masked_numbers(chat, sara):
    await talk_to_staff_while_giving_details(chat)
    await chat.say("my ID is 784-1990-1234567-1, call me on 0509876543")

    detail = await sara.detail(chat)

    patient = detail["patient"]
    assert (patient["name"], patient["phone"]) == ("Sara Test", "+971501234567")
    assert patient["specialty"] == {"en": "Dentistry", "ar": "طب الأسنان"}
    assert patient["branch"]["en"] == "Dubai Clinic"
    assert patient["duration"]["en"] == "A few days"
    assert [m["sender"] for m in detail["messages"][-3:]] == ["patient", "ai", "patient"]
    last = detail["messages"][-1]["text"]
    assert "1990" not in last and "67-1" in last
    # The open question was the ID, but this is a message to staff. The phone must stay readable.
    assert "0509876543" in last


async def test_detail_after_a_booking(chat, sara):
    await chat.press("action:book")
    for kind in ("specialty", "branch", "day", "slot"):
        await chat.press(chat.first(kind))
    await chat.say("Sara Test")
    await chat.say("0501234567")
    await chat.press("national_id:demo")
    await chat.press("insurance:demo-care")
    await chat.press("policy:demo")
    await chat.press("confirm:yes")
    reference = chat.last["card"]["reference"]
    await chat.press("action:staff")

    detail = await sara.detail(chat)

    # Typed, repeated in the summary and in its card: only the last 4 digits. "Show" has it all.
    transcript = json.dumps(detail["messages"], ensure_ascii=False)
    assert "501234567" not in transcript and "4567" in transcript
    summary = next(m for m in detail["messages"] if m["card"] and m["card"]["kind"] == "summary")
    assert summary["card"]["replaces"] in summary["text"]
    assert detail["patient"]["phone"] == "+971501234567"

    patient = detail["patient"]
    assert patient["name"] == "Sara Test"
    for number in (patient["national_id"], patient["insurance_number"]):
        assert "•" in number and sum(char.isdigit() for char in number) == 4
    assert patient["insurance"]["en"] == "Demo Care Insurance"
    assert [item["booking_reference"] for item in detail["appointments"]] == [reference]
    assert (await sara.chats())["open"][0]["patient_name"] == "Sara Test"


async def test_a_full_number_in_the_database_is_still_masked(chat, sara, session):
    await chat.say("I want to talk to a person")
    await session.execute(
        update(ChatSession)
        .where(ChatSession.id == uuid.UUID(chat.session_id))
        .values(context={"national_id": "784199012345671", "insurance_number": "DEMO-12345678"})
    )

    response = await sara.http.get(f"/chats/{chat.session_id}")

    assert "1990" not in response.text and "1234" not in response.text


async def test_staff_only_see_chats_that_were_handed_over(chat, sara):
    await chat.press("action:book")

    for session_id in (chat.session_id, uuid.uuid4()):
        response = await sara.http.get(f"/chats/{session_id}")
        assert response.status_code == 404 and error_code(response) == "CHAT_NOT_FOUND"


# Taking a chat


async def test_only_one_staff_member_has_a_chat(chat, sara, omar):
    await chat.say("I want to talk to a person")

    assert (await sara.take(chat)).status_code == 204
    assert (await sara.take(chat)).status_code == 204  # a double click
    refused = await omar.take(chat)

    assert refused.status_code == 409 and error_code(refused) == "TAKEN"
    assert refused.json()["error"]["taken_by"] == "Sara"
    assert error_code(await omar.reply(chat, "hello")) == "TAKEN"
    assert error_code(await omar.finish(chat, "closed")) == "TAKEN"
    assert (await saved_chat(chat))["state"] == "HUMAN_HANDOFF"


async def test_take_over_only_from_the_person_on_the_screen(chat, sara, omar):
    await chat.say("I want to talk to a person")
    await sara.take(chat)

    assert (await omar.take(chat, taken_from="Sara")).status_code == 204
    assert error_code(await sara.reply(chat, "hello")) == "TAKEN"
    # Sara's screen still says that she has it, so her old view cannot win it back.
    assert error_code(await sara.take(chat)) == "TAKEN"


async def test_logout_gives_the_chats_free(chat, sara, omar):
    await chat.say("I want to talk to a person")
    await sara.take(chat)

    await sara.http.post("/logout")

    assert (await omar.take(chat)).status_code == 204


async def test_a_chat_must_be_taken_before_a_reply(chat, sara):
    await chat.say("I want to talk to a person")

    assert error_code(await sara.reply(chat, "hello")) == "NOT_TAKEN"
    assert error_code(await sara.finish(chat, "closed")) == "NOT_TAKEN"


async def test_a_chat_that_the_ai_has_cannot_be_taken(chat, sara):
    await chat.press("action:book")
    assert error_code(await sara.take(chat)) == "CHAT_ENDED"


# Talking


async def test_staff_reply_reaches_the_patient_and_the_ai_stays_silent(chat, sara, llm):
    await chat.say("I want to talk to a person")
    assert chat.last["staff_joined"] is False
    await sara.take(chat)
    await sara.reply(chat, "Hello, this is the front desk.")

    answer = await chat.say("what are your opening hours?")

    assert answer["reply"] is None and answer["staff_joined"] is True
    assert llm.received == []
    history = await saved_chat(chat)
    assert history["staff_joined"] is True
    assert [m["sender"] for m in history["messages"]] == ["patient", "ai", "staff", "patient"]
    assert history["messages"][2]["text"] == "Hello, this is the front desk."
    assert "Sara" not in str(history)  # the patient does not see which staff member it is
    assert (await sara.detail(chat))["messages"][2]["staff_name"] == "Sara"


async def test_an_id_typed_by_staff_is_masked(chat, sara):
    await chat.say("I want to talk to a person")
    await sara.take(chat)
    await sara.reply(chat, "Is 784199012345671 your ID?")

    assert "7841990" not in str(await saved_chat(chat))


async def test_emergency_words_still_get_the_ambulance_numbers(chat, sara):
    await chat.say("I want to talk to a person")
    await sara.take(chat)

    answer = await chat.say("I have chest pain")

    assert "998" in answer["reply"] and answer["staff_joined"] is True


# Finishing


async def test_back_to_the_ai_repeats_the_open_question(chat, sara):
    await talk_to_staff_while_giving_details(chat)
    await sara.take(chat)

    assert (await sara.finish(chat, "returned_to_ai")).status_code == 204

    history = await saved_chat(chat)
    assert (history["state"], history["step"]) == ("AI_ACTIVE", "national_id")
    assert "is back" in history["messages"][-1]["text"]
    assert history["messages"][-1]["options"][0]["value"] == "national_id:demo"
    assert (await chat.press("national_id:demo"))["step"] == "insurance"
    lists = await sara.chats()
    assert lists["open"] == []
    [ended] = lists["ended"]
    assert (ended["outcome"], ended["closed_by"]) == ("returned_to_ai", "Sara")


async def test_a_closed_chat_starts_fresh_when_the_patient_writes_again(chat, sara, redis):
    await talk_to_staff_while_giving_details(chat)
    assert await redis.keys("slot_lock:*")
    await sara.take(chat)

    await sara.finish(chat, "closed")

    assert await redis.keys("slot_lock:*") == []  # the held time is free for others
    history = await saved_chat(chat)
    assert (history["state"], history["step"]) == ("CLOSED", None)
    assert "closed this chat" in history["messages"][-1]["text"]
    assert error_code(await sara.reply(chat, "one more thing")) == "CHAT_ENDED"
    # Staff can still read who it was.
    assert (await sara.chats())["ended"][0]["patient_name"] == "Sara Test"
    assert (await sara.detail(chat))["patient"]["phone"] == "+971501234567"
    answer = await chat.press("action:book")
    assert (answer["state"], answer["step"]) == ("AI_ACTIVE", "specialty")
    for kind in ("specialty", "branch", "day", "slot"):
        await chat.press(chat.first(kind))
    assert chat.last["step"] == "name"  # nothing of the closed chat is used again


async def test_an_emergency_in_a_closed_chat_alerts_staff_again(chat, sara):
    await chat.say("I want to talk to a person")
    await sara.take(chat)
    await sara.finish(chat, "closed")

    assert (await chat.say("I have chest pain"))["state"] == "HUMAN_HANDOFF"

    [row] = (await sara.chats())["open"]
    assert row["emergency"] and row["taken_by"] is None


@pytest.mark.parametrize("outcome", ["returned_to_ai", "closed"])
async def test_staff_can_end_an_emergency(chat, sara, session, outcome):
    await chat.say("I have chest pain")
    await sara.take(chat)

    assert (await sara.finish(chat, outcome)).status_code == 204

    [alert] = await session.scalars(select(StaffAlert).execution_options(populate_existing=True))
    assert alert.closed_by == "Sara" and alert.closed_at


async def test_a_new_emergency_stops_the_close(chat, sara):
    await chat.say("I want to talk to a person")
    await sara.take(chat)
    on_screen = (await sara.detail(chat))["last_alert_id"]
    await chat.say("I have chest pain")

    refused = await sara.finish(chat, "closed", on_screen)

    assert error_code(refused) == "NEW_EMERGENCY"
    assert (await sara.chats())["open"][0]["emergency"]
    assert (await sara.finish(chat, "closed")).status_code == 204  # after she has seen it


async def test_timeout_is_not_an_outcome_that_staff_can_send(chat, sara):
    await chat.say("I have chest pain")
    await sara.take(chat)
    assert (await sara.finish(chat, "timeout")).status_code == 422


# Timeout

QUIET = settings.handoff_timeout_minutes + 1


async def test_a_quiet_handoff_returns_to_the_ai_by_itself(chat, sara, session, redis):
    await chat.say("I want to talk to a person")
    await set_times(session, chat, silent=QUIET - 2)
    await return_quiet_chats(session, redis)
    assert (await saved_chat(chat))["state"] == "HUMAN_HANDOFF"

    await set_times(session, chat, silent=QUIET)
    await return_quiet_chats(session, redis)

    history = await saved_chat(chat)
    assert history["state"] == "AI_ACTIVE"
    assert "is back" in history["messages"][-1]["text"]
    [ended] = (await sara.chats())["ended"]
    assert ended["outcome"] == "timeout" and ended["answered"] is False
    assert await redis.keys("chat_lock:*") == []


async def test_a_staff_reply_starts_the_timeout_again(chat, sara, session, redis):
    await chat.say("I want to talk to a person")
    await sara.take(chat)
    await set_times(session, chat, silent=QUIET)
    await sara.reply(chat, "Still here")

    await return_quiet_chats(session, redis)

    assert (await saved_chat(chat))["state"] == "HUMAN_HANDOFF"


async def test_an_emergency_never_times_out(chat, sara, session, redis):
    await chat.say("I want to talk to a person")
    await chat.say("I have chest pain")
    await sara.take(chat)
    await set_times(session, chat, silent=60 * 24 * 7)

    await return_quiet_chats(session, redis)

    assert (await saved_chat(chat))["state"] == "HUMAN_HANDOFF"
    assert (await sara.chats())["open"][0]["emergency"]


async def test_timeout_waits_while_the_patient_is_writing(chat, session, redis):
    await chat.say("I want to talk to a person")
    await set_times(session, chat, silent=QUIET)
    await redis.set(f"chat_lock:{chat.session_id}", "someone", ex=30)

    await return_quiet_chats(session, redis)

    assert (await saved_chat(chat))["state"] == "HUMAN_HANDOFF"


# Appointments


async def test_appointments_from_today_on_in_clinic_time(chat, sara, session):
    # In the clinic's own time: yesterday's last half hour, and the first one of today.
    zone = ZoneInfo("Asia/Dubai")
    midnight = datetime.now(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    doctor = make_doctor()
    now = datetime.now(UTC)
    for reference, start in [
        ("LATER", now + timedelta(days=3)),
        ("TODAY", midnight.astimezone(UTC)),
        ("YESTERDAY", midnight.astimezone(UTC) - timedelta(minutes=30)),
    ]:
        slot = make_slot(doctor, starts_in=start - now)
        session.add(make_appointment(slot, booking_reference=reference))
    cancelled = make_slot(doctor, starts_in=timedelta(days=2))
    session.add(make_appointment(cancelled, booking_reference="GONE", status="cancelled"))
    await session.flush()

    rows = (await sara.http.get("/appointments")).json()

    assert [row["booking_reference"] for row in rows] == ["TODAY", "LATER"]
    assert rows[0]["patient_name"] == "Fake Patient"
    assert "T00:00:00" in rows[0]["slot"]["start_local"]


async def test_detail_ignores_unknown_labels(session, redis, chat):
    """A chat from another channel, with free text in every field, must still open."""
    session_id = uuid.uuid4()
    context = {"duration": "since Eid", "age": "adult", "insurance": "none"}
    session.add(ChatSession(id=session_id, channel=Channel.VOICE, language="en", context=context))
    await session.flush()
    session.add(StaffAlert(session_id=session_id, reason="low_confidence"))
    session.add(Message(session_id=session_id, sender=Sender.PATIENT, text="hi"))
    await session.flush()

    booking = BookingService(MockPMS(session), SlotLock(redis))
    detail = await StaffChats(ChatStore(session), booking).detail(session_id)

    assert detail.patient.duration.ar == "since Eid"
    assert detail.patient.insurance.en == "Self-pay"
    assert "دفع ذاتي" in detail.patient.insurance.ar

"""Calls with a fake Vapi: the public path, turns that are sent twice, booking and handoff."""

import asyncio
import json
import uuid
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from app.api import vapi
from app.api.vapi import PATH
from app.config import settings
from app.models import Appointment, Channel, Patient, SessionState, StaffAlert
from app.services.llm import LLMUnavailable
from app.voice.speech import GOODBYE
from tests.chat_helpers import Chat
from tests.vapi_helpers import GREETING, HEADERS, Caller, request_of, words_of

BYE_EN, BYE_AR = GOODBYE.values()
TO_THE_TIME = ("I'd like to book a dentist appointment", "Dubai", "the first one")
TO_THE_END = (*TO_THE_TIME, "half past ten", "Sara Test", "0501234567")


async def count(session, model) -> int:
    return await session.scalar(select(func.count()).select_from(model))


# The door


@pytest.mark.parametrize("header", [None, "", "Bearer", "Bearer ", "Bearer wrong", "Basic x"])
async def test_without_the_secret_nobody_gets_in(caller, header):
    headers = {"Authorization": header} if header is not None else {}
    body = request_of(caller.call_id, [GREETING, {"role": "user", "content": "chest pain"}])
    assert (await caller.client.post(PATH, json=body, headers=headers)).status_code == 403


async def test_an_empty_secret_in_env_opens_nothing(caller, monkeypatch):
    monkeypatch.setattr(settings, "vapi_webhook_secret", SecretStr(""))
    for header in ("Bearer ", "Bearer", HEADERS["Authorization"]):
        answer = await caller.client.post(PATH, content=b"{}", headers={"Authorization": header})
        assert answer.status_code == 403


async def test_only_post_and_a_sensible_body(caller, monkeypatch, caplog):
    assert (await caller.client.get(PATH, headers=HEADERS)).status_code == 405
    no_call = json.dumps({"messages": [{"role": "user", "content": "my secret"}]}).encode()
    for body in (b"", b"[]", b"no json", b'{"messages": 5}', no_call):
        answer = await caller.client.post(PATH, content=body, headers=HEADERS)
        assert answer.status_code == 400, body
    assert "my secret" not in caplog.text
    monkeypatch.setattr(vapi, "MAX_BODY", 10)
    answer = await caller.client.post(PATH, content=b"x" * 11, headers=HEADERS)
    assert answer.status_code == 413


async def test_an_answer_without_streaming(caller):
    messages = [GREETING, {"role": "user", "content": [{"type": "text", "text": "Hello"}]}]
    body = request_of(caller.call_id, messages, stream=False)
    answer = (await caller.client.post(PATH, json=body, headers=HEADERS)).json()
    assert "virtual receptionist" in answer["choices"][0]["message"]["content"]


async def test_a_slow_answer_starts_with_one_moment(caller, monkeypatch):
    async def slow(heard):
        await asyncio.sleep(0.05)
        return "Here it is."

    monkeypatch.setattr(vapi, "FILLER_AFTER_SECONDS", 0.01)
    monkeypatch.setattr(vapi, "get_turns", lambda: AsyncMock(answer=slow))
    assert await caller.say("Hello") == "One moment, please. Here it is."


# Booking


async def test_a_whole_booking_in_english(caller, session):
    assert "Which branch" in await caller.say("I'd like to book a dentist appointment")
    assert "Which day" in await caller.say("Dubai")
    assert "10:00 AM, 10:30 AM, or 11:00 AM" in await caller.say("the first one")
    assert "first and last name" in await caller.say("half past ten")
    assert "mobile number" in await caller.say("My name is Sara Test")
    assert "I have 0 5 0, 1 2 3" in await caller.say("oh five oh, one two three")
    read_back = await caller.say("four five six seven")
    for detail in ("Sara Test", "9 7 1, 5 0 1, 2 3 4, 5 6 7", "Doctor Fake 1", "10:30 AM"):
        assert detail in read_back
    assert await count(session, Appointment) == 0  # nothing before the yes

    assert "is booked" in await caller.say("yes please")
    booked = await session.scalar(select(Appointment))
    assert str(booked.session_id) == caller.call_id
    patient = await session.scalar(select(Patient))
    assert (patient.full_name, patient.national_id) == ("Sara Test", None)
    assert (await caller.chat()).channel == Channel.VOICE
    assert (await caller.say("no thanks, that's all")).endswith(BYE_EN)


async def test_a_whole_booking_in_arabic(caller, session):
    caller.language = "ar"
    read_back = await caller.say_all(
        *("أبغى أحجز موعد أسنان", "دبي", "الأول", "عشر ونص", "اسمي سارة تجربة"),
        "صفر خمسة صفر واحد اثنين ثلاثة أربعة خمسة ستة سبعة",
    )
    assert "سارة تجربة" in read_back and "هل أؤكد الحجز" in read_back
    assert await count(session, Appointment) == 0
    assert "تم حجز موعدك" in await caller.say("نعم")
    assert await count(session, Appointment) == 1


async def test_the_id_and_insurance_are_never_asked(caller):
    await caller.say_all(*TO_THE_END, "yes")
    said = " ".join(m["content"] for m in caller.messages if m["role"] == "assistant").lower()
    assert "national id" not in said and "emirates id" not in said
    assert "insurance card to the reception" in said


async def test_an_id_that_is_said_anyway_is_masked(caller, llm):
    llm.will_say("other")
    await caller.say(
        "my ID is seven eight four one nine nine zero one two three four five six seven one"
    )
    saved = " ".join(m.text for m in await caller.transcript())
    assert "784199012345671" not in saved + " ".join(llm.received)


@pytest.mark.parametrize("answer", ["no", "I'm not sure", "yes, but the name is wrong", "hmm"])
async def test_nothing_is_booked_without_a_clear_yes(caller, session, llm, answer):
    llm.will_say("other", confidence=0.2)
    await caller.say_all(*TO_THE_END)
    await caller.say(answer)
    assert await count(session, Appointment) == 0


async def test_a_time_that_is_not_free(caller):
    await caller.say_all(*TO_THE_TIME)
    assert "That time is not free." in await caller.say("ten fifteen")
    assert "12:00 PM, 12:30 PM, or 1:00 PM" in await caller.say("in the afternoon")


async def test_a_wrong_phone_number_starts_again(caller):
    await caller.say_all(*TO_THE_END[:-1])
    assert "Let us start again" in await caller.say("0101234567")
    assert "Shall I book it" in await caller.say("0501234567")


# Turns


async def test_the_same_request_again_changes_nothing(caller, session):
    await caller.say_all(*TO_THE_END)
    caller.messages.append({"role": "user", "content": "yes"})
    first = await caller.ask()
    before = len(await caller.transcript())
    assert [await caller.ask() for _ in range(4)] == [first] * 4
    assert await count(session, Appointment) == 1
    assert len(await caller.transcript()) == before


async def test_a_sentence_that_grows_replaces_the_turn(caller):
    await caller.say_all(*TO_THE_TIME)
    before = len(await caller.transcript())
    caller.messages.append({"role": "user", "content": "ten"})
    assert "first and last name" in await caller.ask()
    held = (await caller.chat()).context["slot_id"]
    caller.messages[-1] = {"role": "user", "content": "ten thirty"}
    assert "first and last name" in await caller.ask()
    chat = await caller.chat()
    assert chat.context["slot_id"] not in (None, held)
    texts = [m.text for m in (await caller.transcript())[before:]]
    assert len(texts) == 2 and texts[0] == "ten thirty"


async def test_words_after_an_answer_that_was_cut_off_belong_together(caller):
    caller.messages.append({"role": "user", "content": "I need a dentist"})
    await caller.ask()
    caller.messages.append({"role": "user", "content": "in Dubai"})
    assert "Which day" in await caller.ask()


async def test_a_booking_is_never_taken_back(caller, session):
    await caller.say_all(*TO_THE_END)
    caller.messages.append({"role": "user", "content": "yes"})
    booked = await caller.ask()
    caller.messages[-1] = {"role": "user", "content": "yes no wait"}
    assert await caller.ask() == booked
    assert await count(session, Appointment) == 1


# Emergency


@pytest.mark.parametrize(
    ("language", "said", "number", "bye"),
    [
        ("en", "I have chest pain", "9 9 8", BYE_EN),
        ("ar", "عندي ألم في الصدر", "9 9 8", BYE_AR),
        ("en", "عندي ألم في الصدر", "9 9 8", BYE_AR),  # the other language of the call
    ],
)
async def test_an_emergency_says_the_numbers_and_ends(caller, session, language, said, number, bye):
    caller.language = language
    answer = await caller.say(said)  # the fake LLM would fail if it were asked
    assert answer.count(number) == 2
    assert answer.endswith(bye) and answer.count(bye) == 1
    chat = await caller.chat()
    assert chat.state == SessionState.HUMAN_HANDOFF
    assert await count(session, StaffAlert) == 1
    assert await caller.say("hello?") == answer
    assert await count(session, StaffAlert) == 1


async def test_an_emergency_in_the_middle_of_a_booking(caller, session):
    await caller.say_all(*TO_THE_END)
    answer = await caller.say("yes, but he cannot breathe")
    assert "9 9 8" in answer and "9 9 7" not in answer  # the branch is known
    assert await count(session, Appointment) == 0


async def test_an_emergency_is_answered_even_when_everything_is_broken(caller, monkeypatch):
    def broken():
        raise ConnectionError

    monkeypatch.setattr(vapi.get_turns(), "sessions", broken)
    answer = await caller.say("I have chest pain")
    assert "9 9 8" in answer and answer.endswith(BYE_EN)
    assert "alerted" not in answer
    assert "went wrong" in await Caller(caller.client, None).say("Hello")


async def test_an_emergency_after_the_handoff(caller, session):
    assert "9 9 8" not in await caller.say("I want to talk to a person")
    assert "9 9 8" in await caller.say("I have chest pain")


# Handoff


async def test_talk_to_a_person_goes_on_in_the_chat(caller, client, session):
    answer = await caller.say_all("Hello", "I want to talk to a person")
    assert "continue in the chat" in answer and answer.endswith(BYE_EN)
    assert (await caller.chat()).state == SessionState.HUMAN_HANDOFF
    page = (await client.get(f"/api/v1/chat/sessions/{caller.call_id}")).json()
    assert "Hello" in [m["text"] for m in page["messages"]]
    chat = Chat(client, caller.call_id)
    await chat.say("I am here now")
    assert (await caller.chat()).channel == Channel.VOICE  # the label stays
    assert (await caller.transcript())[-1].text == "I am here now"


async def test_an_unclear_sentence_is_asked_once_more(caller, llm):
    llm.will_say("other", confidence=0.3)
    llm.will_say("other", confidence=0.3)
    assert "say it again" in await caller.say("blue the of something")
    assert (await caller.chat()).state == SessionState.AI_ACTIVE
    assert "continue in the chat" in await caller.say("blue the of something else")
    assert (await caller.chat()).state == SessionState.HUMAN_HANDOFF


async def test_gemini_is_down(caller, llm):
    llm.answers.append(LLMUnavailable())
    answer = await caller.say("blue the of something")
    assert "talk to a person" in answer and "type" not in answer.lower()


async def test_nobody_else_can_read_an_unknown_call(client):
    assert (await client.get(f"/api/v1/chat/sessions/{uuid.uuid4()}")).status_code == 404


def test_the_stream_reader_of_the_tests_sees_a_wrong_form():
    with pytest.raises(AssertionError):
        words_of("data: {}\n\n")

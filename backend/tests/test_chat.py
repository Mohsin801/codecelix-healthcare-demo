"""Emergency, language, FAQ, handoff and LLM rules of the chat endpoint."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.agents import nodes
from app.api.chat import ChatRequest, send_message
from app.config import settings
from app.models import (
    AlertOutcome,
    AlertReason,
    ChatSession,
    Message,
    Sender,
    SessionState,
    StaffAlert,
)
from app.services.booking import BookingService
from app.services.chat_lock import ChatLock
from app.services.chat_store import ChatStore
from app.services.live import Live
from app.services.llm import LLMUnavailable
from app.services.pms import MockPMS
from app.services.slot_lock import SlotLock
from tests.chat_helpers import URL, Chat, make_clinic


@pytest.fixture
async def chat(client, llm, session):
    session.add_all(make_clinic())
    await session.flush()
    return Chat(client)


async def alerts(session, chat):
    rows = await session.execute(
        select(StaffAlert.reason, StaffAlert.detail, StaffAlert.closed_at)
        .where(StaffAlert.session_id == uuid.UUID(chat.session_id))
        .order_by(StaffAlert.id)
    )
    return rows.all()


async def silent_for(session, chat, minutes):
    await session.execute(
        update(ChatSession)
        .where(ChatSession.id == uuid.UUID(chat.session_id))
        .values(last_activity_at=datetime.now(UTC) - timedelta(minutes=minutes))
    )


# Emergency


@pytest.mark.parametrize(
    ("text", "language", "words"),
    [
        ("I have chest pain", "en", "call an ambulance now"),
        ("أشعر بألم في الصدر", "ar", "اتصل بالإسعاف الآن"),
        ("صدري يعورني", "ar", "اتصل بالإسعاف الآن"),
        ("sadri y3awrni", "ar", "اتصل بالإسعاف الآن"),
    ],
)
async def test_emergency_words_alert_staff_without_the_llm(
    chat, llm, session, text, language, words
):
    answer = await chat.say(text)

    assert words in answer["reply"]
    assert all(number in answer["reply"] for number in ("998", "997", "999"))
    assert answer["language"] == language
    assert answer["state"] == "HUMAN_HANDOFF"
    assert llm.received == []
    [(reason, detail, closed_at)] = await alerts(session, chat)
    assert (reason, detail, closed_at) == (AlertReason.EMERGENCY, "chest_pain", None)


@pytest.mark.parametrize("confidence", [0.99, 0.10, None])
async def test_llm_can_also_find_an_emergency(chat, llm, session, confidence):
    llm.will_say("emergency", confidence)

    answer = await chat.say("my father went grey and cold and his lips are blue")

    assert "call an ambulance now" in answer["reply"]
    assert "998" in answer["reply"] and "997" in answer["reply"] and "999" in answer["reply"]
    assert answer["state"] == "HUMAN_HANDOFF"
    [(reason, detail, _)] = await alerts(session, chat)
    assert (reason, detail) == (AlertReason.EMERGENCY, "found_by_llm")
    assert len(llm.received) == 1


async def test_only_the_local_number_is_shown_when_the_country_is_known(chat):
    await chat.say("book")
    await chat.press("specialty:general")
    await chat.press("branch:riyadh")

    answer = await chat.say("I can't breathe")

    assert "997" in answer["reply"]
    assert "998" not in answer["reply"] and "999" not in answer["reply"]


async def test_emergency_is_found_during_a_handoff(chat, session):
    await chat.say("I want to talk to a person")

    answer = await chat.say("ما أقدر أتنفس")

    assert "اتصل بالإسعاف الآن" in answer["reply"]
    assert [row.reason for row in await alerts(session, chat)] == ["patient_request", "emergency"]


async def test_emergency_reply_works_when_the_database_is_down(chat, monkeypatch):
    async def fail(*args):
        raise ConnectionError("database is down")

    monkeypatch.setattr(ChatStore, "open", fail)

    answer = await chat.say("صدري يعورني")

    assert "998" in answer["reply"]
    assert "أبلغت" not in answer["reply"]  # it must not claim that staff were alerted


async def test_self_harm_gets_a_caring_message(chat):
    assert "not alone" in (await chat.say("I want to kill myself"))["reply"]


async def test_emergency_handoff_never_times_out(chat, llm, session):
    await chat.say("I have chest pain")
    await silent_for(session, chat, minutes=60 * 24 * 7)

    answer = await chat.say("hello")

    assert answer["reply"] is None
    assert answer["state"] == "HUMAN_HANDOFF"
    assert llm.received == []


async def test_emergency_after_a_normal_handoff_never_times_out(chat, session):
    await chat.say("I want to talk to a person")
    await chat.say("I have chest pain")
    await silent_for(session, chat, minutes=60 * 24)

    assert (await chat.say("hello"))["reply"] is None


async def test_staff_can_close_an_emergency(chat, session):
    await chat.say("I have chest pain")

    await ChatStore(session).close_handoff(
        uuid.UUID(chat.session_id), AlertOutcome.RETURNED_TO_AI, "Sara"
    )

    assert (await chat.say("hello"))["state"] == "AI_ACTIVE"
    [alert] = await alerts(session, chat)
    assert alert.closed_at is not None


# Handoff


@pytest.mark.parametrize(
    "text",
    [
        "I want to talk to a person",
        "speak to receptionist please",
        "Can I talk to a real person?",
        "receptionist",
        "أريد التحدث مع موظف",
        "أبي أكلم أحد",
        "حولني على الاستقبال",
        "هل يمكنني التحدث مع موظف؟",
    ],
)
async def test_asking_for_a_person_hands_off_without_the_llm(chat, llm, session, text):
    answer = await chat.say(text)

    assert answer["state"] == "HUMAN_HANDOFF"
    assert answer["reply"]
    assert [row.reason for row in await alerts(session, chat)] == [AlertReason.PATIENT_REQUEST]
    assert llm.received == []


@pytest.mark.parametrize(("confidence", "handed_off"), [(0.69, True), (0.70, False)])
async def test_low_confidence_hands_off(chat, llm, session, confidence, handed_off):
    llm.will_say("symptoms", confidence, specialty="general")

    answer = await chat.say("it is kind of weird lately")

    assert (answer["state"] == "HUMAN_HANDOFF") == handed_off
    reasons = [row.reason for row in await alerts(session, chat)]
    assert reasons == ([AlertReason.LOW_CONFIDENCE] if handed_off else [])


async def test_ai_is_silent_during_a_handoff_and_staff_see_everything(chat, llm, session):
    await chat.say("I want to talk to a person")

    answer = await chat.say("what are your opening hours?")

    assert answer["reply"] is None and answer["options"] == []
    assert llm.received == []
    rows = await session.execute(select(Message.sender, Message.text).order_by(Message.id))
    transcript = rows.all()
    assert [row.sender for row in transcript] == [Sender.PATIENT, Sender.AI, Sender.PATIENT]
    assert transcript[2].text == "what are your opening hours?"


async def test_ai_returns_after_a_quiet_normal_handoff(chat, session):
    await chat.say("I want to talk to a person")
    await silent_for(session, chat, settings.handoff_timeout_minutes - 1)
    assert (await chat.say("hello"))["reply"] is None

    await silent_for(session, chat, settings.handoff_timeout_minutes + 1)
    answer = await chat.say("hello")

    assert answer["state"] == "AI_ACTIVE" and answer["reply"]
    [alert] = await alerts(session, chat)
    assert alert.closed_at is not None


async def test_a_booking_reference_goes_to_staff(chat, llm, session):
    assert (await chat.say("CC-7K4M9XQ2"))["state"] == "HUMAN_HANDOFF"

    [alert] = await alerts(session, chat)
    assert alert.reason == AlertReason.CHANGE_BOOKING
    assert llm.received == []


# FAQ and LLM


async def test_known_faq_needs_no_llm(chat, llm, faqs):
    hours = next(faq for faq in faqs if faq.id == "opening-hours")

    assert (await chat.say("What are your opening hours?"))["reply"] == hours.answer_en
    assert (await chat.say("متى تفتحون؟"))["reply"] == hours.answer_ar
    assert llm.received == []


async def test_faq_chosen_by_the_llm_is_cached(chat, client, llm, faqs):
    hours = next(faq for faq in faqs if faq.id == "opening-hours")
    question = "is the clinic working at noon on Tuesday"
    # The fake embedder finds random candidates, so offer the right one through a dead search.
    chat_two = Chat(client)
    search = nodes.FaqSearch.search
    nodes.FaqSearch.search = lambda self, text: _no_matches()
    try:
        llm.will_say("faq", faq_id="opening-hours")
        assert (await chat.say(question))["reply"] == hours.answer_en
    finally:
        nodes.FaqSearch.search = search

    assert (await chat_two.say(question.upper()))["reply"] == hours.answer_en
    assert len(llm.received) == 1


async def _no_matches():
    return []


async def test_chat_still_works_when_faq_search_fails(chat, llm, faqs, monkeypatch):
    async def fail(self, text):
        raise ConnectionError("Qdrant is down")

    monkeypatch.setattr(nodes.FaqSearch, "search", fail)
    llm.will_say("faq", faq_id="payment-methods")

    payment = next(faq for faq in faqs if faq.id == "payment-methods")
    assert (await chat.say("How can I pay?"))["reply"] == payment.answer_en


async def test_locations_answer_has_map_links(chat):
    assert "https://maps.example/dubai" in (await chat.say("Where are your clinics?"))["reply"]


@pytest.mark.parametrize("text", ["what tablet will fix my headache", "أي مرض عندي برأيك"])
async def test_medical_advice_is_refused(chat, llm, faqs, text):
    advice = next(faq for faq in faqs if faq.id == "medical-advice")
    llm.will_say("medical_advice")

    answer = await chat.say(text)

    assert answer["reply"] == advice.answer(answer["language"])
    assert "action:book" in chat.values


async def test_unknown_question_offers_staff(chat, llm):
    llm.will_say("faq")

    await chat.say("do you validate parking tickets")

    assert chat.values[0] == "action:staff"
    assert chat.last["state"] == "AI_ACTIVE"


@pytest.mark.parametrize("text", ["blah blah something", "كلام غير مفهوم أبداً"])
async def test_llm_failure_offers_staff_in_the_same_language(chat, llm, session, text):
    llm.answers.append(LLMUnavailable("status 429"))

    answer = await chat.say(text)

    assert chat.values == ["action:staff", "action:book"]
    assert "998" in answer["reply"]
    assert answer["state"] == "AI_ACTIVE"
    assert await alerts(session, chat) == []

    assert (await chat.press("action:staff"))["state"] == "HUMAN_HANDOFF"


@pytest.mark.parametrize("text", ["hello", "السلام عليكم", "thank you", "شكراً", "👍", "5"])
async def test_small_talk_needs_no_llm(chat, llm, text):
    answer = await chat.say(text)

    assert answer["reply"] and "action:book" in chat.values
    assert llm.received == []


async def test_menu_answers_can_be_typed(chat, llm):
    await chat.say("hello")
    await chat.say("1")

    assert chat.first("specialty")
    assert llm.received == []


async def test_llm_never_sees_phone_or_id(chat, llm, session):
    llm.will_say("symptoms", specialty="dental")

    await chat.say("my tooth hurts, call me on 050 123 4567, ID 784-1990-1234567-1")

    [received] = llm.received
    assert "my tooth hurts" in received
    assert not any(char.isdigit() for char in received)


async def test_reply_follows_the_language_of_each_message(chat):
    assert (await chat.say("hello"))["language"] == "en"
    assert (await chat.say("مرحبا"))["language"] == "ar"
    assert (await chat.press("action:book"))["language"] == "ar"


# The endpoint


async def test_new_chat_gets_a_session_id(client, chat):
    first = (await client.post(URL, json={"text": "hello"})).json()
    second = (await client.post(URL, json={"text": "hello"})).json()

    assert uuid.UUID(first["session_id"]) != uuid.UUID(second["session_id"])


@pytest.mark.parametrize("body", [{}, {"text": "  "}, {"text": "x" * 1001}])
async def test_bad_message_is_refused(client, chat, body):
    assert (await client.post(URL, json=body)).status_code == 422


async def test_second_message_waits_for_the_first(client, chat, redis):
    await redis.set(f"chat_lock:{chat.session_id}", "another-request")

    response = await client.post(URL, json={"session_id": chat.session_id, "text": "hello"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CHAT_BUSY"

    # An emergency never waits.
    assert (await chat.say("I have chest pain"))["state"] == SessionState.HUMAN_HANDOFF


async def test_lock_is_released_before_the_answer_is_sent(chat, session, redis, faq_search, llm):
    # Called directly, because cleanup in a FastAPI dependency would run after the answer is sent,
    # and a quick next message would then be refused.
    booking = BookingService(MockPMS(session), SlotLock(redis))
    tools = nodes.Tools(ChatStore(session), ChatLock(redis), booking, faq_search, llm)

    await send_message(ChatRequest(text="hello"), tools, Live(redis))
    assert await redis.keys("chat_lock:*") == []

    with pytest.raises(AssertionError):  # the fake LLM has no answer
        await send_message(ChatRequest(text="something unexpected"), tools, Live(redis))
    assert await redis.keys("chat_lock:*") == []

"""What the web widget needs: buttons for the whole flow, personal details, refresh, language."""

import json
import re
import uuid

import pytest
from sqlalchemy import select

from app.agents.replies import TIMEZONES
from app.config import ROOT
from app.models import Message, Patient
from app.services.llm import LLMUnavailable
from app.services.slot_lock import lock_key
from tests.chat_helpers import Chat, make_clinic


@pytest.fixture
async def chat(client, llm, session):
    session.add_all(make_clinic())
    await session.flush()
    return Chat(client)


async def history(chat) -> dict:
    response = await chat.client.get(f"/api/v1/chat/sessions/{chat.session_id}")
    assert response.status_code == 200, response.text
    return response.json()


async def go_to_name(chat) -> int:
    for choice in ("action:book", "specialty:dental", "branch:dubai"):
        await chat.press(choice)
    await chat.press(chat.first("day"))
    slot = chat.first("slot")
    await chat.press(slot)
    return int(slot.split(":")[1])


async def go_to_national_id(chat) -> int:
    slot_id = await go_to_name(chat)
    await chat.say("Sara Test")
    await chat.say("0501234567")
    return slot_id


# Buttons


@pytest.mark.parametrize(
    ("language", "name", "booked"),
    [("en", "Sara Test", "is booked"), ("ar", "سالم التجريبي", "تم حجز موعدك")],
)
async def test_whole_flow_with_buttons(chat, llm, session, language, name, booked):
    await chat._send({"choice": "action:symptoms", "language": language})
    steps = [chat.last["step"]]
    for choice in ("symptom:tooth", "duration:days", "age:adult", "branch:dubai"):
        await chat.press(choice)
        steps.append(chat.last["step"])
    await chat.press(chat.first("day"))
    steps.append(chat.last["step"])
    await chat.press(chat.first("slot"))
    steps.append(chat.last["step"])
    for text in (name, "0501234567"):
        await chat.say(text)
        steps.append(chat.last["step"])
    for choice in ("national_id:demo", "insurance:demo-care", "policy:demo"):
        await chat.press(choice)
        steps.append(chat.last["step"])

    assert steps == [
        *("symptom", "duration", "age", "branch", "day", "time", "name", "phone"),
        *("national_id", "insurance", "insurance_number", "confirm"),
    ]
    assert chat.last["notice"] == "insurance_active"
    summary = chat.last["card"]
    assert summary["kind"] == "summary" and summary["name"] == name
    assert summary["replaces"] in chat.last["reply"]

    answer = await chat.press("confirm:yes")
    card = answer["card"]
    assert booked in answer["reply"] and answer["language"] == language
    assert card["kind"] == "booking" and card["reference"] in answer["reply"]
    assert answer["step"] is None and answer["hold_seconds"] is None
    assert llm.received == []  # the whole flow costs no Gemini request
    patient = (await session.execute(select(Patient))).scalar_one()
    assert patient.national_id == "•••-••••-••••567-1"
    assert patient.insurance_provider == "Demo Care Insurance"
    assert patient.insurance_number == "DEMO-••••5678"


@pytest.mark.parametrize("insurance", ["insurance:none", "insurance:demo-care"])
async def test_cards_have_every_word_in_both_languages(chat, insurance):
    await go_to_national_id(chat)
    await chat.press("national_id:demo")
    await chat.press(insurance)
    if insurance != "insurance:none":
        await chat.press("policy:demo")
    summary = chat.last["card"]
    booking = (await chat.press("confirm:yes"))["card"]

    for card in (summary, booking):
        for value in card["en"].values():
            assert not re.search(r"[\u0600-\u06ff]", value)
        for value in card["ar"].values():
            assert not re.search(r"[A-Za-z]", value.replace("DEMO", ""))
        assert "(Dubai time)" in card["en"]["time"] and "(بتوقيت دبي)" in card["ar"]["time"]
    self_pay = booking["en"]["insurance"] == "Self-pay"
    assert self_pay == (insurance == "insurance:none")


def test_every_demo_branch_has_a_timezone_name():
    clinic = json.loads((ROOT / "data" / "clinic.json").read_text(encoding="utf-8"))
    assert {branch["timezone"] for branch in clinic["branches"]} <= set(TIMEZONES)


async def test_language_switch_is_saved_during_a_handoff(chat):
    await chat.press("action:staff")

    answer = await chat._send({"choice": "action:language", "language": "ar"})

    assert answer["reply"] is None and answer["state"] == "HUMAN_HANDOFF"
    assert (await history(chat))["language"] == "ar"


async def test_symptoms_can_be_typed_after_the_button(chat, llm):
    await chat.press("action:symptoms")
    assert (await chat.press("symptom:other"))["options"] == []
    llm.will_say("symptoms", specialty="dental")

    assert (await chat.say("my gum is swollen since the wedding"))["step"] == "duration"


async def test_emergency_words_work_at_every_question(chat):
    await go_to_national_id(chat)

    answer = await chat.say("I have chest pain")

    assert answer["notice"] == "emergency" and answer["country"] == "AE"
    assert answer["state"] == "HUMAN_HANDOFF"


async def test_booking_after_the_symptom_question(chat):
    await chat.press("action:symptoms")

    assert (await chat.press("action:book"))["step"] == "specialty"


async def test_faq_buttons_need_no_llm(chat, llm, faqs):
    await chat.press("action:faq")
    assert chat.values[-1] == "action:back" and len(chat.values) == 9

    fee = next(faq for faq in faqs if faq.id == "consultation-fee")
    assert (await chat.press("faq:consultation-fee"))["reply"] == fee.answer_en
    assert llm.received == []


async def test_faq_buttons_return_to_the_open_question(chat):
    await go_to_name(chat)
    await chat.press("action:faq")

    answer = await chat.press("faq:payment-methods")
    assert "cash or card" in answer["reply"] and answer["step"] == "name"
    await chat.press("action:faq")
    assert "full name" in (await chat.press("action:back"))["reply"]


# National ID and insurance


async def test_id_and_policy_number_never_reach_the_llm_or_the_database(chat, llm, session):
    await go_to_national_id(chat)

    assert "right format" in (await chat.say("784-1990-9876543-12"))["reply"]
    assert "right format" in (await chat.say("I do not have it with me"))["reply"]
    await chat.say("784-1990-7654321-1")
    assert "choose one" in (await chat.say("my company is the blue one"))["reply"]
    await chat.press("insurance:demo-care")
    assert "demo policy" in (await chat.say("DEMO-87654"))["reply"]
    await chat.say("DEMO-87654321")

    assert chat.last["step"] == "confirm"
    assert llm.received == []
    saved = " ".join((await session.execute(select(Message.text))).scalars())
    for secret in ("7654321", "9876543"):
        assert secret not in saved
    assert "7654321" not in str(await history(chat))


async def test_an_id_typed_at_another_moment_is_hidden_too(chat, llm, session):
    llm.will_say("symptoms", specialty="dental")

    await chat.say("my tooth hurts, ID 784-1990-1234567-1, policy DEMO-12345678")

    assert not any(char.isdigit() for char in llm.received[0])
    saved = " ".join((await session.execute(select(Message.text))).scalars())
    assert "1990" not in saved and "12345678" not in saved


async def test_inactive_insurance_can_be_replaced(chat):
    await go_to_national_id(chat)
    await chat.press("national_id:demo")
    await chat.press("insurance:demo-shield")

    answer = await chat.say("DEMO-12345670")

    assert answer["notice"] == "insurance_inactive" and answer["step"] == "insurance"
    assert (await chat.press("insurance:none"))["step"] == "confirm"


# The 5-minute hold


async def test_hold_time_is_reported(chat):
    await go_to_name(chat)

    assert 290 <= chat.last["hold_seconds"] <= 300
    assert 290 <= (await history(chat))["hold_seconds"] <= 300


async def test_an_ended_hold_can_be_renewed(chat, redis):
    slot_id = await go_to_national_id(chat)
    await redis.delete(lock_key(slot_id))
    assert (await history(chat))["hold_seconds"] == 0

    answer = await chat.press("hold:renew")

    assert answer["hold_seconds"] > 290 and answer["step"] == "national_id"


async def test_an_ended_hold_that_someone_else_took(chat, redis):
    slot_id = await go_to_national_id(chat)
    await redis.set(lock_key(slot_id), str(uuid.uuid4()))

    answer = await chat.press("hold:renew")

    assert answer["notice"] == "slot_taken" and answer["step"] == "time"
    assert answer["hold_seconds"] is None
    # Only a new time is needed. The details typed so far are kept.
    assert (await chat.press(chat.first("slot")))["step"] == "national_id"


async def test_another_time_instead_of_the_ended_hold(chat, redis):
    slot_id = await go_to_name(chat)

    answer = await chat.press("hold:other")

    assert answer["step"] == "time" and f"slot:{slot_id}" in chat.values
    assert not await redis.exists(lock_key(slot_id))


async def test_hold_buttons_do_nothing_without_a_hold(chat):
    assert "no longer active" in (await chat.press("hold:renew"))["reply"]


# Language


async def test_first_button_answers_in_the_language_of_the_widget(chat):
    answer = await chat._send({"choice": "action:book", "language": "ar"})

    assert answer["language"] == "ar" and answer["reply"] == "أي قسم تحتاج؟"


async def test_typed_text_wins_over_the_language_of_the_widget(chat):
    answer = await chat._send({"text": "hello", "language": "ar"})

    assert answer["language"] == "en"


async def test_a_latin_name_or_policy_keeps_an_arabic_chat_arabic(chat):
    await chat._send({"choice": "action:book", "language": "ar"})
    await go_to_name(chat)

    assert (await chat.say("Sara Test"))["language"] == "ar"
    await chat.say("0501234567")
    await chat.press("national_id:demo")
    await chat.press("insurance:demo-care")
    assert (await chat.say("DEMO-12345678"))["language"] == "ar"


async def test_switching_the_language_repeats_the_open_question(chat):
    await chat.press("action:book")

    answer = await chat._send({"choice": "action:language", "language": "ar"})
    assert answer["reply"] == "أي قسم تحتاج؟" and answer["step"] == "specialty"
    messages = (await history(chat))["messages"]
    assert messages[-2]["text"] == "المتابعة بالعربية"

    fresh = Chat(chat.client)
    answer = await fresh._send({"choice": "action:language", "language": "ar"})
    assert answer["reply"] == "كيف أقدر أساعدك؟" and "action:book" in fresh.values


# Page refresh


async def test_history_restores_the_chat(chat):
    await go_to_national_id(chat)
    await chat.press("national_id:demo")
    await chat.press("insurance:none")

    saved = await history(chat)

    last = saved["messages"][-1]
    assert last["sender"] == "ai"
    for field in ("options", "card", "notice"):
        assert last[field] == chat.last[field]
    assert last["text"] == chat.last["reply"]
    assert saved["step"] == "confirm" and saved["language"] == "en"
    assert saved["messages"][0] | {"id": 0} == {
        **{"id": 0, "sender": "patient", "text": "Book an appointment"},
        **{"options": [], "notice": None, "card": None, "country": None},
    }


async def test_history_restores_an_emergency(chat):
    await chat.say("I can't breathe")

    saved = await history(chat)

    assert saved["state"] == "HUMAN_HANDOFF"
    assert saved["messages"][-1]["notice"] == "emergency"
    assert saved["step"] is None and saved["hold_seconds"] is None


async def test_notices_for_handoff_and_llm_failure(chat, llm):
    llm.answers.append(LLMUnavailable("status 503"))
    assert (await chat.say("blah blah something"))["notice"] == "llm_unavailable"
    assert (await chat.press("action:staff"))["notice"] == "handoff"


async def test_unknown_chat_is_404(client, llm):
    response = await client.get(f"/api/v1/chat/sessions/{uuid.uuid4()}")

    assert response.status_code == 404

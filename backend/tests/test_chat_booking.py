"""Symptom intake and booking through the chat."""

import uuid

import pytest
from sqlalchemy import select

from app.models import Appointment, Patient
from app.services.slot_lock import lock_key
from tests.chat_helpers import Chat, make_clinic


@pytest.fixture
async def chat(client, llm, session):
    session.add_all(make_clinic())
    await session.flush()
    return Chat(client)


async def saved_booking(session):
    rows = await session.execute(
        select(Appointment.booking_reference, Appointment.reason, Patient.full_name, Patient.phone)
        .join(Appointment.patient)
        .order_by(Appointment.id)
    )
    return rows.all()


async def go_to_name(chat):
    """Choose a dental slot in Dubai and stop at the name question."""
    await chat.say("book")
    await chat.press("specialty:dental")
    await chat.press("branch:dubai")
    await chat.press(chat.first("day"))
    slot = chat.first("slot")
    await chat.press(slot)
    return int(slot.split(":")[1])


async def test_symptoms_to_booking_in_english(chat, llm, session):
    llm.will_say("symptoms", specialty="dental")

    assert "How long" in (await chat.say("My tooth hurts when I drink cold water"))["reply"]
    await chat.press("duration:days")
    answer = await chat.press("age:adult")
    assert "Dentistry" in answer["reply"] and "not a diagnosis" in answer["reply"]
    assert chat.values == ["branch:dubai"]  # Riyadh has no dentist here
    await chat.press("branch:dubai")
    await chat.press(chat.first("day"))
    assert "10:00 AM" in chat.last["options"][0]["label"]  # 06:00 UTC in Dubai
    await chat.press(chat.first("slot"))
    await chat.say("My name is Sara Test")
    await chat.say("050 123 4567")
    answer = await chat.give_id_without_insurance()
    assert "Sara Test, +971501234567" in answer["reply"]
    answer = await chat.press("confirm:yes")

    [booking] = await saved_booking(session)
    assert booking.booking_reference in answer["reply"]
    assert "https://maps.example/dubai" in answer["reply"]
    assert (booking.full_name, booking.phone) == ("Sara Test", "+971501234567")
    expected = "My tooth hurts when I drink cold water | A few days | Patient: adult"
    assert booking.reason == expected
    assert llm.received == ["My tooth hurts when I drink cold water"]  # one call in the whole chat


async def test_booking_in_arabic_by_typing_only(chat, llm, session):
    llm.will_say("book_appointment", specialty="general", branch="riyadh")

    answer = await chat.say("أبي موعد طب عام في الرياض")
    assert answer["reply"] == "أي يوم يناسبك؟"
    await chat.say("باجر")
    assert "11:30 صباحاً" in [option["label"] for option in chat.last["options"]]
    await chat.say("١١:٣٠")
    await chat.say("اسمي سالم التجريبي")
    await chat.say("٠٥٠١٢٣٤٥٦٧")
    await chat.say("١٠١٢٣٤٥٦٧٨")
    answer = await chat.say("بدون تأمين، سأدفع بنفسي")
    assert "سالم التجريبي" in answer["reply"] and "+966501234567" in answer["reply"]
    answer = await chat.say("نعم")

    [booking] = await saved_booking(session)
    assert booking.booking_reference in answer["reply"] and "تم حجز موعدك" in answer["reply"]
    assert booking.full_name == "سالم التجريبي"
    assert len(llm.received) == 1


async def test_a_sick_child_goes_to_pediatrics(chat, llm):
    llm.will_say("symptoms", specialty="general", branch="dubai")

    await chat.say("fever and cough")
    await chat.press("duration:today")
    answer = await chat.press("age:child")

    assert "Pediatrics" in answer["reply"]
    assert "not available at Dubai Clinic" in answer["reply"]
    assert chat.values == ["branch:riyadh"]


async def test_all_times_can_be_reached(chat):
    await chat.say("book")
    await chat.press("specialty:dental")
    await chat.press("branch:dubai")
    await chat.press(chat.first("day"))
    first_page = [value for value in chat.values if value.startswith("slot:")]
    await chat.press("page:next")
    second_page = [value for value in chat.values if value.startswith("slot:")]

    assert (len(first_page), len(second_page)) == (8, 4)
    assert "page:next" not in chat.values
    await chat.press("page:days")
    assert chat.first("day")


async def test_slot_taken_by_someone_else(chat, client, redis):
    await chat.say("book")
    await chat.press("specialty:dental")
    await chat.press("branch:dubai")
    await chat.press(chat.first("day"))
    slot = chat.first("slot")
    await redis.set(lock_key(int(slot.split(":")[1])), str(uuid.uuid4()))

    answer = await chat.press(slot)

    assert "someone else has just taken" in answer["reply"]
    assert slot not in chat.values and chat.first("slot")


async def test_expired_hold_is_renewed_when_the_slot_is_still_free(chat, redis, session):
    slot_id = await go_to_name(chat)
    await chat.say("Sara Test")
    await chat.say("0501234567")
    await chat.give_id_without_insurance()
    await redis.delete(lock_key(slot_id))

    assert "is booked" in (await chat.press("confirm:yes"))["reply"]
    assert len(await saved_booking(session)) == 1


async def test_expired_hold_that_someone_else_took(chat, redis, session):
    slot_id = await go_to_name(chat)
    await chat.say("Sara Test")
    await chat.say("0501234567")
    await chat.give_id_without_insurance()
    await redis.set(lock_key(slot_id), str(uuid.uuid4()))

    answer = await chat.press("confirm:yes")

    assert "someone else has just taken" in answer["reply"]
    assert await saved_booking(session) == []
    # The name and phone are kept, so only a new time is needed.
    await chat.press(chat.first("slot"))
    assert "is booked" in (await chat.press("confirm:yes"))["reply"]


async def test_cancel_frees_the_slot(chat, redis):
    slot_id = await go_to_name(chat)
    assert await redis.exists(lock_key(slot_id))

    answer = await chat.say("cancel")

    assert "stopped" in answer["reply"]
    assert not await redis.exists(lock_key(slot_id))


async def test_name_and_phone_never_reach_the_llm(chat, llm):
    await go_to_name(chat)

    assert "first and last name" in (await chat.say("what do you mean by that"))["reply"]
    assert "first and last name" in (await chat.say("12345"))["reply"]
    await chat.say("Sara Test")
    assert "full mobile number" in (await chat.say("050 12"))["reply"]
    assert "full mobile number" in (await chat.say("I will tell you later"))["reply"]
    await chat.say("+974 3312 3456")
    await chat.give_id_without_insurance()

    assert "+97433123456" in chat.last["reply"]
    assert llm.received == []


async def test_faq_during_booking_returns_to_the_question(chat, llm):
    await go_to_name(chat)

    answer = await chat.say("How can I pay?")

    assert "cash or card" in answer["reply"] and "full name" in answer["reply"]
    assert llm.received == []


async def test_changing_the_branch_during_booking(chat, llm):
    await chat.say("book")
    await chat.press("specialty:general")
    await chat.press("branch:dubai")
    llm.will_say("book_appointment", branch="riyadh")

    await chat.say("actually my family prefers the other city")
    await chat.press(chat.first("day"))

    assert chat.last["options"][0]["label"] == "9:00 AM"  # 06:00 UTC in Riyadh


async def test_details_can_be_corrected(chat, session):
    await go_to_name(chat)
    await chat.say("Sara Tset")
    await chat.say("0501234567")
    await chat.give_id_without_insurance()

    assert "full name" in (await chat.press("confirm:edit"))["reply"]
    await chat.say("Sara Test")
    await chat.say("0501234567")
    await chat.give_id_without_insurance()
    await chat.press("confirm:yes")

    [booking] = await saved_booking(session)
    assert booking.full_name == "Sara Test"


async def test_a_button_that_was_not_offered_is_refused(chat, session):
    await chat.say("book")

    answer = await chat.press("slot:1")

    assert "no longer active" in answer["reply"]
    assert chat.first("specialty")


async def test_second_booking_in_the_same_chat(chat, session):
    for _ in range(2):
        await go_to_name(chat)
        await chat.say("Sara Test")
        await chat.say("0501234567")
        await chat.give_id_without_insurance()
        await chat.press("confirm:yes")

    assert len(await saved_booking(session)) == 2

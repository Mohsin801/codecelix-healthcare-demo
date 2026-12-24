"""The chat brain on WhatsApp: questions, booking, emergency, handoff and odd messages."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models import (
    Appointment,
    Channel,
    ChatSession,
    Delivery,
    Language,
    Patient,
    Sender,
    SessionState,
    StaffAlert,
    WhatsAppInbox,
)
from app.whatsapp.incoming import read
from tests.whatsapp_helpers import OUR_NUMBER_ID, body, buttons_of, text_of


async def test_greeting_and_menu_as_a_list(phone):
    answer = await phone.write("hello")
    assert "virtual receptionist" in answer
    assert "1. Book an appointment" in answer and "5. Talk to staff" in answer
    assert "action:my-bookings" in phone.buttons
    assert phone.meta.sent[-1]["interactive"]["type"] == "list"
    assert len(phone.meta.typing) == 1


async def test_arabic_gets_arabic(phone):
    answer = await phone.write("مرحبا")
    assert "موظف الاستقبال" in answer
    assert phone.meta.sent[-1]["interactive"]["action"]["button"] == "اختر"


async def test_faq_without_the_llm(phone, llm):
    await phone.write("hello")
    await phone.press("action:faq")
    assert await phone.press("faq:opening-hours")
    assert llm.received == []


async def test_symptoms_through_the_llm(phone, llm):
    llm.will_say("symptoms", specialty="dental")
    answer = await phone.write("my tooth hurts when I drink cold water")
    assert "How long" in answer
    await phone.press("duration:days")
    answer = await phone.press("age:adult")
    assert "not a diagnosis" in answer
    # The sender's number is never part of what the LLM receives.
    assert phone.number not in "".join(llm.received)


async def test_booking_with_buttons(phone, session, llm):
    answer = await phone.book()
    assert "Your appointment is booked" in answer
    main, pin, calendar = phone.meta.sent[-3:]
    assert pin["location"]["latitude"] == "25.2"
    url = calendar["interactive"]["action"]["parameters"]["url"]
    assert url.startswith("https://calendar.google.com/calendar/render?action=TEMPLATE")
    for private in ("Sara", phone.number, "784"):
        assert private not in url
    # Only the first message is followed, so the others cannot mix up its status.
    assert "biz_opaque_callback_data" in main and "biz_opaque_callback_data" not in pin

    booking = await session.scalar(select(Appointment))
    patient = await session.get(Patient, booking.patient_id)
    assert booking.channel == Channel.WHATSAPP and booking.session_id == (await phone.chat()).id
    # The number comes from WhatsApp, so the patient is not asked for it.
    assert patient.phone == "+971500000067"
    assert not any("mobile number" in text_of(sent) for sent in phone.meta.sent)
    assert llm.received == []


async def test_booking_in_arabic_with_typed_numbers_only(phone, session):
    await phone.write("مرحبا")
    await phone.write("١")  # book
    assert "أي قسم" in text_of(phone.meta.sent[-1])
    await phone.write("2")
    await phone.write("1")
    await phone.write("٢")  # the second day, not a day of the month
    await phone.write("3")  # the third time, not three o'clock
    await phone.write("سارة التجريبية")
    await phone.write("1")  # demo ID
    await phone.write("3")  # no insurance
    answer = await phone.write("نعم")
    assert "تم حجز موعدك" in answer
    assert await session.scalar(select(func.count(Appointment.id))) == 1


async def test_the_summary_shows_only_the_end_of_the_phone_number(phone, session):
    await phone.book()
    [summary] = [text_of(s) for s in phone.meta.sent if "Please check" in text_of(s)]
    assert "•0067" in summary and "500000067" not in summary
    # The booking itself keeps the complete number.
    assert await session.scalar(select(Patient.phone)) == "+971500000067"


async def test_a_typed_id_is_masked(phone):
    await phone.write("book")
    await phone.press("specialty:dental")
    await phone.press("branch:dubai")
    await phone.press(phone.first("day"))
    await phone.press(phone.first("slot"))
    await phone.write("Sara Test")
    await phone.write("784-1990-1234567-1")
    assert "1234567" not in " ".join(m.text for m in await phone.transcript())


async def test_the_same_message_is_answered_once(phone, session):
    raw = phone.typed("hello", message_id="wamid.same")
    assert len(await phone.receive(raw)) == 1
    assert await phone.receive(raw) == []
    twice = json.loads(json.dumps(raw))
    twice["entry"] *= 2
    assert await phone.receive(twice) == []
    assert await session.scalar(select(func.count(ChatSession.id))) == 1


async def test_two_new_messages_in_one_webhook_keep_their_order(phone):
    raw = phone.typed("hello")
    raw["entry"] += phone.typed("thanks")["entry"]
    first, second = await phone.receive(raw)
    assert "virtual receptionist" in text_of(first) and "You are welcome" in text_of(second)


async def test_every_number_has_its_own_chat(phone, session):
    other = phone.second_phone("966500000011")
    await phone.write("book")
    await other.write("hello")
    assert (await phone.chat()).id != (await other.chat()).id
    assert phone.meta.sent[-1]["to"] == "966500000011"


# Emergency and handoff


@pytest.mark.parametrize("words", ["I have chest pain", "عندي ألم في الصدر"])
async def test_emergency_alerts_staff_and_shows_the_number(phone, session, llm, words):
    answer = await phone.write(words)
    assert "998" in answer and "997" not in answer  # a UAE number, so the UAE ambulance
    assert (await phone.chat()).state == SessionState.HUMAN_HANDOFF
    assert await session.scalar(select(StaffAlert.reason)) == "emergency"
    assert llm.received == []


async def test_a_number_of_another_country_sees_all_ambulance_numbers(phone):
    answer = await phone.second_phone("447700900123").write("chest pain")
    assert all(number in answer for number in ("998", "997", "999"))


async def test_emergency_at_the_end_of_a_very_long_message(phone):
    assert "998" in await phone.write("hello " * 500 + "I have chest pain")


async def test_emergency_in_a_picture_caption(phone, session):
    sent = await phone.receive(
        body(phone.number, {"type": "image", "image": {"id": "1", "caption": "heart attack help"}})
    )
    assert "998" in text_of(sent[0])
    assert await session.scalar(select(func.count(StaffAlert.id))) == 1


async def test_emergency_when_the_database_is_down(phone):
    def broken():
        raise ConnectionError("the database is down")

    working, phone.inbox.sessions = phone.inbox.sessions, broken
    raw = phone.typed("chest pain", message_id="wamid.e")
    for _ in range(2):  # Meta sends it again, but the patient gets the numbers once
        with pytest.raises(ConnectionError):
            await phone.inbox.receive(read(json.dumps(raw).encode(), OUR_NUMBER_ID))
    [sent] = phone.meta.sent
    assert "998" in text_of(sent) and "alerted" not in text_of(sent)
    phone.inbox.sessions = working
    assert "alerted our staff" in text_of((await phone.receive(raw))[0])  # and now staff know


async def test_handoff_keeps_the_ai_silent(phone):
    await phone.write("hello")
    assert "passing this chat" in await phone.press("action:staff")
    typing = len(phone.meta.typing)
    assert await phone.write("are you there?") == ""
    assert len(phone.meta.typing) == typing  # no "typing" while nobody is writing


# Messages that cannot be read


@pytest.mark.parametrize(
    "content",
    [
        {"type": "audio", "audio": {"id": "1"}},
        {"type": "image", "image": {"id": "1"}},
        {"type": "document", "document": {"id": "1"}},
        {"type": "unsupported", "errors": [{"code": 131051}]},
        {"type": "something_new"},
        {"type": "text", "text": {"body": "  "}},
        {"type": "interactive", "interactive": {"type": "nfm_reply", "nfm_reply": {}}},
    ],
)
async def test_unsupported_messages_get_a_clear_answer_in_both_languages(phone, content):
    [sent] = await phone.receive(body(phone.number, content))
    assert "only read text" in text_of(sent) and "الرسائل المكتوبة" in text_of(sent)
    assert "998" in text_of(sent)
    assert (await phone.transcript())[0].text.startswith("[")


async def test_a_voice_message_does_not_lose_the_open_question(phone):
    await phone.write("book")
    buttons = dict(phone.buttons)
    [sent] = await phone.receive(body(phone.number, {"type": "audio", "audio": {"id": "1"}}))
    assert "Which department" in text_of(sent)
    assert buttons_of(sent).keys() == buttons.keys()
    assert "Which branch" in await phone.press("specialty:dental")


async def test_reactions_and_other_numbers_are_ignored(phone, session):
    assert await phone.receive(body(phone.number, {"type": "reaction", "reaction": {}})) == []
    raw = phone.typed("hello")
    raw["entry"][0]["changes"][0]["value"]["metadata"]["phone_number_id"] = "222"
    assert await phone.receive(raw) == []
    without_number = phone.typed("hello")
    del without_number["entry"][0]["changes"][0]["value"]["messages"][0]["from"]
    assert await phone.receive(without_number) == []
    assert await session.scalar(select(func.count(WhatsAppInbox.message_id))) == 0


# When the server was off, or something breaks


async def test_old_messages_are_not_answered_as_if_they_were_new(phone, llm):
    answer = await phone.write("book", minutes_ago=60)
    assert "we were offline" in answer and "لم نكن متصلين" in answer
    assert await phone.write("dental please", minutes_ago=59) == ""  # said only once
    assert [m.text for m in await phone.transcript() if m.sender == Sender.PATIENT] == [
        "book",
        "dental please",
    ]
    assert llm.received == []


async def test_an_old_emergency_still_alerts_staff(phone, session):
    assert "998" in await phone.write("chest pain", minutes_ago=180)
    assert await session.scalar(select(func.count(StaffAlert.id))) == 1


async def test_a_message_cut_off_by_a_stop_gets_an_apology(phone, session):
    await phone.write("hello")
    session.add(WhatsAppInbox(message_id="wamid.cut", session_id=(await phone.chat()).id))
    old = datetime.now(UTC) - timedelta(days=9)
    session.add(
        WhatsAppInbox(
            message_id="wamid.old",
            session_id=(await phone.chat()).id,
            created_at=old,
            finished=True,
        )
    )
    await session.flush()
    await phone.inbox.recover()
    await phone.deliver()
    assert "send your message again" in text_of(phone.meta.sent[-1])
    left = set(await session.scalars(select(WhatsAppInbox.message_id)))
    assert "wamid.cut" in left and "wamid.old" not in left
    count = len(phone.meta.sent)
    await phone.inbox.recover()
    await phone.deliver()
    assert len(phone.meta.sent) == count


async def test_a_crash_in_the_chat_brain_is_not_silence(phone, monkeypatch, caplog):
    async def crash(*_):
        raise RuntimeError("bug")

    monkeypatch.setattr(phone.inbox, "_run_brain", crash)
    assert "talk to our staff" in await phone.write("hello")
    assert "998" in await phone.write("chest pain")
    assert phone.number not in caplog.text


async def test_the_website_cannot_open_a_whatsapp_chat(phone, client, llm):
    await phone.write("hello")
    session_id = str((await phone.chat()).id)
    assert (await client.get(f"/api/v1/chat/sessions/{session_id}")).status_code == 404
    answer = await client.post(
        "/api/v1/chat/messages", json={"session_id": session_id, "text": "hello"}
    )
    assert answer.status_code == 404


async def test_language_is_remembered_for_buttons(phone):
    await phone.write("مرحبا")
    assert "أي قسم" in await phone.press("action:book")
    assert (await phone.chat()).language == Language.ARABIC
    sent = [m for m in await phone.transcript() if m.sender == Sender.AI]
    assert all(m.delivery == Delivery.SENT for m in sent)

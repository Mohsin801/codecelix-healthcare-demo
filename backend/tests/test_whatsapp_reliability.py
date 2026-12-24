"""One failed or late message must never block the next one, or leave the patient without an answer.

The first tests repeat the phone check of 2026-12-24: two messages "6" that chose a time reached us
almost three and about five minutes after they were sent, in the wrong order.
"""

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select

from app.api.whatsapp import PATH, signature_of, webhook_app
from app.config import settings
from app.models import Appointment, Delivery, Doctor, Sender, Slot, StaffAlert, WhatsAppInbox
from app.whatsapp import inbox as inbox_module
from app.whatsapp.client import SendError
from app.whatsapp.incoming import read
from app.whatsapp.runtime import whatsapp
from tests.whatsapp_helpers import OUR_NUMBER_ID, body, status, text_of, webhook


async def choose_a_day(phone, **sent) -> None:
    """The same typed answers as on the real phone, with a week of free times as in the demo."""
    doctor = await phone.session.scalar(select(Doctor).where(Doctor.code == "doctor-1"))
    first = datetime.now(UTC).replace(hour=5, minute=0, second=0, microsecond=0)
    for day in range(3, 9):
        for half_hours in range(12):
            start = first + timedelta(days=day, minutes=30 * half_hours)
            end = start + timedelta(minutes=30)
            phone.session.add(Slot(doctor=doctor, start_at=start, end_at=end))
    await phone.session.flush()
    await phone.write("hello", **sent)
    assert "Which department" in await phone.write("1", **sent)
    await phone.write("2", **sent)
    await phone.write("1", **sent)
    assert "Which one would you like?" in await phone.write("4", **sent)


def sixth_time(phone) -> str:
    return [value for value in phone.buttons if value.startswith("slot:")][5]


async def held_slots(redis) -> dict[str, str]:
    return {key: await redis.get(key) async for key in redis.scan_iter("slot_lock:*")}


# Late


async def test_a_typed_time_that_arrives_late_is_held_and_asks_for_the_name(phone, redis, caplog):
    await choose_a_day(phone, minutes_ago=3)
    slot = sixth_time(phone)
    answer = await phone.write("6", minutes_ago=2.7)
    assert "holding this time for you" in answer and "full name" in answer
    slot_id = slot.removeprefix("slot:")
    assert await held_slots(redis) == {f"slot_lock:{slot_id}": str((await phone.chat()).id)}
    chat = await phone.chat()
    assert (chat.context["step"], chat.context["slot_id"]) == ("name", int(slot_id))
    assert (await phone.transcript())[-1].delivery == Delivery.SENT


async def test_a_late_answer_is_not_used_for_a_newer_question(phone, redis, session):
    """The patient got no answer to "6" and sent it again. Then the first one arrives as well."""
    await choose_a_day(phone)
    lost = phone.typed("6", minutes_ago=2.7)
    assert "full name" in await phone.write("6")
    [sent] = await phone.receive(lost)
    assert "arrived late" in text_of(sent) and "full name" in text_of(sent)
    assert (await phone.chat()).context["full_name"] is None
    await phone.write("Sara Test")
    assert (await phone.chat()).context["full_name"] == "Sara Test"
    assert len(await held_slots(redis)) == 1


async def test_the_two_sixes_of_the_phone_check(phone, redis):
    """Sent at 17:20 and 17:21 UTC. The second arrived first, and the first minutes later."""
    await choose_a_day(phone, minutes_ago=6)
    first, second = phone.typed("6", minutes_ago=5.5), phone.typed("6", minutes_ago=4.7)
    assert "holding this time for you" in text_of((await phone.receive(second))[0])
    [sent] = await phone.receive(first)
    assert "arrived late" in text_of(sent) and "letters only" not in text_of(sent)
    chat = await phone.chat()
    assert (chat.context["step"], chat.context["full_name"]) == ("name", None)
    assert len(await held_slots(redis)) == 1


async def test_a_late_yes_does_not_book(phone, session):
    await phone.write("book")
    lost = phone.typed("yes", minutes_ago=2)
    await phone.press("specialty:dental")
    await phone.press("branch:dubai")
    await phone.press(phone.first("day"))
    await phone.press(phone.first("slot"))
    await phone.write("Sara Test")
    await phone.press("national_id:demo")
    await phone.press("insurance:none")
    assert "arrived late" in text_of((await phone.receive(lost))[0])
    assert await session.scalar(select(func.count(Appointment.id))) == 0


async def test_a_late_emergency_is_still_an_emergency(phone, session):
    lost = phone.typed("chest pain", minutes_ago=3)
    await phone.write("hello")
    assert "998" in text_of((await phone.receive(lost))[0])
    assert await session.scalar(select(func.count(StaffAlert.id))) == 1


async def test_a_late_message_still_reaches_staff(phone):
    lost = phone.typed("my crown broke", minutes_ago=3)
    await phone.write("hello")
    await phone.press("action:staff")
    assert await phone.receive(lost) == []
    assert (await phone.transcript())[-1].text == "my crown broke"


async def test_messages_in_one_webhook_are_put_in_the_order_they_were_sent(phone):
    raw = phone.typed("thanks")
    raw["entry"] += phone.typed("hello", minutes_ago=1)["entry"]
    first, second = await phone.receive(raw)
    assert "virtual receptionist" in text_of(first) and "You are welcome" in text_of(second)


# Something hangs or breaks


async def test_a_message_that_hangs_gets_an_apology_and_frees_the_next(phone, monkeypatch):
    await choose_a_day(phone)
    real, calls = phone.inbox._run_brain, []

    async def hangs_once(*args):
        calls.append(args)
        if len(calls) == 1:
            await asyncio.Event().wait()
        await real(*args)

    monkeypatch.setattr(phone.inbox, "_run_brain", hangs_once)
    monkeypatch.setattr(inbox_module, "ANSWER_SECONDS", 1)
    raw = phone.typed("6")
    raw["entry"] += phone.typed("6")["entry"]
    async with asyncio.timeout(20):
        first, second = await phone.receive(raw)
    assert "send your last message again" in text_of(first)
    assert "full name" in text_of(second)


async def test_a_hanging_emergency_still_shows_the_number(phone, monkeypatch):
    async def hangs(*_):
        await asyncio.Event().wait()

    monkeypatch.setattr(phone.inbox, "_run_brain", hangs)
    monkeypatch.setattr(inbox_module, "EMERGENCY_SECONDS", 0.2)
    async with asyncio.timeout(20):
        assert "998" in await phone.write("chest pain")


async def test_a_failed_message_is_finished_and_not_excused_twice(phone, monkeypatch, session):
    async def crash(*_):
        raise RuntimeError("bug")

    monkeypatch.setattr(phone.inbox, "_run_brain", crash)
    assert "send your last message again" in await phone.write("6")
    unfinished = select(func.count()).where(WhatsAppInbox.finished.is_(False))
    assert await session.scalar(unfinished) == 0


async def test_one_unreadable_message_does_not_stop_the_others(phone):
    good = phone.typed("hello")
    broken = body(phone.number, {"type": "text", "text": "not an object"})
    nonsense = webhook(messages=[7, {"id": "wamid.n", "from": phone.number, "type": "text"}])
    nonsense["entry"][0]["changes"][0]["value"]["statuses"] = [None, {"status": 3}]
    good["entry"] = nonsense["entry"] + broken["entry"] + good["entry"]
    answers = [text_of(sent) for sent in await phone.receive(good)]
    assert any("only read text" in answer for answer in answers)
    assert "virtual receptionist" in answers[-1]


async def test_a_broken_status_does_not_stop_a_message(phone):
    raw = phone.typed("hello")
    huge = {"id": "wamid.x", "status": "sent", "biz_opaque_callback_data": "9" * 30}
    raw["entry"][0]["changes"][0]["value"]["statuses"] = [huge]
    [sent] = await phone.receive(raw)
    assert "virtual receptionist" in text_of(sent)


async def test_a_reply_that_cannot_be_built_goes_out_as_plain_text(phone, session):
    await phone.write("hello")
    message = (await phone.transcript())[-1]
    message.data = message.data | {"options": [{"wrong": "form"}]}
    message.delivery = Delivery.PENDING
    await session.flush()
    count = len(phone.meta.sent)
    await phone.write("thanks")
    first, second = phone.meta.sent[count:]
    assert first["type"] == "text" and "virtual receptionist" in text_of(first)
    assert "You are welcome" in text_of(second)


async def test_buttons_that_meta_refuses_become_plain_text(phone):
    phone.meta.errors = [SendError("131009")]
    [sent] = await phone.receive(phone.typed("book"))
    assert sent["type"] == "text" and "1. " in text_of(sent)
    assert (await phone.transcript())[-1].delivery == Delivery.SENT


async def test_a_failed_send_does_not_block_the_next_one(phone):
    phone.meta.errors = [SendError("131026")]
    assert await phone.write("hello") == ""
    assert "Which department" in await phone.write("book")
    replies = [m for m in await phone.transcript() if m.sender == Sender.AI]
    assert [m.delivery for m in replies] == [Delivery.FAILED, Delivery.SENT]


async def test_a_minute_without_internet_does_not_lose_the_answer(phone):
    phone.meta.errors = [SendError("no_connection", try_again=True)] * 4
    assert "virtual receptionist" in await phone.write("hello")
    assert sum(phone.waits) >= 60


async def test_redis_errors_do_not_send_a_message_twice(phone, monkeypatch):
    await phone.write("hello")

    async def down(*_, **__):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(phone.outbox.redis, "delete", down)
    await phone.write("thanks")
    count = len(phone.meta.sent)
    await phone.deliver()
    assert len(phone.meta.sent) == count
    assert (await phone.transcript())[-1].delivery == Delivery.SENT


# What the log says, so that the next delay is explained in one look


@pytest.fixture
async def outside(monkeypatch):
    monkeypatch.setattr(type(settings.whatsapp_app_secret), "get_secret_value", lambda _: "made-up")
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", OUR_NUMBER_ID)
    transport = httpx.ASGITransport(app=webhook_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_the_log_shows_the_delay_and_no_private_data(phone, outside, monkeypatch, caplog):
    caplog.set_level(logging.WARNING)
    monkeypatch.setattr(whatsapp, "inbox", phone.inbox)
    raw = json.dumps(phone.typed("a private word", minutes_ago=2.7)).encode()
    signed = {"X-Hub-Signature-256": signature_of(raw, "made-up")}
    assert (await outside.post(PATH, content=raw, headers=signed)).status_code == 200
    await phone.inbox.idle()
    assert "LATE, sent 16" in caplog.text and "handled in" in caplog.text
    assert phone.number not in caplog.text and "private word" not in caplog.text


async def test_every_refusal_is_logged(outside, caplog):
    signed = {"X-Hub-Signature-256": signature_of(b"{}", "made-up")}
    assert (await outside.post(PATH, content=b"{}", headers=signed)).status_code == 503
    assert "not ready" in caplog.text


def test_reading_keeps_what_it_understands():
    raw = body("971500000067", {"type": "text", "text": {"body": "hi"}})
    raw["entry"].insert(0, 5)
    assert [m.text for m in read(json.dumps(raw).encode(), OUR_NUMBER_ID).messages] == ["hi"]


# The 5-minute hold


async def seconds_held(redis) -> int:
    [key] = await held_slots(redis)
    return await redis.ttl(key)


async def spend(redis, seconds_left: int) -> None:
    [key] = await held_slots(redis)
    await redis.expire(key, seconds_left)


async def test_the_hold_starts_again_when_the_phone_gets_the_message(phone, redis):
    await choose_a_day(phone)
    await phone.write("6")
    held = (await phone.transcript())[-1]
    await spend(redis, 40)  # the delivery took more than 4 minutes
    await phone.receive(status(held.id, "delivered"))
    assert await seconds_held(redis) > 290


async def test_the_hold_starts_again_after_a_slow_send(phone, redis, monkeypatch):
    await choose_a_day(phone)
    phone.meta.errors = [SendError("131000", try_again=True)]

    async def slow(_seconds):
        await spend(redis, 40)

    monkeypatch.setattr(phone.outbox, "wait", slow)
    await phone.write("6")
    assert await seconds_held(redis) > 290


async def test_nothing_else_makes_the_hold_longer(phone, redis):
    await choose_a_day(phone)
    await phone.write("6")
    held = (await phone.transcript())[-1]
    await phone.receive(status(held.id, "delivered"))
    await spend(redis, 40)
    for name in ("delivered", "read"):  # a repeated status, and opening the chat later
        await phone.receive(status(held.id, name))
    await phone.write("Sara Test")
    await phone.receive(status((await phone.transcript())[-1].id, "delivered"))
    assert await seconds_held(redis) <= 40


async def test_a_late_delivery_does_not_take_a_time_from_someone_else(phone, redis):
    await choose_a_day(phone)
    await phone.write("6")
    held = (await phone.transcript())[-1]
    [key] = await held_slots(redis)
    await redis.set(key, "another-chat", ex=100)
    await phone.receive(status(held.id, "delivered"))
    assert await redis.get(key) == "another-chat" and await redis.ttl(key) <= 100

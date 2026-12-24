"""The send queue: limits, errors, the 24-hour window, delivery status and staff replies."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.agents.replies import LABELS
from app.agents.rules import FAQ_MENU
from app.agents.state import Option
from app.models import AlertReason, Delivery, Language, Sender, SessionState
from app.services.chat_store import ChatStore
from app.services.faq import load_faqs
from app.services.handoff_timeout import return_quiet_chats
from app.whatsapp.client import SendError, WhatsAppClient
from app.whatsapp.format import BUTTON_TITLE, ROW_TITLE, messages, titles
from tests.chat_helpers import Chat
from tests.staff_helpers import StaffBrowser, error_code, set_accounts
from tests.whatsapp_helpers import FakeMeta, check_limits, status, text_of

EN, AR = Language.ENGLISH, Language.ARABIC


@pytest.fixture
async def sara(monkeypatch, client):
    set_accounts(monkeypatch)
    browser = StaffBrowser()
    await browser.log_in("Sara")
    return browser


async def hand_over(phone, sara):
    """The patient asks for a person and Sara takes the chat."""
    await phone.write("hello")
    await phone.press("action:staff")
    chat = await phone.chat()
    chat.session_id = chat.id  # what the staff helper reads
    await sara.take(chat)
    return chat


# Format


@pytest.mark.parametrize("language", [EN, AR])
def test_every_fixed_button_fits_without_being_cut(language):
    faqs = load_faqs().faqs
    options = [Option(value=value, label=words[language]) for value, words in LABELS.items()]
    options += [Option(value=f"faq:{i}", label=faqs[i].question(language)) for i in FAQ_MENU]
    for option in options:
        # Questions with more than 3 choices are always lists. FAQs and symptoms are among them.
        in_a_list = option.value.split(":")[0] in ("faq", "symptom", "duration")
        [title] = titles([option], language, ROW_TITLE if in_a_list else BUTTON_TITLE)
        assert "…" not in title, option.value


@pytest.mark.parametrize("language", [EN, AR])
@pytest.mark.parametrize("count", range(11))
def test_any_number_of_options_stays_within_the_limits(language, count):
    options = [Option(value=f"visit:{n}", label="Same long name " * 6) for n in range(count)]
    for text in ("Short", "Long text. " * 90, "Very long. " * 600):
        for payload in messages("971500000067", 7, text, language, options):
            check_limits(payload)


def test_branches_are_recognisable():
    options = [
        Option(value="branch:dubai", label="CodeCelix Demo Clinic, Dubai"),
        Option(value="branch:doha", label="CodeCelix Demo Clinic, Doha"),
    ]
    assert titles(options, EN, BUTTON_TITLE) == ["Dubai", "Doha"]


# Errors


@pytest.mark.parametrize("code", ["131056", "130429", "131000", "no_connection"])
async def test_a_short_problem_is_tried_three_times(phone, code):
    phone.meta.errors = [SendError(code, try_again=True), SendError(code, try_again=True)]
    assert await phone.write("hello")
    assert phone.waits == [2, 8]
    assert (await phone.transcript())[-1].delivery == Delivery.SENT


async def test_after_three_tries_it_has_failed(phone):
    phone.meta.errors = [SendError("131000", try_again=True)] * 3
    assert await phone.write("hello") == ""
    message = (await phone.transcript())[-1]
    assert (message.delivery, message.delivery_error) == (Delivery.FAILED, "131000")


async def test_a_refused_number_is_not_tried_again(phone):
    phone.meta.errors = [SendError("131030")]
    await phone.write("hello")
    assert phone.waits == []
    assert (await phone.transcript())[-1].delivery_error == "131030"


async def test_an_expired_token_shows_on_the_dashboard_until_it_works_again(phone, sara):
    assert (await sara.chats())["whatsapp_problem"] is None
    phone.meta.errors = [SendError("190")]
    await phone.write("hello")
    assert (await sara.chats())["whatsapp_problem"] == "190"
    await phone.write("hello")
    assert (await sara.chats())["whatsapp_problem"] is None


async def test_a_lost_map_pin_does_not_fail_the_booking(phone):
    await phone.write("book")
    await phone.press("specialty:dental")
    await phone.press("branch:dubai")
    await phone.press(phone.first("day"))
    await phone.press(phone.first("slot"))
    await phone.write("Sara Test")
    await phone.press("national_id:demo")
    await phone.press("insurance:none")
    phone.meta.errors = [None, SendError("131009")]
    assert "booked" in await phone.press("confirm:yes")
    assert phone.meta.sent[-1]["interactive"]["type"] == "cta_url"
    assert (await phone.transcript())[-1].delivery == Delivery.SENT


def client_answering(status_code: int, body: dict | None = None, error=None) -> WhatsAppClient:
    def answer(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer made-up-token"
        assert "made-up-token" not in str(request.url)
        if error:
            raise error
        return httpx.Response(status_code, json=body or {})

    client = WhatsAppClient("https://meta.example/v1", "111", "made-up-token")
    client._http._transport = httpx.MockTransport(answer)
    return client


@pytest.mark.parametrize(
    ("client", "code", "try_again"),
    [
        (client_answering(401, {"error": {"code": 190}}), "190", False),
        (client_answering(400, {"error": {"code": 131030}}), "131030", False),
        (client_answering(400, {"error": {"code": 131056}}), "131056", True),
        (client_answering(500, {"error": {"code": 131000}}), "131000", True),
        (client_answering(503), "http_503", True),
        (client_answering(200, error=httpx.ConnectError("x")), "no_connection", True),
        # Meta may have the message, so a second try could show it twice.
        (client_answering(200, error=httpx.ReadTimeout("x")), "no_answer", False),
    ],
)
async def test_what_the_client_makes_of_an_error(client, code, try_again):
    with pytest.raises(SendError) as caught:
        await client.send({})
    assert (caught.value.code, caught.value.try_again) == (code, try_again)
    await client.show_typing("wamid.1")  # never fails


async def test_a_good_answer():
    await client_answering(200, {"messages": [{"id": "wamid.1"}]}).send({})


# Staff


async def test_staff_and_patient_talk_and_the_status_is_shown(phone, sara):
    chat = await hand_over(phone, sara)
    await phone.write("I have a question about my crown")
    assert (await sara.reply(chat, "Hello, this is Sara")).status_code == 204
    await phone.deliver()
    assert text_of(phone.meta.sent[-1]) == "Hello, this is Sara"

    detail = await sara.detail(chat)
    assert detail["channel"] == "whatsapp" and detail["patient"]["phone"] == "+971500000067"
    message = detail["messages"][-1]
    assert (message["staff_name"], message["delivery"]) == ("Sara", "sent")
    for name in ("delivered", "read"):
        await phone.receive(status(message["id"], name))
        assert (await sara.detail(chat))["messages"][-1]["delivery"] == name
    await phone.receive(status(message["id"], "sent"))  # late
    assert (await sara.detail(chat))["messages"][-1]["delivery"] == "read"
    [line] = (await sara.chats())["open"]
    assert line["channel"] == "whatsapp"


async def test_failed_reply_can_be_sent_again(phone, sara):
    chat = await hand_over(phone, sara)
    await sara.reply(chat, "Hello")
    await phone.deliver()
    message = (await sara.detail(chat))["messages"][-1]
    await phone.receive(status(message["id"], "failed", 131026))
    message = (await sara.detail(chat))["messages"][-1]
    assert (message["delivery"], message["delivery_error"]) == ("failed", "131026")

    path = f"/chats/{chat.session_id}/messages/{message['id']}/send-again"
    assert (await sara.http.post(path)).status_code == 204
    count = len(phone.meta.sent)
    await phone.deliver()
    assert len(phone.meta.sent) == count + 1
    assert (await sara.http.post(path)).status_code == 204  # a double click sends nothing more
    await phone.deliver()
    assert len(phone.meta.sent) == count + 1


async def test_only_the_owner_of_a_chat_can_send_again(phone, sara):
    await phone.write("hello")
    await phone.press("action:staff")
    chat = await phone.chat()
    message = (await phone.transcript())[-1]
    answer = await sara.http.post(f"/chats/{chat.id}/messages/{message.id}/send-again")
    assert error_code(answer) == "NOT_TAKEN"


async def test_no_reply_after_24_hours(phone, sara, session):
    chat = await hand_over(phone, sara)
    chat.last_patient_message_at = datetime.now(UTC) - timedelta(hours=24, minutes=1)
    await session.flush()
    assert error_code(await sara.reply(chat, "Hello")) == "WINDOW_CLOSED"
    detail = await sara.detail(chat)
    assert datetime.fromisoformat(detail["reply_until"]) < datetime.now(UTC)

    # Closing still works. The goodbye cannot be sent, and Meta is not even asked.
    count = len(phone.meta.sent)
    assert (await sara.finish(chat, "closed")).status_code == 204
    await phone.deliver()
    assert len(phone.meta.sent) == count
    assert (await phone.transcript())[-1].delivery_error == "131047"

    await phone.write("hello")  # a new message opens the window again
    assert (await phone.chat()).last_patient_message_at > datetime.now(UTC) - timedelta(minutes=1)


async def test_an_old_repeated_message_does_not_open_the_window(phone, session):
    await phone.write("hello")
    newest = (await phone.chat()).last_patient_message_at
    await phone.write("hi", minutes_ago=300)
    assert (await phone.chat()).last_patient_message_at == newest


async def test_back_to_the_ai_and_closing_reach_the_phone(phone, sara):
    chat = await hand_over(phone, sara)
    await sara.finish(chat, "returned_to_ai")
    await phone.deliver()
    assert "assistant is back" in text_of(phone.meta.sent[-1])
    assert "My appointments" in text_of(phone.meta.sent[-1])
    assert "department" in await phone.write("book")


async def test_a_timeout_reaches_the_phone_too(phone, sara, session, redis):
    chat = await hand_over(phone, sara)
    chat.last_activity_at = datetime.now(UTC) - timedelta(hours=2)
    await session.flush()
    await return_quiet_chats(session, redis)
    await phone.deliver()
    assert "assistant is back" in text_of(phone.meta.sent[-1])
    assert (await phone.chat()).state == SessionState.AI_ACTIVE


async def test_a_website_chat_is_never_sent_to_whatsapp(session, phone, client, llm):
    web = Chat(client)
    await web.say("hello")
    await phone.deliver()
    assert phone.meta.sent == []


async def test_ended_chats_show_the_channel(phone, sara):
    chat = await hand_over(phone, sara)
    await sara.finish(chat, "closed")
    [ended] = (await sara.chats())["ended"]
    assert ended["channel"] == "whatsapp"


async def test_the_queue_survives_a_restart(phone, session):
    """Whatever is still "pending" in the database is sent by the next server."""
    await phone.write("hello")
    store, chat = ChatStore(session), await phone.chat()
    await store.hand_off(chat.id, AlertReason.PATIENT_REQUEST)
    await store.add_message(chat.id, Sender.STAFF, "Written before the stop", {"staff_name": "x"})
    fresh = FakeMeta()
    phone.outbox.client = fresh
    await phone.outbox.start_sending()
    [task] = phone.outbox._sending.values()
    await task
    assert [text_of(payload) for payload in fresh.sent] == ["Written before the stop"]

"""A fake Meta and a fake phone. No test sends anything. All numbers are made up."""

import itertools
import json
import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.models import Channel, ChatSession, Message
from app.services.reminders import Reminders, RunResult
from app.whatsapp.client import SendError
from app.whatsapp.inbox import Inbox
from app.whatsapp.incoming import read
from app.whatsapp.outbox import Outbox

OUR_NUMBER_ID = "111"
_ids = itertools.count(1)


def same_session(session):
    """The test session, as if it were a new one. It is rolled back after the test."""

    @asynccontextmanager
    async def sessions():
        yield session

    return sessions


def body(phone: str, content: dict, minutes_ago: float = 0, message_id: str | None = None) -> dict:
    sent_at = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    message = {
        "id": message_id or f"wamid.{next(_ids)}",
        "from": phone,
        "timestamp": str(int(sent_at.timestamp())),
    }
    return webhook(messages=[message | content])


def webhook(**value) -> dict:
    value |= {"messaging_product": "whatsapp", "metadata": {"phone_number_id": OUR_NUMBER_ID}}
    change = {"field": "messages", "value": value}
    return {"object": "whatsapp_business_account", "entry": [{"id": "1", "changes": [change]}]}


def status(message_id: int, name: str, code: int | None = None) -> dict:
    update = {"id": "wamid.x", "status": name, "biz_opaque_callback_data": str(message_id)}
    if code:
        update["errors"] = [{"code": code, "title": "x"}]
    return webhook(statuses=[update])


class FakeMeta:
    """Checks every message against Meta's limits, and fails when a test asks for it."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.typing: list[str] = []
        self.errors: list[SendError | None] = []

    async def send(self, payload: dict) -> None:
        if self.errors and (error := self.errors.pop(0)):
            raise error
        check_limits(payload)
        self.sent.append(payload)

    async def show_typing(self, message_id: str) -> None:
        self.typing.append(message_id)


def check_limits(payload: dict) -> None:
    """https://developers.facebook.com/documentation/business-messaging/whatsapp/messages"""
    assert payload["messaging_product"] == "whatsapp"
    assert re.fullmatch(r"\d{8,15}", payload["to"])
    if payload["type"] == "text":
        assert 0 < len(payload["text"]["body"]) <= 4096
    if payload["type"] != "interactive":
        return
    content = payload["interactive"]
    text, action = content["body"]["text"], content["action"]
    assert text
    if content["type"] == "button":
        assert len(text) <= 1024 and 1 <= len(action["buttons"]) <= 3
        replies = [button["reply"] for button in action["buttons"]]
        assert all(0 < len(r["title"]) <= 20 and 0 < len(r["id"]) <= 256 for r in replies)
        assert len({r["title"] for r in replies}) == len(replies)
        assert len({r["id"] for r in replies}) == len(replies)
    elif content["type"] == "list":
        assert len(text) <= 4096 and 0 < len(action["button"]) <= 20
        rows = [row for section in action["sections"] for row in section["rows"]]
        assert 1 <= len(rows) <= 10
        assert all(0 < len(section["title"]) <= 24 for section in action["sections"])
        assert all(0 < len(r["title"]) <= 24 and 0 < len(r["id"]) <= 200 for r in rows)
        assert all(0 < len(r.get("description", "x")) <= 72 for r in rows)
        assert len({r["title"] for r in rows}) == len(rows)
    else:
        assert content["type"] == "cta_url" and len(text) <= 1024
        assert 0 < len(action["parameters"]["display_text"]) <= 20
        assert action["parameters"]["url"].startswith("https://")


def text_of(payload: dict) -> str:
    if payload["type"] == "interactive":
        return payload["interactive"]["body"]["text"]
    return payload["text"]["body"] if payload["type"] == "text" else ""


def buttons_of(payload: dict) -> dict[str, str]:
    """Button value -> the id that the phone sends back."""
    if payload["type"] != "interactive" or payload["interactive"]["type"] == "cta_url":
        return {}
    action = payload["interactive"]["action"]
    ids = [button["reply"]["id"] for button in action.get("buttons", [])]
    ids += [row["id"] for section in action.get("sections", []) for row in section["rows"]]
    return {value.rpartition("|")[0]: value for value in ids}


class Phone:
    def __init__(self, session, redis, faq, llm, number: str = "971500000067") -> None:
        self.session = session
        self.number = number
        self.meta = FakeMeta()
        self.waits: list[float] = []
        sessions = same_session(session)
        self.redis = redis
        self.later = timedelta(0)  # how far the fake clock is ahead
        self.outbox = Outbox(sessions, redis, self.meta, self._wait, self.clock)
        self.inbox = Inbox(sessions, redis, faq, llm, self.outbox)
        self.buttons: dict[str, str] = {}

    def clock(self) -> datetime:
        return datetime.now(UTC) + self.later

    async def remind(self, **later) -> RunResult:
        """n8n calls, after this much time has passed. Then the queue sends."""
        self.later = timedelta(**later)
        result = await Reminders(self.session, self.redis, self.clock).run()
        before = len(self.meta.sent)
        await self.deliver()
        for payload in self.meta.sent[before:]:
            self.buttons = buttons_of(payload) or self.buttons
        return result

    async def _wait(self, seconds: float) -> None:
        self.waits.append(seconds)

    def second_phone(self, number: str) -> "Phone":
        """Another patient of the same clinic."""
        other = Phone.__new__(Phone)
        other.__dict__ = self.__dict__ | {"number": number, "buttons": {}}
        return other

    async def receive(self, raw: dict) -> list[dict]:
        """Deliver a webhook and return everything that was sent because of it."""
        before = len(self.meta.sent)
        await self.inbox.receive(read(json.dumps(raw).encode(), OUR_NUMBER_ID))
        await self.inbox.idle()
        await self.deliver()
        new = self.meta.sent[before:]
        for payload in new:
            self.buttons = buttons_of(payload) or self.buttons
        return new

    async def deliver(self) -> None:
        for session_id in await self.session.scalars(select(ChatSession.id)):
            await self.outbox.send_chat(session_id)

    async def write(self, text: str, **more) -> str:
        """Send a text and return the text of the answer."""
        sent = await self.receive(self.typed(text, **more))
        return "\n".join(filter(None, map(text_of, sent)))

    def typed(self, text: str, **more) -> dict:
        return body(self.number, {"type": "text", "text": {"body": text}}, **more)

    async def press(self, value: str, button: str | None = None) -> str:
        """Press a button of the last answer, or an older one by its id."""
        reply = {"id": button or self.buttons[value], "title": "x"}
        kind = "list_reply"
        content = {"type": "interactive", "interactive": {"type": kind, kind: reply}}
        sent = await self.receive(body(self.number, content))
        return "\n".join(filter(None, map(text_of, sent)))

    def first(self, kind: str) -> str:
        return next(value for value in self.buttons if value.startswith(f"{kind}:"))

    async def chat(self) -> ChatSession:
        chat = await self.session.scalar(
            select(ChatSession).where(
                ChatSession.external_id == self.number, ChatSession.channel == Channel.WHATSAPP
            )
        )
        await self.session.refresh(chat)
        return chat

    async def transcript(self) -> list[Message]:
        found = await self.session.scalars(
            select(Message)
            .where(Message.session_id == (await self.chat()).id)
            .order_by(Message.id)
            .execution_options(populate_existing=True)
        )
        return list(found)

    async def book(self, name: str = "Sara Test") -> str:
        """Book a visit from start to end. Returns the last answer."""
        await self.write("book")
        await self.press("specialty:dental")
        await self.press("branch:dubai")
        await self.press(self.first("day"))
        await self.press(self.first("slot"))
        await self.write(name)
        await self.press("national_id:demo")
        await self.press("insurance:none")
        return await self.press("confirm:yes")

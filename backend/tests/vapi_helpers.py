"""A fake Vapi and a fake caller. No test uses the network, a microphone or call credit."""

import json
import uuid

import httpx
from sqlalchemy import select

from app.api.vapi import PATH
from app.models import ChatSession, Message

SECRET = "made-up-vapi-secret"
HEADERS = {"Authorization": f"Bearer {SECRET}"}
GREETING = {"role": "assistant", "content": "Hello, how can I help?"}


def request_of(call_id: str, messages: list[dict], language: str = "en", **more) -> dict:
    """The parts of Vapi's request that we use, and some that must not matter."""
    return {
        "model": "clinic",
        "messages": messages,
        "temperature": 0,
        "stream": True,
        "call": {"id": call_id, "type": "webCall", "orgId": "x"},
        "metadata": {"language": language},
        "somethingNew": {"a": 1},
    } | more


def words_of(stream: str) -> str:
    """Put a streamed answer together, and check its form on the way."""
    events = [event for event in stream.split("\n\n") if event]
    assert events.pop() == "data: [DONE]"
    parts = [json.loads(event.removeprefix("data: ")) for event in events]
    assert all(part["object"] == "chat.completion.chunk" for part in parts)
    assert [part["choices"][0]["finish_reason"] for part in parts][-1] == "stop"
    return "".join(part["choices"][0]["delta"].get("content", "") for part in parts)


class Caller:
    def __init__(self, client: httpx.AsyncClient, session, language: str = "en") -> None:
        self.client = client
        self.session = session
        self.language = language
        self.call_id = str(uuid.uuid4())
        self.messages = [GREETING]

    async def ask(self) -> str:
        """One request, as Vapi would send it now."""
        body = request_of(self.call_id, self.messages, self.language)
        answer = await self.client.post(PATH, json=body, headers=HEADERS)
        assert answer.status_code == 200, answer.text
        return words_of(answer.text)

    async def say(self, text: str) -> str:
        self.messages.append({"role": "user", "content": text})
        answer = await self.ask()
        self.messages.append({"role": "assistant", "content": answer})
        return answer

    async def say_all(self, *texts: str) -> str:
        for text in texts:
            answer = await self.say(text)
        return answer

    async def chat(self) -> ChatSession:
        chat = await self.session.get(ChatSession, uuid.UUID(self.call_id))
        await self.session.refresh(chat)
        return chat

    async def transcript(self) -> list[Message]:
        query = select(Message).where(Message.session_id == uuid.UUID(self.call_id))
        return list(await self.session.scalars(query.order_by(Message.id)))

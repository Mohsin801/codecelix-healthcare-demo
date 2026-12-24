"""One turn of a call: what the caller said, and what the voice answers.

Vapi sends the whole conversation each time, and often more than once for the same turn: when it
tries again, and when the caller only took a breath and goes on. A booking must not move on because
of that, so the last turn is remembered. The same words get the same answer. Longer or corrected
words replace the turn: the chat goes back to the state before it.

A booking, a handoff and an emergency are final. They are never taken back.
"""

import asyncio
import logging
import uuid
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from typing import Literal
from weakref import WeakValueDictionary

from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import delete, func, select

from app.agents.booking_flow import Reply
from app.agents.graph import chat_graph
from app.agents.nodes import Tools
from app.agents.replies import ambulance_numbers, emergency_reply, voice_text
from app.agents.state import ChatContext, Notice
from app.models import Channel, Language, Message, SessionState
from app.services.booking import BookingService
from app.services.chat_lock import ChatLock
from app.services.chat_store import ChatStore
from app.services.emergency import find_emergency
from app.services.faq import FaqSearch
from app.services.live import Live
from app.services.llm import LLMProvider
from app.services.pms import MockPMS
from app.services.slot_lock import SlotLock
from app.services.text import detect_language
from app.voice.heard import write_digits
from app.voice.speech import GOODBYE, spoken

logger = logging.getLogger(__name__)

REMEMBER_SECONDS = 60 * 60
MAX_TEXT = 1000  # the same limit as on the website
SWITCH_WORDS = 3  # one foreign word, such as "okay" or "Dubai", does not change the language
WAIT_FOR_CHAT_SECONDS = 10


@dataclass(frozen=True)
class Heard:
    """The end of the conversation that Vapi sent."""

    call_id: uuid.UUID
    text: str  # everything the caller said since the last answer
    answers: int  # how many times the assistant has spoken, which tells the turns apart
    language: Language  # of the assistant that was called


class LastTurn(BaseModel):
    answers: int
    text: str
    reply: str
    language: Language
    end: Literal["emergency", "handoff", "goodbye"] | None = None
    final: bool = False
    context: dict = {}  # before this turn
    last_message: int = 0  # the newest message before this turn


class Turns:
    def __init__(
        self,
        sessions: Callable,
        redis: Redis,
        faq: Callable[[], FaqSearch],
        llm: Callable[[], LLMProvider],
    ) -> None:
        self.sessions = sessions
        self.redis = redis
        self.faq = faq
        self.llm = llm
        self._locks: WeakValueDictionary[uuid.UUID, asyncio.Lock] = WeakValueDictionary()

    async def answer(self, heard: Heard) -> str:
        """What the voice says. It never fails, because silence would be the worst answer."""
        text = write_digits(heard.text)[:MAX_TEXT]
        emergency = find_emergency(text)
        try:
            if emergency:  # does not wait for a slower turn before it
                return await self._emergency(heard, text, emergency)
            lock = self._locks.setdefault(heard.call_id, asyncio.Lock())
            async with lock:
                return await self._answer(heard, text)
        except Exception:
            logger.exception("A turn of call %s failed", heard.call_id)
            language = detect_language(text) or heard.language
            if emergency:
                reply = emergency_reply(emergency, None, language, False, Channel.VOICE)
                return self._speak(reply, language, end=True)
            numbers = ambulance_numbers(None, language)
            return self._speak(voice_text("try_again", language, numbers=numbers), language)

    async def _emergency(self, heard: Heard, text: str, category: str) -> str:
        last = None
        with suppress(Exception):  # without Redis the numbers must still be said
            last = await self._last(heard.call_id)
        if last and last.end == "emergency":
            return last.reply
        language = detect_language(text) or heard.language
        async with self.sessions() as session:
            result = await self._run(session, heard.call_id, text, language)
        reply = self._speak(result["reply"], result["language"], end=True)
        turn = LastTurn(
            answers=heard.answers,
            text=heard.text,
            reply=reply,
            language=result["language"],
            end="emergency",
            final=True,
        )
        with suppress(Exception):
            await self._remember(heard.call_id, turn)
        return reply

    async def _answer(self, heard: Heard, text: str) -> str:
        last = await self._last(heard.call_id)
        if last:
            if last.end in ("emergency", "handoff"):
                return last.reply  # the call is over; say it again if it was not heard
            same_turn = heard.answers <= last.answers
            if same_turn and (last.final or heard.text == last.text):
                return last.reply
        async with self.sessions() as session:
            store = ChatStore(session)
            if last and same_turn:
                before, last_message = last.context, last.last_message
                await self._take_back(session, heard.call_id, last)
            else:
                chat = await store.find(heard.call_id)
                before = chat.context if chat else {}
                newest = select(func.max(Message.id)).where(Message.session_id == heard.call_id)
                last_message = await session.scalar(newest) or 0
            language = self._language(text, last.language if last else heard.language)
            result = await self._run(session, heard.call_id, text, language)

        end = None
        if result["session_state"] == SessionState.HUMAN_HANDOFF:
            end = "emergency" if result.get("notice") == Notice.EMERGENCY else "handoff"
        elif result.get("notice") == Notice.GOODBYE:
            end = "goodbye"
        language, card = result["language"], result.get("card")
        reply = self._speak(result.get("reply"), language, result.get("context"), end is not None)
        turn = LastTurn(
            answers=heard.answers,
            text=heard.text,
            reply=reply,
            language=language,
            end=end,
            final=end in ("emergency", "handoff") or bool(card and card.kind == "booking"),
            context=before,
            last_message=last_message,
        )
        newer = await self._last(heard.call_id)
        if newer and newer.end == "emergency":  # it came while this turn was running
            return newer.reply
        await self._remember(heard.call_id, turn)
        return reply

    async def _run(self, session, call_id: uuid.UUID, text: str, language: Language) -> dict:
        """The same chat brain as on the website and on WhatsApp."""
        tools = Tools(
            store=ChatStore(session),
            lock=ChatLock(self.redis, WAIT_FOR_CHAT_SECONDS),
            booking=BookingService(MockPMS(session), SlotLock(self.redis)),
            faq=self.faq(),
            llm=self.llm(),
        )
        try:
            return await chat_graph().ainvoke(
                {
                    "session_id": call_id,
                    "channel": Channel.VOICE,
                    "text": text,
                    "choice": None,
                    "widget_language": language,
                },
                context=tools,
            )
        finally:
            with suppress(Exception):
                await tools.lock.release()
            await Live(self.redis).publish(call_id)

    async def _take_back(self, session, call_id: uuid.UUID, last: LastTurn) -> None:
        """Forget the last turn, because the caller had not finished the sentence."""
        store, slots = ChatStore(session), SlotLock(self.redis)
        chat = await store.find(call_id)
        if chat is None or chat.state != SessionState.AI_ACTIVE:
            return
        before = ChatContext.model_validate(last.context)
        held = ChatContext.model_validate(chat.context).slot_id
        if held and held != before.slot_id:
            await slots.release(held, call_id)
        if before.slot_id and held != before.slot_id:
            await slots.acquire(before.slot_id, call_id)  # booking checks this again
        await session.execute(
            delete(Message).where(Message.session_id == call_id, Message.id > last.last_message)
        )
        await store.save_context(call_id, before.model_dump(mode="json"))
        await store.commit()

    @staticmethod
    def _language(text: str, now: Language) -> Language:
        found = detect_language(text)
        return found if found and len(text.split()) >= SWITCH_WORDS else now

    @staticmethod
    def _speak(
        reply: str | None, language: Language, context: ChatContext | None = None, end: bool = False
    ) -> str:
        said = spoken(Reply(reply or ""), None if end else context, language)
        return f"{said} {GOODBYE[language]}" if end else said

    async def _last(self, call_id: uuid.UUID) -> LastTurn | None:
        saved = await self.redis.get(_key(call_id))
        return LastTurn.model_validate_json(saved) if saved else None

    async def _remember(self, call_id: uuid.UUID, turn: LastTurn) -> None:
        await self.redis.set(_key(call_id), turn.model_dump_json(), ex=REMEMBER_SECONDS)


def _key(call_id: uuid.UUID) -> str:
    return f"voice_turn:{call_id}"

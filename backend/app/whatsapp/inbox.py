"""Receives WhatsApp messages: save the id first, answer Meta at once, then run the chat brain."""

import asyncio
import logging
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from time import monotonic

from redis.asyncio import Redis
from sqlalchemy import delete, func, select, update
from sqlalchemy import text as text_sql
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.graph import chat_graph
from app.agents.handoff import say_and_continue
from app.agents.nodes import Tools
from app.agents.replies import ambulance_numbers, emergency_reply, say
from app.models import (
    Channel,
    ChatSession,
    Language,
    Message,
    Sender,
    SessionState,
    WhatsAppInbox,
)
from app.services.booking import BookingService
from app.services.chat_lock import ChatLock
from app.services.chat_store import ChatInfo, ChatStore
from app.services.emergency import find_emergency
from app.services.faq import FaqSearch
from app.services.live import Live
from app.services.llm import LLMProvider
from app.services.patient_input import LOCAL_PHONES
from app.services.pms import MockPMS
from app.services.redact import mask_ids, mask_phone
from app.services.slot_lock import SlotLock
from app.services.text import detect_language
from app.whatsapp.client import SendError
from app.whatsapp.format import messages as whatsapp_messages
from app.whatsapp.incoming import DeliveryUpdate, Incoming, IncomingMessage
from app.whatsapp.outbox import Outbox, save_update

logger = logging.getLogger(__name__)

TOO_OLD = timedelta(minutes=10)  # Meta kept it while our server was off
KEEP_IDS = timedelta(days=8)  # Meta repeats a message for up to 7 days
WAIT_FOR_CHAT_SECONDS = 15
# Nothing may take longer. A normal answer needs 0.1 seconds, or up to 8 with Gemini.
SAVE_SECONDS = 10
ANSWER_SECONDS = 45
EMERGENCY_SECONDS = 20
MAX_CHAT_TEXT = 1000  # the same limit as on the website
# What staff read in the transcript in place of something that is not downloaded.
NOTES = {
    "audio": "Voice message",
    "image": "Picture",
    "video": "Video",
    "document": "File",
    "sticker": "Sticker",
    "location": "Location",
    "contacts": "Contact card",
}


class Inbox:
    def __init__(
        self, sessions, redis: Redis, faq: FaqSearch, llm: LLMProvider, outbox: Outbox
    ) -> None:
        self.sessions = sessions
        self.redis = redis
        self.faq = faq
        self.llm = llm
        self.outbox = outbox
        self._running: set[asyncio.Task] = set()
        # One message of a chat at a time. asyncio locks are fair, so the order stays the same.
        self._turns: defaultdict[uuid.UUID, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._emergencies_without_database: set[str] = set()

    # Before Meta gets its answer: only a quick save

    async def receive(self, incoming: Incoming) -> None:
        new, failed = [], None
        for message in incoming.messages:  # each on its own, so one cannot stop the others
            try:
                async with asyncio.timeout(SAVE_SECONDS), self.sessions() as session:
                    saved = await self._save_once(session, message)
                    await session.commit()
            except Exception as error:
                failed = error
                await self._answer_emergencies_without_database([message])
                continue
            if saved:
                new.append((message, *saved))
        for status in incoming.updates:
            await self._save_status(status)
        for message in new:
            self._start(self._process(*message))
        if failed:
            raise failed  # Meta gets an error and sends everything again later

    async def _save_status(self, status: DeliveryUpdate) -> None:
        """A lost status is only a missing word on the dashboard, so it never stops anything."""
        try:
            async with asyncio.timeout(SAVE_SECONDS), self.sessions() as session:
                session_id = await save_update(session, self.redis, status)
                await session.commit()
        except Exception:
            logger.exception("A WhatsApp delivery status was not saved")
            return
        if session_id:
            await Live(self.redis).publish(session_id)

    async def _save_once(
        self, session: AsyncSession, message: IncomingMessage
    ) -> tuple[uuid.UUID, bool] | None:
        """Return the chat of this number, or None if the message was here before.

        The second value says that a message which was sent later is already here.
        """
        chat = insert(ChatSession).values(
            id=uuid.uuid4(),  # random, so nobody can guess a chat from a phone number
            channel=Channel.WHATSAPP,
            language=Language.ENGLISH,
            external_id=message.phone,
            context={"country": _country_of(message.phone)},
            last_patient_message_at=message.sent_at,
        )
        saved = await session.execute(
            chat.on_conflict_do_update(
                index_elements=[ChatSession.external_id],
                # Fixed text, not a parameter: PostgreSQL would stop matching the index after a few
                # messages, when it starts to reuse one plan for all values.
                index_where=text_sql("channel = 'whatsapp'"),
                set_={
                    "last_patient_message_at": func.greatest(
                        ChatSession.last_patient_message_at, chat.excluded.last_patient_message_at
                    )
                },
            ).returning(ChatSession.id, ChatSession.last_patient_message_at)
        )
        session_id, newest = saved.one()
        is_new = await session.scalar(
            insert(WhatsAppInbox)
            .values(message_id=message.id, session_id=session_id)
            .on_conflict_do_nothing()
            .returning(WhatsAppInbox.message_id)
        )
        return (session_id, newest > message.sent_at) if is_new else None

    # After the answer to Meta

    def _start(self, work) -> None:
        task = asyncio.create_task(work)
        self._running.add(task)
        task.add_done_callback(self._running.discard)

    async def idle(self) -> None:
        """Wait until every received message is done."""
        while self._running:
            await asyncio.gather(*self._running)

    async def _process(
        self, message: IncomingMessage, session_id: uuid.UUID, is_overtaken: bool
    ) -> None:
        start = monotonic()
        if find_emergency(message.text):
            await self._answer_emergency(message, session_id)  # does not wait for its turn
        else:
            async with self._turns[session_id]:
                try:
                    async with asyncio.timeout(ANSWER_SECONDS):
                        await self._answer(message, session_id, is_overtaken)
                except Exception:
                    logger.exception("A WhatsApp message in chat %s was not answered", session_id)
                    await self._say_sorry(message, session_id)
        self.outbox.wake()
        logger.warning("Chat %s: message handled in %.1f s", session_id, monotonic() - start)

    async def _answer_emergency(self, message: IncomingMessage, session_id: uuid.UUID) -> None:
        """Also when it is late, and also when the database or Redis fails on the way."""
        try:
            async with asyncio.timeout(EMERGENCY_SECONDS), self.sessions() as session:
                await self._run_brain(session, message, session_id)
        except Exception:
            logger.exception("The chat brain failed in an emergency in chat %s", session_id)
            await self._answer_emergencies_without_database([message])
            return
        self.outbox.wake()
        try:
            async with asyncio.timeout(SAVE_SECONDS), self.sessions() as session:
                await _finish(session, message)
            await Live(self.redis).publish(session_id)
        except Exception:
            logger.exception("The emergency was answered, but not marked as finished")

    async def _answer(
        self, message: IncomingMessage, session_id: uuid.UUID, is_overtaken: bool
    ) -> None:
        async with self.sessions() as session:
            store = ChatStore(session)
            chat = await store.find(session_id)
            if chat.state != SessionState.HUMAN_HANDOFF:
                self._start(self.outbox.client.show_typing(message.id))
            if message.sent_at < datetime.now(UTC) - TOO_OLD:
                await self._answer_late(store, message, session_id, chat)
            elif is_overtaken and chat.state != SessionState.HUMAN_HANDOFF:
                await self._answer_overtaken(store, message, session_id)
            elif not message.is_supported:
                await self._answer_unsupported(store, message, session_id, chat)
            else:
                await self._run_brain(session, message, session_id)
            await _finish(session, message)
        await Live(self.redis).publish(session_id)

    async def _run_brain(
        self, session: AsyncSession, message: IncomingMessage, session_id: uuid.UUID
    ) -> None:
        tools = Tools(
            ChatStore(session),
            ChatLock(self.redis, WAIT_FOR_CHAT_SECONDS),
            BookingService(MockPMS(session), SlotLock(self.redis)),
            self.faq,
            self.llm,
        )
        text = message.text
        if not find_emergency(text):  # an emergency word can also be at the end of a long text
            text = text[:MAX_CHAT_TEXT]
        try:
            result = await chat_graph().ainvoke(
                {
                    "session_id": session_id,
                    "channel": Channel.WHATSAPP,
                    "text": text,
                    "choice": message.choice,
                    "old_button": await self._is_old(session, message, session_id),
                },
                context=tools,
            )
        finally:
            await tools.lock.release()
        if result.get("emergency") and not result.get("alerted"):
            await self._send_now(message.phone, result["reply"], result["language"])

    async def _is_old(
        self, session: AsyncSession, message: IncomingMessage, session_id: uuid.UUID
    ) -> bool:
        if not message.choice:
            return False
        newest = await session.scalar(
            select(func.max(Message.id)).where(
                Message.session_id == session_id,
                Message.sender == Sender.AI,
                Message.data["options"] != func.jsonb_build_array(),
                # A reminder can arrive between a question and its "Yes".
                ~Message.data.has_key("reminder"),
            )
        )
        return message.asked_in != newest

    async def _answer_unsupported(
        self, store: ChatStore, message: IncomingMessage, session_id: uuid.UUID, chat: ChatInfo
    ) -> None:
        """Voice, pictures and files are never downloaded. In both languages, as we cannot know."""
        chat = await store.open(session_id, Channel.WHATSAPP)
        await self._save_note(store, message, session_id)
        text = _both("unsupported", chat)
        if chat.state == SessionState.HUMAN_HANDOFF:
            await store.add_message(session_id, Sender.AI, text)
        else:
            booking = BookingService(MockPMS(store.session), SlotLock(self.redis))
            await say_and_continue(store, booking, session_id, text)
        await store.commit()

    async def _answer_late(
        self, store: ChatStore, message: IncomingMessage, session_id: uuid.UUID, chat: ChatInfo
    ) -> None:
        """The answer could be about something long gone, so ask the patient to write again."""
        await self._save_note(store, message, session_id)
        # Once, also when ten old messages arrive together. Staff answer in their own chats.
        first = await self.redis.set(f"was_offline:{session_id}", 1, nx=True, ex=600)
        if first and chat.state != SessionState.HUMAN_HANDOFF:
            await store.add_message(session_id, Sender.AI, _both("was_offline", chat))
        await store.commit()

    async def _answer_overtaken(
        self, store: ChatStore, message: IncomingMessage, session_id: uuid.UUID
    ) -> None:
        """It answered a question that is no longer open: a late "6" is not a name."""
        chat = await store.open(session_id, Channel.WHATSAPP)
        await self._save_note(store, message, session_id)
        booking = BookingService(MockPMS(store.session), SlotLock(self.redis))
        await say_and_continue(store, booking, session_id, say("arrived_late", chat.language))
        await store.commit()

    async def _save_note(
        self, store: ChatStore, message: IncomingMessage, session_id: uuid.UUID
    ) -> None:
        text = mask_ids(message.text[:MAX_CHAT_TEXT])
        if message.choice:
            text = "[Button]"
        elif not message.is_supported:
            text = f"[{NOTES.get(message.kind, 'Unknown message')}] {text}".strip()
        await store.add_message(session_id, Sender.PATIENT, text)

    # When something is broken

    async def _say_sorry(self, message: IncomingMessage, session_id: uuid.UUID) -> None:
        """The patient must not wait for an answer that never comes."""
        language = detect_language(message.text) or Language.ENGLISH
        numbers = ambulance_numbers(_country_of(message.phone), language)
        text = say("try_again", language, numbers=numbers)
        try:
            async with asyncio.timeout(SAVE_SECONDS), self.sessions() as session:
                store = ChatStore(session)
                await store.add_message(session_id, Sender.AI, text)
                await _finish(session, message)
        except Exception:
            await self._send_now(message.phone, text, language)

    async def _answer_emergencies_without_database(self, received: list[IncomingMessage]) -> None:
        """The ambulance numbers never wait for the database."""
        for message in received:
            category = find_emergency(message.text)
            if not category or message.id in self._emergencies_without_database:
                continue
            self._emergencies_without_database.add(message.id)
            logger.critical("EMERGENCY from %s was not saved", mask_phone(message.phone))
            language = detect_language(message.text) or Language.ENGLISH
            text = emergency_reply(category, _country_of(message.phone), language, alerted=False)
            await self._send_now(message.phone, text, language)

    async def _send_now(self, phone: str, text: str, language: Language) -> None:
        """Without the queue, which needs the database."""
        [payload] = whatsapp_messages(phone, 0, text, language, [])
        try:
            await self.outbox.client.send(payload)
        except SendError as error:
            logger.critical("Nothing could be sent to %s: %s", mask_phone(phone), error.code)

    # At the start of the server

    async def recover(self) -> None:
        """Messages that a sudden stop cut off, and ids that are no longer needed."""
        async with self.sessions() as session:
            cut_off = await session.scalars(
                update(WhatsAppInbox)
                .where(WhatsAppInbox.finished.is_(False))
                .values(finished=True)
                .returning(WhatsAppInbox.session_id)
            )
            store = ChatStore(session)
            for session_id in set(cut_off):
                chat = await store.find(session_id)
                await store.add_message(session_id, Sender.AI, _both("was_offline", chat))
            await session.execute(
                delete(WhatsAppInbox).where(WhatsAppInbox.created_at < func.now() - KEEP_IDS)
            )
            await session.commit()


async def _finish(session: AsyncSession, message: IncomingMessage) -> None:
    await session.execute(
        update(WhatsAppInbox).where(WhatsAppInbox.message_id == message.id).values(finished=True)
    )
    await session.commit()


def _both(key: str, chat: ChatInfo) -> str:
    country = chat.context.get("country")
    return "\n\n".join(
        say(key, language, numbers=ambulance_numbers(country, language))
        for language in (Language.ENGLISH, Language.ARABIC)
    )


def _country_of(phone: str) -> str | None:
    """For the right ambulance number. None for other countries, which shows all three."""
    for country, (code, _) in LOCAL_PHONES.items():
        if phone.startswith(code):
            return country
    return None

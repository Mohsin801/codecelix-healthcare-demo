"""The real app for the browser tests, with its own database, a fake LLM and fake embeddings.

Started by frontend/playwright.config.ts. It never touches the demo data, uses no Gemini quota and
does not load the 525 MB embedding model.
"""

import asyncio
import json
import os
import tempfile
from datetime import timedelta
from pathlib import Path

DATABASE = "codecelix_e2e"
PORT = 8020
# Before the app is imported. These win over the values in .env.
os.environ["POSTGRES_DB"] = DATABASE
os.environ["REDIS_URL"] = "redis://127.0.0.1:6380/5"
os.environ["GEMINI_API_KEY"] = ""
os.environ["WHATSAPP_ACCESS_TOKEN"] = ""
os.environ["DEMO_MODE"] = "true"
os.environ["REMINDER_SECRET"] = "made-up-secret"
os.environ["VAPI_PRIVATE_KEY"] = ""
os.environ["VAPI_PUBLIC_KEY"] = "made-up-public"
os.environ["VAPI_WEBHOOK_SECRET"] = "made-up-vapi-secret"

import asyncpg  # noqa: E402
import uvicorn  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.routing import APIRoute  # noqa: E402
from qdrant_client import AsyncQdrantClient  # noqa: E402

from app import seed  # noqa: E402
from app.api import chat, vapi, voice  # noqa: E402
from app.config import BACKEND, settings  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.redis_client import redis_client  # noqa: E402
from app.services.faq import FaqSearch  # noqa: E402
from app.services.llm import LLMProvider  # noqa: E402
from app.services.reminders import Reminders, utc_now  # noqa: E402
from app.voice.turns import Turns  # noqa: E402
from app.whatsapp.client import SendError  # noqa: E402
from app.whatsapp.inbox import Inbox  # noqa: E402
from app.whatsapp.incoming import read  # noqa: E402
from app.whatsapp.outbox import Outbox  # noqa: E402
from app.whatsapp.runtime import whatsapp  # noqa: E402
from tests.fakes import FakeEmbedder  # noqa: E402
from tests.whatsapp_helpers import OUR_NUMBER_ID, FakeMeta, body, text_of  # noqa: E402


class ScriptedLLM(LLMProvider):
    async def _complete(self, system: str, message: str, schema: dict) -> str:
        if "slow" in message:
            await asyncio.sleep(5)
        form = {"intent": "greeting", "confidence": 0.95, "specialty": "none", "branch": "none"}
        if "tooth" in message or "ضرس" in message:
            form |= {"intent": "symptoms", "specialty": "dental"}
        return json.dumps(form)


async def end_hold(session_id: str) -> None:
    """Ends the 5-minute hold of one chat now, so that a test does not have to wait."""
    async for key in redis_client.scan_iter("slot_lock:*"):
        if await redis_client.get(key) == session_id:
            await redis_client.delete(key)


meta = FakeMeta()


async def whatsapp_message(phone: str, text: str) -> None:
    """A patient writes on WhatsApp."""
    raw = body(phone, {"type": "text", "text": {"body": text}})
    await whatsapp.inbox.receive(read(json.dumps(raw).encode(), OUR_NUMBER_ID))


def whatsapp_sent(phone: str) -> list[str]:
    """What this phone shows."""
    return [text_of(payload) for payload in meta.sent if payload["to"] == phone]


def whatsapp_fails(code: str) -> None:
    """The next message is refused with this error of Meta."""
    meta.errors.append(SendError(code))


async def remind(seconds: int) -> dict:
    """n8n calls, as if this many seconds had passed."""
    async with SessionLocal() as session:
        later = timedelta(seconds=seconds)
        result = await Reminders(session, redis_client, lambda: utc_now() + later).run()
    whatsapp.wake()
    return result.model_dump()


async def create_database() -> None:
    connection = await asyncpg.connect(
        user=settings.postgres_user,
        password=settings.postgres_password,
        host=settings.postgres_host,
        port=settings.postgres_port,
        database="postgres",
    )
    await connection.execute(f'DROP DATABASE IF EXISTS "{DATABASE}" WITH (FORCE)')
    await connection.execute(f'CREATE DATABASE "{DATABASE}"')
    await connection.close()


async def serve() -> None:
    await seed.main()
    await redis_client.flushdb()
    faq = FaqSearch(
        AsyncQdrantClient(settings.qdrant_url), FakeEmbedder(), redis_client, "faqs_e2e"
    )
    await faq.index()
    chat.get_embedder = FakeEmbedder  # used by the warm-up at startup
    app.dependency_overrides[chat.get_llm] = ScriptedLLM
    app.dependency_overrides[chat.get_faq_search] = lambda: faq
    # First in the list, because the website answers every path that comes after it.
    for path, function, method in (
        ("/e2e/end-hold", end_hold, "POST"),
        ("/e2e/whatsapp", whatsapp_message, "POST"),
        ("/e2e/whatsapp", whatsapp_sent, "GET"),
        ("/e2e/whatsapp-fails", whatsapp_fails, "POST"),
        ("/e2e/remind", remind, "POST"),
    ):
        app.router.routes.insert(0, APIRoute(path, function, methods=[method]))
    # Calls: the browser tests play Vapi, and ask the path that is public in the real demo.
    turns = Turns(SessionLocal, redis_client, lambda: faq, ScriptedLLM)
    vapi.get_turns = lambda: turns
    app.router.routes.insert(0, APIRoute(vapi.PATH, vapi.answer, methods=["POST"]))
    voice.VOICE_FILE = Path(tempfile.gettempdir()) / "codecelix-e2e-voice.json"
    voice.VOICE_FILE.write_text(json.dumps({"assistants": {"en": "en", "ar": "ar"}}))
    # The real queue and inbox, with a fake Meta behind them.
    whatsapp.outbox = Outbox(SessionLocal, redis_client, meta)
    whatsapp.inbox = Inbox(SessionLocal, redis_client, faq, ScriptedLLM(), whatsapp.outbox)
    sending = asyncio.create_task(whatsapp.outbox.run())
    await uvicorn.Server(uvicorn.Config(app, port=PORT, log_level="warning")).serve()
    sending.cancel()


if __name__ == "__main__":
    asyncio.run(create_database())
    command.upgrade(Config(BACKEND / "alembic.ini"), "head")
    asyncio.run(serve())

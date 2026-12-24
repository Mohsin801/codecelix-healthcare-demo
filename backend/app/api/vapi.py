"""The second public path: Vapi asks here what the voice should say (its "custom LLM").

It lives on the webhook port only, next to the WhatsApp webhook (see app/api/whatsapp.py). The
format is the chat completions API of OpenAI. No model of OpenAI is used.
"""

import asyncio
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from functools import lru_cache

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse, Response, StreamingResponse

from app.agents.replies import voice_text
from app.api import chat
from app.api.whatsapp import webhook_app
from app.config import settings
from app.db import SessionLocal
from app.models import Language
from app.redis_client import redis_client
from app.services.secrets import same_secret
from app.voice.turns import Heard, Turns

logger = logging.getLogger(__name__)
BASE_PATH = "/webhooks/vapi"  # Vapi adds the rest itself
PATH = f"{BASE_PATH}/chat/completions"
MAX_BODY = 1024 * 1024
FILLER_AFTER_SECONDS = 1.5  # only answers that need Gemini take longer
_running: set[asyncio.Task] = set()


@lru_cache
def get_turns() -> Turns:
    return Turns(
        SessionLocal, redis_client, lambda: chat.get_faq_search(redis_client), chat.get_llm
    )


def _allowed(request: Request) -> bool:
    kind, _, given = request.headers.get("authorization", "").partition(" ")
    return kind.lower() == "bearer" and same_secret(
        given, settings.vapi_webhook_secret.get_secret_value()
    )


def _text(content) -> str:
    if isinstance(content, list):  # the long form of the same thing
        content = " ".join(part.get("text") or "" for part in content if isinstance(part, dict))
    return content.strip() if isinstance(content, str) else ""


def read(body: bytes) -> tuple[Heard, bool]:
    """Take what we need from the request. The rest, such as the audio settings, is ignored."""
    data = json.loads(body)
    said, answers = [], 0
    for message in data["messages"]:
        text = _text(message.get("content"))
        if message.get("role") == "assistant" and text:
            answers, said = answers + 1, []
        elif message.get("role") == "user" and text:
            said.append(text)
    metadata = data.get("metadata") or (data.get("call") or {}).get("metadata") or {}
    arabic = metadata.get("language") == Language.ARABIC
    language = Language.ARABIC if arabic else Language.ENGLISH
    heard = Heard(uuid.UUID(data["call"]["id"]), " ".join(said), answers, language)
    return heard, bool(data.get("stream"))


@webhook_app.post(PATH)
async def answer(request: Request) -> Response:
    if not _allowed(request):  # before anything is read
        logger.warning("Refused a voice request with a wrong secret")
        raise HTTPException(status.HTTP_403_FORBIDDEN)
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE)
    try:
        heard, stream = read(bytes(body))
    except (ValueError, TypeError, AttributeError, KeyError):
        logger.error("A voice request had an unknown form")  # no details: it holds patient text
        raise HTTPException(status.HTTP_400_BAD_REQUEST) from None

    # A task of its own: Vapi hangs up on a request when the caller goes on speaking, and that must
    # not stop a booking in the middle.
    turn = asyncio.create_task(_timed(heard))
    _running.add(turn)
    turn.add_done_callback(_running.discard)
    if stream:
        return StreamingResponse(_stream(turn, heard.language), media_type="text/event-stream")
    message = {"role": "assistant", "content": await asyncio.shield(turn)}
    return JSONResponse(_part("chat.completion", {"message": message}, "stop"))


async def _timed(heard: Heard) -> str:
    start = time.monotonic()
    reply = (
        await get_turns().answer(heard) if heard.text else voice_text("greeting", heard.language)
    )
    logger.warning(
        "Voice call %s: turn %s answered in %.0f ms",
        heard.call_id,
        heard.answers,
        (time.monotonic() - start) * 1000,
    )
    return reply


async def _stream(turn: asyncio.Task, language: Language) -> AsyncIterator[str]:
    done, _ = await asyncio.wait({turn}, timeout=FILLER_AFTER_SECONDS)
    if not done:
        yield _event(voice_text("one_moment", language) + " ")
    yield _event(await asyncio.shield(turn))
    yield _event(None)
    yield "data: [DONE]\n\n"


def _event(text: str | None) -> str:
    """One piece of the answer. The last one has no text."""
    delta = {} if text is None else {"role": "assistant", "content": text}
    part = _part("chat.completion.chunk", {"delta": delta}, "stop" if text is None else None)
    return f"data: {json.dumps(part, ensure_ascii=False)}\n\n"


def _part(kind: str, content: dict, finish: str | None) -> dict:
    return {
        "id": "clinic",
        "object": kind,
        "created": int(time.time()),
        "model": "clinic",
        "choices": [{"index": 0, "finish_reason": finish, **content}],
    }

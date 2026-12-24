"""What the website needs for a call. Private, like the rest of the website.

The browser talks to Vapi itself, with the public key. The private key never leaves the backend.
"""

import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.state import ChatContext, Step
from app.config import settings
from app.db import get_session
from app.models import Channel, SessionState
from app.redis_client import get_redis
from app.services.chat_lock import ChatLock
from app.services.chat_store import ChatStore
from app.services.slot_lock import SlotLock
from app.services.tunnel_check import DOWN_KEY
from app.voice.vapi import MAX_SECONDS, VOICE_FILE

CONFIG_PATH = "/api/v1/voice/config"
router = APIRouter(tags=["voice"])


class VoiceConfig(BaseModel):
    available: bool
    public_key: str | None = None
    assistants: dict[str, str] = {}  # by language
    max_seconds: int = MAX_SECONDS


@router.get(CONFIG_PATH)
async def config(redis: Annotated[Redis, Depends(get_redis)]) -> VoiceConfig:
    """Asked at every click. A call that cannot reach us is not started, so it costs nothing."""
    if not settings.vapi_public_key or await redis.exists(DOWN_KEY):
        return VoiceConfig(available=False)
    try:
        assistants = json.loads(VOICE_FILE.read_text())["assistants"]
    except (OSError, ValueError, KeyError):
        return VoiceConfig(available=False)
    return VoiceConfig(available=True, public_key=settings.vapi_public_key, assistants=assistants)


@router.post("/api/v1/voice/calls/{call_id}/end", status_code=status.HTTP_204_NO_CONTENT)
async def end(
    call_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> None:
    """Free the time that the caller was holding, so that the next call can have it."""
    store, lock = ChatStore(session), ChatLock(redis)
    await lock.acquire(call_id, wait_seconds=5)
    try:
        chat = await store.find(call_id)
        if not chat or chat.channel != Channel.VOICE or chat.state != SessionState.AI_ACTIVE:
            return
        context = ChatContext.model_validate(chat.context)
        if context.slot_id is None:
            return
        await SlotLock(redis).release(context.slot_id, call_id)
        # If the patient goes on in the chat, the time is asked again.
        context.slot_id, context.step, context.options = None, Step.TIME, []
        await store.save_context(call_id, context.model_dump(mode="json"))
        await store.commit()
    finally:
        await lock.release()

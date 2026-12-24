import uuid
from collections.abc import AsyncIterable
from functools import lru_cache
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field, StringConstraints, model_validator
from qdrant_client import AsyncQdrantClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.graph import chat_graph
from app.agents.nodes import Tools
from app.agents.state import Card, ChatContext, Notice, Option, Step
from app.api.pms import Service
from app.config import settings
from app.db import get_session
from app.models import Channel, Language, Sender, SessionState
from app.redis_client import get_redis
from app.services.booking import BookingService
from app.services.chat_lock import ChatBusy, ChatLock
from app.services.chat_store import ChatStore, WrongChannel
from app.services.embeddings import LocalEmbedder
from app.services.faq import FaqSearch
from app.services.live import Live
from app.services.llm import GeminiProvider, LLMProvider

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])


class ChatRequest(BaseModel):
    """Send `text` for a typed message, or `choice` for a pressed button."""

    session_id: uuid.UUID = Field(default_factory=uuid.uuid4)  # leave empty to start a chat
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""
    choice: Annotated[str, StringConstraints(max_length=100)] | None = None
    language: Language | None = None  # what the widget shows now; typed text wins over it

    @model_validator(mode="after")
    def has_content(self) -> "ChatRequest":
        if not self.text and not self.choice:
            raise ValueError("Send text or choice.")
        return self


class ReplyExtras(BaseModel):
    """What the widget shows besides the text of a reply."""

    options: list[Option] = []
    notice: Notice | None = None
    card: Card | None = None
    country: str | None = None  # set in an emergency when known, for the right ambulance number


class ChatStatus(BaseModel):
    session_id: uuid.UUID
    language: Language
    state: SessionState
    step: Step | None  # the open booking question
    hold_seconds: int | None  # time left on the held slot; 0 means that the hold has ended
    staff_joined: bool  # during a handoff: somebody has taken this chat


class ChatResponse(ChatStatus, ReplyExtras):
    reply: str | None  # empty while staff are handling the chat


class HistoryMessage(ReplyExtras):
    id: int
    sender: Sender
    text: str


class ChatHistory(ChatStatus):
    messages: list[HistoryMessage]


@lru_cache
def get_embedder() -> LocalEmbedder:
    return LocalEmbedder()


@lru_cache
def _qdrant() -> AsyncQdrantClient:
    return AsyncQdrantClient(settings.qdrant_url, check_compatibility=False)


@lru_cache
def get_llm() -> LLMProvider:
    return GeminiProvider(settings.gemini_api_key, settings.gemini_model, httpx.AsyncClient())


def get_faq_search(redis: Annotated[Redis, Depends(get_redis)]) -> FaqSearch:
    return FaqSearch(_qdrant(), get_embedder(), redis)


def get_tools(
    session: Annotated[AsyncSession, Depends(get_session)],
    redis: Annotated[Redis, Depends(get_redis)],
    booking: Service,
    faq: Annotated[FaqSearch, Depends(get_faq_search)],
    llm: Annotated[LLMProvider, Depends(get_llm)],
) -> Tools:
    return Tools(ChatStore(session), ChatLock(redis), booking, faq, llm)


def get_live(redis: Annotated[Redis, Depends(get_redis)]) -> Live:
    return Live(redis)


LiveSignals = Annotated[Live, Depends(get_live)]


async def chat_busy_response(request: Request, error: ChatBusy) -> JSONResponse:
    message = "Your last message is still being answered. Please wait a moment."
    return JSONResponse(
        {"error": {"code": "CHAT_BUSY", "message": message}}, status_code=status.HTTP_409_CONFLICT
    )


async def wrong_channel_response(request: Request, error: WrongChannel) -> JSONResponse:
    return JSONResponse({"detail": "This chat does not exist."}, status_code=404)


async def _progress(
    booking: BookingService,
    session_id: uuid.UUID,
    state: SessionState,
    context: ChatContext | None,
) -> dict:
    """The booking step and the time left on the held slot. Empty while staff have the chat."""
    if state != SessionState.AI_ACTIVE or context is None:
        return {"step": None, "hold_seconds": None}
    held = context.slot_id and await booking.hold_seconds(context.slot_id, session_id)
    return {"step": context.step, "hold_seconds": held}


@router.post("/messages")
async def send_message(
    body: ChatRequest, tools: Annotated[Tools, Depends(get_tools)], live: LiveSignals
) -> ChatResponse:
    try:
        result = await chat_graph().ainvoke(
            {
                "session_id": body.session_id,
                "channel": Channel.WEB,
                "text": body.text,
                "choice": body.choice,
                "widget_language": body.language,
            },
            context=tools,
        )
    finally:
        # Here, not in get_tools: that would run only after the answer is sent.
        await tools.lock.release()
    if result["session_state"] == SessionState.HUMAN_HANDOFF:
        await live.publish(body.session_id)
    return ChatResponse(
        session_id=body.session_id,
        reply=result.get("reply"),
        language=result["language"],
        state=result["session_state"],
        options=result.get("options", []),
        notice=result.get("notice"),
        card=result.get("card"),
        country=result.get("country"),
        staff_joined=result.get("staff_joined", False),
        **await _progress(
            tools.booking, body.session_id, result["session_state"], result.get("context")
        ),
    )


@router.get("/sessions/{session_id}")
async def get_chat(
    session_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_session)],
    booking: Service,
) -> ChatHistory:
    """The whole chat, so that the widget can show it again after a page refresh."""
    store = ChatStore(db)
    chat = await store.find(session_id)
    if chat is None or chat.channel not in (Channel.WEB, Channel.VOICE):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This chat does not exist.")
    messages = await store.messages(session_id)
    context = ChatContext.model_validate(chat.context)
    return ChatHistory(
        session_id=session_id,
        language=chat.language,
        state=chat.state,
        staff_joined=chat.taken_by is not None,
        messages=[
            HistoryMessage(id=m.id, sender=m.sender, text=m.text, **(m.data or {}))
            for m in messages
        ],
        **await _progress(booking, session_id, chat.state, context),
    )


@router.get("/sessions/{session_id}/events", response_class=EventSourceResponse)
async def chat_events(session_id: uuid.UUID, live: LiveSignals) -> AsyncIterable[ServerSentEvent]:
    """Tells the widget to load the chat again. No database session, because this stays open."""
    async for _ in live.changes(session_id):
        yield ServerSentEvent(raw_data="changed")

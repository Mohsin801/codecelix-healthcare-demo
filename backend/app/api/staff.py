"""The staff dashboard. Everything here needs a login, except the login itself."""

import uuid
from collections.abc import AsyncIterable
from typing import Annotated, Literal

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, StringConstraints
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.chat import LiveSignals
from app.api.pms import Service
from app.db import get_session
from app.models import AlertOutcome
from app.redis_client import get_redis
from app.services.chat_lock import ChatLock
from app.services.chat_store import ChatStore
from app.services.pms import AppointmentInfo, RowId
from app.services.reminders import ReminderOverview, overview
from app.services.staff_auth import SESSION_SECONDS, StaffAuth, TooManyAttempts
from app.services.staff_chats import ChatDetail, ChatList, StaffChats, StaffError
from app.whatsapp.runtime import whatsapp

PREFIX = "/api/v1/staff"
COOKIE = "staff_session"

Token = Annotated[str | None, Cookie(alias=COOKIE)]
SharedRedis = Annotated[Redis, Depends(get_redis)]


class Login(BaseModel):
    name: Annotated[str, StringConstraints(max_length=50)]
    password: Annotated[str, StringConstraints(max_length=200)]


class StaffMember(BaseModel):
    name: str


class Take(BaseModel):
    taken_from: str | None = None  # who has the chat now, to take it over from them


class StaffMessage(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class Finish(BaseModel):
    outcome: Literal[AlertOutcome.RETURNED_TO_AI, AlertOutcome.CLOSED]
    last_alert_id: RowId  # the newest alert on the staff member's screen


async def current_staff(redis: SharedRedis, token: Token = None) -> str:
    name = await StaffAuth(redis).name_of(token)
    if name is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please log in.")
    return name


Staff = Annotated[str, Depends(current_staff)]


def get_staff_chats(
    session: Annotated[AsyncSession, Depends(get_session)], booking: Service
) -> StaffChats:
    return StaffChats(ChatStore(session), booking)


Chats = Annotated[StaffChats, Depends(get_staff_chats)]

login_router = APIRouter(prefix=PREFIX, tags=["staff"])
# The login check is on the router, so a new endpoint cannot forget it.
router = APIRouter(prefix=PREFIX, tags=["staff"], dependencies=[Depends(current_staff)])


async def staff_error_response(request: Request, error: StaffError) -> JSONResponse:
    body = {"code": error.code, "message": error.message, "taken_by": error.taken_by}
    return JSONResponse({"error": body}, status_code=error.status_code)


@login_router.post("/login")
async def log_in(body: Login, response: Response, redis: SharedRedis) -> StaffMember:
    try:
        session = await StaffAuth(redis).log_in(body.name, body.password)
    except TooManyAttempts:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Wait one minute."
        ) from None
    if session is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong name or password.")
    name, token = session
    response.set_cookie(
        COOKIE, token, max_age=SESSION_SECONDS, path=PREFIX, httponly=True, samesite="strict"
    )
    return StaffMember(name=name)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def log_out(
    staff: Staff, chats: Chats, live: LiveSignals, response: Response, token: Token = None
) -> None:
    for session_id in await chats.release_all(staff):
        await live.publish(session_id)
    await StaffAuth(live.redis).log_out(token)
    response.delete_cookie(COOKIE, path=PREFIX)


@router.get("/me")
async def who_am_i(staff: Staff) -> StaffMember:
    return StaffMember(name=staff)


@router.get("/events", response_class=EventSourceResponse)
async def staff_events(live: LiveSignals, token: Token = None) -> AsyncIterable[ServerSentEvent]:
    async for _ in live.changes():
        if not await StaffAuth(live.redis).name_of(token):
            return  # logged out in another tab, or the login has ended
        yield ServerSentEvent(raw_data="changed")


@router.get("/chats")
async def list_chats(chats: Chats) -> ChatList:
    return await chats.overview()


@router.get("/chats/{session_id}")
async def get_chat(session_id: uuid.UUID, chats: Chats) -> ChatDetail:
    return await chats.detail(session_id)


@router.post("/chats/{session_id}/take", status_code=status.HTTP_204_NO_CONTENT)
async def take_chat(
    session_id: uuid.UUID, body: Take, staff: Staff, chats: Chats, live: LiveSignals
) -> None:
    await chats.take(session_id, staff, body.taken_from)
    await live.publish(session_id)


@router.post("/chats/{session_id}/messages", status_code=status.HTTP_204_NO_CONTENT)
async def send_reply(
    session_id: uuid.UUID, body: StaffMessage, staff: Staff, chats: Chats, live: LiveSignals
) -> None:
    await chats.reply(session_id, staff, body.text)
    whatsapp.wake()
    await live.publish(session_id)


@router.post(
    "/chats/{session_id}/messages/{message_id}/send-again", status_code=status.HTTP_204_NO_CONTENT
)
async def send_again(
    session_id: uuid.UUID, message_id: RowId, staff: Staff, chats: Chats, live: LiveSignals
) -> None:
    await chats.send_again(session_id, staff, message_id)
    whatsapp.wake()
    await live.publish(session_id)


@router.post("/chats/{session_id}/finish", status_code=status.HTTP_204_NO_CONTENT)
async def finish_chat(
    session_id: uuid.UUID, body: Finish, staff: Staff, chats: Chats, live: LiveSignals
) -> None:
    lock = ChatLock(live.redis)
    await lock.acquire(session_id, wait_seconds=2)  # a patient message may be on its way in
    try:
        await chats.finish(session_id, staff, body.outcome, body.last_alert_id)
    finally:
        await lock.release()
    whatsapp.wake()
    await live.publish(session_id)


@router.get("/reminders")
async def reminder_status(
    session: Annotated[AsyncSession, Depends(get_session)], redis: SharedRedis
) -> ReminderOverview:
    """What happened to the reminders of each visit, by booking reference."""
    return await overview(session, redis)


@router.get("/appointments")
async def list_appointments(booking: Service) -> list[AppointmentInfo]:
    """Today and later, in the time of each clinic."""
    return await booking.pms.list_appointments()

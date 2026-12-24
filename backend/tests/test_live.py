"""Live signals to open browser windows."""

import asyncio
import uuid

import httpx
import pytest
import uvicorn
from redis.asyncio import Redis

from app.main import app
from app.services import live as live_module
from app.services.live import Live
from tests.chat_helpers import Chat, make_clinic
from tests.staff_helpers import StaffBrowser, set_accounts


async def next_change(changes, seconds: float = 3) -> None:
    async with asyncio.timeout(seconds):
        await anext(changes)


async def test_a_change_reaches_staff_and_only_that_patient(redis):
    live, mine, other = Live(redis), uuid.uuid4(), uuid.uuid4()
    staff, patient = live.changes(), live.changes(mine)
    await next_change(staff)  # each window refreshes once when it connects
    await next_change(patient)

    await live.publish(other)
    await next_change(staff)
    with pytest.raises(TimeoutError):
        await next_change(patient, 0.3)


async def test_a_change_of_this_chat(redis):
    live, mine = Live(redis), uuid.uuid4()
    patient = live.changes(mine)
    await next_change(patient)

    await live.publish(mine)

    await next_change(patient)
    await patient.aclose()


async def test_refreshes_by_itself_when_a_signal_is_lost(redis, monkeypatch):
    monkeypatch.setattr(live_module, "REFRESH_SECONDS", 0.2)
    staff = Live(redis).changes()
    await next_change(staff)
    await next_change(staff)
    await staff.aclose()


async def test_an_emergency_is_saved_when_the_signal_fails(client, llm, session, monkeypatch):
    async def fail(*args):
        raise ConnectionError("redis is down")

    session.add_all(make_clinic())
    await session.flush()
    set_accounts(monkeypatch)
    sara = StaffBrowser()
    await sara.log_in("Sara")
    monkeypatch.setattr(Redis, "publish", fail)

    answer = await Chat(client).say("I have chest pain")

    assert "I have alerted our staff" in answer["reply"]
    assert (await sara.chats())["open"][0]["emergency"]


@pytest.fixture
async def server(client):
    """A real server, because the test client cannot read a stream that stays open."""
    config = uvicorn.Config(
        app, port=0, lifespan="off", log_level="warning", timeout_graceful_shutdown=1
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    while not server.started:  # noqa: ASYNC110 (uvicorn has no event for this)
        await asyncio.sleep(0.02)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    await task


async def test_both_event_streams_over_http(server, redis, monkeypatch):
    set_accounts(monkeypatch)
    session_id = uuid.uuid4()
    sara = StaffBrowser()
    await sara.log_in("Sara")
    cookies = dict(sara.http.cookies)

    async def changed(lines) -> None:
        async with asyncio.timeout(3):
            async for line in lines:
                if line == "data: changed":
                    return
        raise AssertionError("the stream has ended")

    async with httpx.AsyncClient(base_url=f"{server}/api/v1") as http:
        async with (
            http.stream("GET", "/staff/events", cookies=cookies) as staff,
            http.stream("GET", f"/chat/sessions/{session_id}/events") as patient,
        ):
            assert staff.headers["content-type"].startswith("text/event-stream")
            streams = [staff.aiter_lines(), patient.aiter_lines()]
            for lines in streams:
                await changed(lines)
            await Live(redis).publish(session_id)
            for lines in streams:
                await changed(lines)

            # After a logout the open stream ends as well.
            await sara.http.post("/logout")
            await Live(redis).publish(session_id)
            with pytest.raises(AssertionError):
                await changed(streams[0])

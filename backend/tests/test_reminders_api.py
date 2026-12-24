"""The endpoint for n8n, its secret, the exported workflow and what the dashboard shows."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select, update

from app.api.reminders import PATH
from app.api.whatsapp import webhook_app
from app.config import ROOT, settings
from app.models import Appointment, ChatSession, Slot
from app.services import reminders
from app.services.reminders import LAST_RUN_KEY, overview
from app.whatsapp.client import SendError
from app.whatsapp.runtime import whatsapp
from tests.staff_helpers import StaffBrowser, set_accounts

SECRET = "made-up-secret"


@pytest.fixture
def n8n(client, phone, monkeypatch):
    monkeypatch.setattr(settings, "reminder_secret", SecretStr(SECRET))
    monkeypatch.setattr(whatsapp, "outbox", phone.outbox)
    return client


def header(secret: str = SECRET) -> dict:
    return {"X-Reminder-Secret": secret}


async def test_the_secret_is_needed(n8n, redis, monkeypatch):
    assert (await n8n.post(PATH, headers=header())).status_code == 200
    await redis.delete(LAST_RUN_KEY)
    for headers in ({}, header(""), header("wrong"), header(SECRET + "x")):
        assert (await n8n.post(PATH, headers=headers)).status_code == 403
    monkeypatch.setattr(settings, "reminder_secret", SecretStr(""))  # not set in .env
    for headers in ({}, header("")):
        assert (await n8n.post(PATH, headers=headers)).status_code == 403
    assert not await redis.exists(LAST_RUN_KEY)


async def test_the_answer_has_only_numbers(n8n, phone, session, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)
    await phone.book()
    booked = datetime.now(UTC) - timedelta(seconds=70)
    await session.execute(update(Appointment).values(time_set_at=booked))
    answer = await n8n.post(PATH, headers=header())
    assert answer.json() == {"queued": 1, "skipped": 0, "waiting": 0, "failed": 0}


async def test_nothing_is_claimed_while_whatsapp_is_off(n8n, monkeypatch, redis):
    monkeypatch.setattr(whatsapp, "outbox", None)
    assert (await n8n.post(PATH, headers=header())).status_code == 503
    assert not await redis.exists(LAST_RUN_KEY)


async def test_the_public_port_does_not_have_it(n8n):
    transport = httpx.ASGITransport(app=webhook_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as public:
        assert (await public.post(PATH, headers=header())).status_code == 404


def test_the_exported_workflow_calls_this_endpoint_and_has_no_secret():
    text = (ROOT / "n8n" / "reminders.json").read_text(encoding="utf-8")
    nodes = {node["name"]: node for node in json.loads(text)["nodes"]}
    call = nodes["Send due reminders"]
    assert call["parameters"]["url"] == f"http://host.docker.internal:8010{PATH}"
    assert call["parameters"]["method"] == "POST"
    assert set(call["credentials"]["httpHeaderAuth"]) == {"id", "name"}
    assert "headerParameters" not in text and "Reminder-Secret" not in text
    env = ROOT / ".env"
    lines = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
    for line in lines:
        name, _, value = line.partition("=")
        if any(word in name for word in ("SECRET", "PASSWORD", "TOKEN", "KEY")) and value:
            assert value.strip() not in text, name


# The dashboard


async def lines(phone, session, redis, **later) -> list[tuple]:
    phone.later = timedelta(**later)
    found = await overview(session, redis, phone.clock)
    [visit] = found.appointments.values()
    return [(item.kind, item.status, item.reason) for item in visit]


async def test_the_dashboard_follows_a_reminder(phone, session, redis, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)
    await phone.book()
    assert await lines(phone, session, redis) == [("24h", "planned", None), ("2h", "planned", None)]
    assert (await lines(phone, session, redis, seconds=70))[0] == ("24h", "waiting", None)
    await phone.remind(seconds=70)
    assert (await lines(phone, session, redis, seconds=75))[0] == ("24h", "sent", None)
    phone.meta.errors = [SendError("131026")]
    await phone.remind(seconds=130)
    assert (await lines(phone, session, redis, seconds=130))[1] == ("2h", "failed", "131026")


async def test_the_dashboard_says_why_nothing_was_sent(phone, session, redis):
    await phone.book()
    start = datetime.now(UTC) + timedelta(hours=72)
    slot_id = await session.scalar(select(Appointment.slot_id))
    await session.execute(
        update(Slot)
        .where(Slot.id == slot_id)
        .values(start_at=start, end_at=start + timedelta(minutes=30))
    )
    await phone.remind(hours=48.1)
    assert await lines(phone, session, redis, hours=71) == [
        ("24h", "skipped", "window_closed"),
        ("2h", "waiting", None),
    ]
    assert (await lines(phone, session, redis, hours=72.1))[1] == ("2h", "missed", None)


async def test_the_staff_endpoint(client, phone, session, redis, monkeypatch):
    set_accounts(monkeypatch)
    sara = StaffBrowser()
    await sara.log_in("Sara")
    await phone.book()
    answer = (await sara.http.get("/reminders")).json()
    reference = await session.scalar(select(Appointment.booking_reference))
    assert answer["demo_mode"] is False and answer["n8n_is_running"] is False
    assert [item["kind"] for item in answer["appointments"][reference]][-1] == "2h"
    await phone.remind()
    assert (await sara.http.get("/reminders")).json()["n8n_is_running"] is True
    # A booking of the website is not in the list at all.
    await session.execute(update(ChatSession).values(external_id=None))
    assert (await sara.http.get("/reminders")).json()["appointments"] == {}


def test_n8n_is_called_quiet_only_after_several_missed_calls():
    assert reminders.N8N_IS_QUIET_SECONDS >= 5 * 30

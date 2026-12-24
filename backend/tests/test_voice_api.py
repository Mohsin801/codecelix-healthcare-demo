"""Our assistants at a fake Vapi, and what the website may know about calls."""

import json
import uuid

import httpx
import pytest
from pydantic import SecretStr

from app.api import voice
from app.api.voice import CONFIG_PATH
from app.config import settings
from app.models import Appointment
from app.services.slot_lock import SlotLock
from app.services.tunnel_check import DOWN_KEY
from app.voice import vapi
from app.voice.vapi import Vapi, VapiProblem, connect
from tests.test_voice_call import TO_THE_TIME, count

URL = "https://made-up.trycloudflare.com"


class FakeVapi(httpx.MockTransport):
    """Keeps assistants like Vapi does. Riley is there, and must stay as it is."""

    def __init__(self) -> None:
        super().__init__(self._answer)
        self.riley = {"id": "riley", "name": "Riley", "createdAt": "2026-01-01"}
        self.assistants = {"riley": dict(self.riley)}
        self.changed: list[str] = []
        self.lost: str | None = None  # a setting that is not saved
        self.status: int | None = None

    def _answer(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer made-up-private"
        if self.status:
            secret = settings.vapi_webhook_secret.get_secret_value()
            return httpx.Response(self.status, json={"message": [f"apiKey {secret} is wrong"]})
        assistant_id = request.url.path.removeprefix("/assistant").strip("/")
        if request.method == "GET":
            found = self.assistants[assistant_id] if assistant_id else [*self.assistants.values()]
            return httpx.Response(200, json=found)
        body = json.loads(request.content)
        body.pop(self.lost, None)
        assistant_id = assistant_id or f"new-{len(self.assistants)}"
        self.changed.append(assistant_id)
        saved = self.assistants.setdefault(assistant_id, {"id": assistant_id, "createdAt": "2026"})
        saved |= body | {"addedByVapi": 1}
        return httpx.Response(200, json=saved)


@pytest.fixture
def fake(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "vapi_private_key", SecretStr("made-up-private"))
    monkeypatch.setattr(settings, "vapi_webhook_secret", SecretStr("made-up-webhook"))
    monkeypatch.setattr(vapi, "VOICE_FILE", tmp_path / "voice.json")
    monkeypatch.setattr(voice, "VOICE_FILE", tmp_path / "voice.json")
    return FakeVapi()


def test_two_assistants_are_made_once_and_then_updated(fake):
    connect(URL, fake)
    ids = json.loads(vapi.VOICE_FILE.read_text())["assistants"]
    assert set(ids) == {"en", "ar"} and len(fake.assistants) == 3
    connect("https://other.trycloudflare.com", fake)
    assert len(fake.assistants) == 3
    for assistant_id in ids.values():
        saved = fake.assistants[assistant_id]
        assert saved["model"]["url"] == "https://other.trycloudflare.com/webhooks/vapi"
    assert fake.assistants["riley"] == fake.riley and "riley" not in fake.changed


def test_calls_are_short_and_nothing_is_kept_at_vapi(fake):
    connect(URL, fake)
    for saved in (a for a in fake.assistants.values() if a["id"] != "riley"):
        assert saved["maxDurationSeconds"] == 240 and saved["silenceTimeoutSeconds"] == 20
        plan = saved["artifactPlan"]
        assert not any((plan["recordingEnabled"], plan["loggingEnabled"], plan["pcapEnabled"]))
        assert plan["transcriptPlan"] == {"enabled": False}
        assert saved["serverMessages"] == []


@pytest.mark.parametrize("lost", ["maxDurationSeconds", "artifactPlan", "model"])
def test_a_setting_that_was_not_saved_keeps_voice_off(fake, lost):
    connect(URL, fake)
    fake.assistants = {"riley": fake.riley}
    fake.lost = lost
    with pytest.raises(VapiProblem, match=lost):
        connect(URL, fake)
    assert not vapi.VOICE_FILE.exists()


@pytest.mark.parametrize("status", [400, 401, 500])
def test_a_problem_never_shows_a_key(fake, status):
    fake.status = status
    with pytest.raises(VapiProblem) as problem:
        Vapi(fake).update_assistants(URL)
    assert "made-up" not in str(problem.value)


# The website


async def test_the_browser_gets_only_the_public_key(fake, client, redis, monkeypatch):
    connect(URL, fake)
    assert (await client.get(CONFIG_PATH)).json()["available"] is False  # no public key
    monkeypatch.setattr(settings, "vapi_public_key", "made-up-public")
    answer = await client.get(CONFIG_PATH)
    assert answer.json()["available"] and answer.json()["public_key"] == "made-up-public"
    assert "made-up-private" not in answer.text and "made-up-webhook" not in answer.text
    await redis.set(DOWN_KEY, "1")
    assert (await client.get(CONFIG_PATH)).json()["available"] is False
    await redis.delete(DOWN_KEY)
    vapi.VOICE_FILE.unlink()
    assert (await client.get(CONFIG_PATH)).json()["available"] is False


async def test_hanging_up_frees_the_time(caller, client, redis, session):
    await caller.say_all(*TO_THE_TIME, "half past ten")
    slot_id = (await caller.chat()).context["slot_id"]
    assert await SlotLock(redis).owner(slot_id) == uuid.UUID(caller.call_id)
    url = f"/api/v1/voice/calls/{caller.call_id}/end"
    for _ in range(2):
        assert (await client.post(url)).status_code == 204
    assert await SlotLock(redis).owner(slot_id) is None
    assert (await caller.chat()).context["slot_id"] is None
    assert await count(session, Appointment) == 0


async def test_an_unknown_call_can_end_too(client):
    assert (await client.post(f"/api/v1/voice/calls/{uuid.uuid4()}/end")).status_code == 204

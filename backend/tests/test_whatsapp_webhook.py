import json
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import SecretStr

from app.api import vapi
from app.api.whatsapp import PATH, signature_of, webhook_app
from app.config import settings
from app.demo import PRIVATE_PATHS
from app.whatsapp.runtime import whatsapp

SECRET = "made-up-app-secret"
VERIFY = "made-up-verify-token"


@pytest.fixture
async def outside(monkeypatch):
    """A client that sees what the tunnel sees: port 8011."""
    monkeypatch.setattr(settings, "whatsapp_app_secret", SecretStr(SECRET))
    monkeypatch.setattr(settings, "whatsapp_verify_token", SecretStr(VERIFY))
    transport = httpx.ASGITransport(app=webhook_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


def question(token: str, mode: str = "subscribe") -> dict:
    return {"hub.mode": mode, "hub.verify_token": token, "hub.challenge": "987"}


async def test_meta_can_verify_the_address(outside):
    answer = await outside.get(PATH, params=question(VERIFY))
    assert (answer.status_code, answer.text) == (200, "987")


@pytest.mark.parametrize(
    "query", [question("wrong"), question(""), question("توكن"), question(VERIFY, "other"), {}]
)
async def test_wrong_verification_is_refused(outside, query):
    assert (await outside.get(PATH, params=query)).status_code == 403


async def test_signed_body_is_accepted(outside, monkeypatch):
    monkeypatch.setattr(whatsapp, "inbox", AsyncMock())
    # The signature covers the exact bytes, so odd spacing and Arabic must survive.
    body = '{"entry" :  [], "note":"مرحبا"}'.encode()
    answer = await outside.post(
        PATH, content=body, headers={"X-Hub-Signature-256": signature_of(body, SECRET)}
    )
    assert answer.status_code == 200


async def test_wrong_signatures_are_refused(outside):
    body = json.dumps({"entry": []}).encode()
    good = signature_of(body, SECRET)
    for given in (
        *("", "sha256=", good.removeprefix("sha256="), good[:-1], signature_of(body, "other")),
        signature_of(body + b" ", SECRET),
    ):
        answer = await outside.post(PATH, content=body, headers={"X-Hub-Signature-256": given})
        assert answer.status_code == 403, given
    assert (await outside.post(PATH, content=body)).status_code == 403


async def test_nothing_is_accepted_without_secrets_in_env(outside, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_app_secret", SecretStr(""))
    monkeypatch.setattr(settings, "whatsapp_verify_token", SecretStr(""))
    signed = {"X-Hub-Signature-256": signature_of(b"{}", "")}
    assert (await outside.post(PATH, content=b"{}", headers=signed)).status_code == 403
    assert (await outside.get(PATH, params=question(""))).status_code == 403


async def test_a_huge_body_is_refused(outside, monkeypatch):
    monkeypatch.setattr("app.api.whatsapp.MAX_BODY", 100)
    assert (await outside.post(PATH, content=b"x" * 101)).status_code == 413


async def test_the_public_port_has_nothing_else(outside):
    assert [route.path for route in webhook_app.routes] == [PATH, PATH, vapi.PATH]
    for path in PRIVATE_PATHS:
        url = httpx.URL("http://test").copy_with(raw_path=path.encode())
        assert (await outside.get(url)).status_code == 404, path
    assert (await outside.put(PATH)).status_code == 405


async def test_a_message_reaches_the_inbox_and_the_log_hides_it(outside, monkeypatch, caplog):
    received = []

    class FakeInbox:
        async def receive(self, incoming):
            received.append(incoming)

    monkeypatch.setattr(whatsapp, "inbox", FakeInbox())
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "111")
    message = {"id": "wamid.1", "from": "971500000067", "timestamp": "1700000000", "type": "text"}
    value = {"messages": [message | {"text": {"body": "I have a secret"}}]}
    ours = value | {"metadata": {"phone_number_id": "111"}}
    other = value | {"metadata": {"phone_number_id": "222"}}
    body = json.dumps({"entry": [{"changes": [{"value": ours}, {"value": other}]}]}).encode()
    signed = {"X-Hub-Signature-256": signature_of(body, SECRET)}
    assert (await outside.post(PATH, content=body, headers=signed)).status_code == 200
    [incoming] = received
    assert [m.text for m in incoming.messages] == ["I have a secret"]
    assert "text from +971*****67" in caplog.text
    assert "secret" not in caplog.text and "971500000067" not in caplog.text


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"entry": [{"changes": [5]}]}'])
async def test_a_signed_body_of_unknown_form_is_not_repeated(outside, monkeypatch, body):
    monkeypatch.setattr(whatsapp, "inbox", AsyncMock())
    signed = {"X-Hub-Signature-256": signature_of(body, SECRET)}
    assert (await outside.post(PATH, content=body, headers=signed)).status_code == 200


async def test_meta_tries_again_later_while_whatsapp_is_not_ready(outside):
    signed = {"X-Hub-Signature-256": signature_of(b"{}", SECRET)}
    assert (await outside.post(PATH, content=b"{}", headers=signed)).status_code == 503


async def test_every_answer_is_logged_without_the_address(outside, caplog):
    await outside.get(PATH, params=question(VERIFY))
    await outside.post(PATH, content=b"{}", headers={"cf-ray": "x"})
    assert "GET through ngrok: 200 in" in caplog.text
    assert "POST through Cloudflare: 403 in" in caplog.text
    assert VERIFY not in caplog.text

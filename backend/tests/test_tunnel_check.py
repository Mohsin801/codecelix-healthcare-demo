"""The dashboard warns when the public WhatsApp address has stopped."""

import logging

import httpx
import pytest

from app.api.whatsapp import CHECK_HEADER, PATH, webhook_app
from app.services import tunnel_check
from tests.staff_helpers import StaffBrowser, set_accounts

ADDRESS = "https://made-up.trycloudflare.com"


@pytest.fixture
async def tunnel(monkeypatch, tmp_path, redis):
    """Set what the public address answers, one status (or None: no connection) per question."""
    monkeypatch.setattr(tunnel_check, "ADDRESS_FILE", tmp_path / "public-address.txt")
    monkeypatch.setattr(tunnel_check, "AGAIN_SECONDS", 0)
    tunnel_check.ADDRESS_FILE.write_text(ADDRESS)
    asked = []

    async def look(*answers: int | None) -> list[str]:
        left = list(answers)
        asked.clear()

        def answer(request: httpx.Request) -> httpx.Response:
            asked.append(str(request.url))
            status = left.pop(0)
            if status is None:
                raise httpx.ConnectError("no internet")
            return httpx.Response(status)

        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
            await tunnel_check.check(redis, client)
        return asked

    return look


async def test_the_dashboard_warns_until_it_works_again(client, monkeypatch, tunnel):
    set_accounts(monkeypatch)
    sara = StaffBrowser()
    await sara.log_in("Sara")
    assert await tunnel(403) == [ADDRESS + PATH]
    assert (await sara.chats())["tunnel_down"] is False
    await tunnel(530, 530)  # what Cloudflare says when the tunnel has stopped
    assert (await sara.chats())["tunnel_down"] is True
    await tunnel(403)
    assert (await sara.chats())["tunnel_down"] is False


@pytest.mark.parametrize("answers", [(None, None), (404, 404), (502, None)])
async def test_every_other_answer_is_a_problem(tunnel, redis, answers):
    await tunnel(*answers)
    assert await redis.exists(tunnel_check.DOWN_KEY)


async def test_one_lost_request_is_no_warning(tunnel, redis):
    assert len(await tunnel(None, 403)) == 2
    assert not await redis.exists(tunnel_check.DOWN_KEY)


async def test_after_stop_demo_nothing_is_asked_and_the_warning_ends(tunnel, redis):
    await tunnel(530, 530)
    tunnel_check.ADDRESS_FILE.unlink()
    assert await tunnel() == []
    assert not await redis.exists(tunnel_check.DOWN_KEY)


async def test_the_real_webhook_gives_the_expected_answer_without_filling_the_log(caplog):
    transport = httpx.ASGITransport(app=webhook_app)
    with caplog.at_level(logging.WARNING, logger="app.api.whatsapp"):
        async with httpx.AsyncClient(transport=transport, base_url=ADDRESS) as client:
            assert await tunnel_check._answers(client, ADDRESS)
            assert caplog.records == []
            await client.post(PATH, headers={CHECK_HEADER: "1"})
            await client.get(PATH)
    assert sum("through" in record.message for record in caplog.records) == 2

"""Staff members for tests. The passwords are random, so none is written in the code."""

import secrets

import httpx
from pydantic import SecretStr

from app.api.staff import PREFIX
from app.config import settings
from app.main import app

PASSWORDS = {"Sara": secrets.token_urlsafe(12), "Omar": secrets.token_urlsafe(12)}


def set_accounts(monkeypatch) -> None:
    accounts = ",".join(f"{name.lower()}:{password}" for name, password in PASSWORDS.items())
    monkeypatch.setattr(settings, "staff_accounts", SecretStr(accounts))


class StaffBrowser:
    """One staff member with their own login cookie."""

    def __init__(self) -> None:
        transport = httpx.ASGITransport(app=app)
        self.http = httpx.AsyncClient(transport=transport, base_url="http://test" + PREFIX)

    async def log_in(self, name: str, password: str | None = None) -> httpx.Response:
        body = {"name": name, "password": password or PASSWORDS[name]}
        return await self.http.post("/login", json=body)

    async def chats(self) -> dict:
        response = await self.http.get("/chats")
        assert response.status_code == 200, response.text
        return response.json()

    async def detail(self, chat) -> dict:
        response = await self.http.get(f"/chats/{chat.session_id}")
        assert response.status_code == 200, response.text
        return response.json()

    async def take(self, chat, taken_from: str | None = None) -> httpx.Response:
        return await self.http.post(
            f"/chats/{chat.session_id}/take", json={"taken_from": taken_from}
        )

    async def reply(self, chat, text: str) -> httpx.Response:
        return await self.http.post(f"/chats/{chat.session_id}/messages", json={"text": text})

    async def finish(self, chat, outcome: str, last_alert_id: int | None = None) -> httpx.Response:
        if last_alert_id is None:
            last_alert_id = (await self.detail(chat))["last_alert_id"]
        return await self.http.post(
            f"/chats/{chat.session_id}/finish",
            json={"outcome": outcome, "last_alert_id": last_alert_id},
        )


def error_code(response: httpx.Response) -> str:
    return response.json()["error"]["code"]

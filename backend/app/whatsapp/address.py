"""Tells Meta where our webhook is today, through the official API.

The Callback URL of the app itself can only be changed in Meta's dashboard. But one phone number can
have its own address (`webhook_configuration`), and that one wins. So only our test number changes.
Before that we make sure that the token belongs to our app and the number to our test account. The
subscribed fields are not part of the request. We check that "messages" is among them.

https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/override
"""

import time
from collections.abc import Callable

import httpx

from app.api.whatsapp import PATH
from app.config import settings

APP_NAME = "CodeCelix Clinic Demo"
WAIT_FOR_META_SECONDS = 15


class MetaProblem(Exception):
    """Why the address was not set. Never holds a token."""


class MetaAddress:
    def __init__(self) -> None:
        self.number = settings.whatsapp_phone_number_id
        self.account = settings.whatsapp_business_account_id
        self.token = settings.whatsapp_access_token.get_secret_value()
        if not (self.number and self.account and self.token):
            raise MetaProblem("a WHATSAPP_ value is missing in .env")

    def _ask(self, method: str, path: str, token: str | None = None, **more) -> dict:
        try:
            answer = httpx.request(
                method,
                f"{settings.whatsapp_api_url}/{path}",
                headers={"Authorization": f"Bearer {token or self.token}"},
                timeout=30,  # Meta calls our webhook before it answers
                **more,
            )
            data = answer.json()
        except (httpx.HTTPError, ValueError) as error:
            raise MetaProblem("Meta cannot be reached") from error
        if not answer.is_success:
            code = data.get("error", {}).get("code")
            if code == 190:
                raise MetaProblem("the WhatsApp token has expired. Put a new one in .env")
            raise MetaProblem(f"Meta refused it (error {code})")
        return data

    def check_owner(self) -> None:
        """Only our own app and our test number. Other apps stay untouched."""
        app = self._ask("GET", "app", params={"fields": "id,name"})
        if app.get("name") != APP_NAME:
            raise MetaProblem(f'the token does not belong to the app "{APP_NAME}"')
        numbers = self._ask("GET", f"{self.account}/phone_numbers", params={"fields": "id"})
        if self.number not in [number.get("id") for number in numbers.get("data", [])]:
            raise MetaProblem("the phone number does not belong to our test account")
        self._check_subscription(app["id"])

    def _check_subscription(self, app_id: str) -> None:
        """ "messages" must be subscribed, and our app must listen to the test account."""
        app_token = f"{app_id}|{settings.whatsapp_app_secret.get_secret_value()}"
        found = self._ask("GET", f"{app_id}/subscriptions", token=app_token).get("data", [])
        fields = [
            field.get("name")
            for item in found
            if item.get("object") == "whatsapp_business_account" and item.get("active")
            for field in item.get("fields", [])
        ]
        if "messages" not in fields:
            raise MetaProblem('"messages" is not subscribed in the app. Subscribe it in Meta')
        apps = self._ask("GET", f"{self.account}/subscribed_apps").get("data", [])
        if app_id not in [a.get("whatsapp_business_api_data", {}).get("id") for a in apps]:
            raise MetaProblem("our app is not subscribed to the test account")

    def _save(self, url: str) -> None:
        token = settings.whatsapp_verify_token.get_secret_value()
        change = {"override_callback_uri": url} | ({"verify_token": token} if url else {})
        self._ask("POST", self.number, json={"webhook_configuration": change})

    def _saved(self) -> str:
        found = self._ask("GET", self.number, params={"fields": "webhook_configuration"})
        return found.get("webhook_configuration", {}).get("phone_number") or ""

    def set(self, public_url: str, times_verified: Callable[[], int]) -> None:
        """`times_verified` tells how often our server has answered Meta's verification."""
        self.check_owner()
        url, before = public_url + PATH, times_verified()
        self._save(url)
        if self._saved() != url:
            raise MetaProblem("Meta did not keep the new address")
        deadline = time.monotonic() + WAIT_FOR_META_SECONDS
        while times_verified() <= before:
            if time.monotonic() > deadline:
                raise MetaProblem("Meta did not verify the new address")
            time.sleep(0.5)
        self.check_owner()  # and "messages" is still subscribed

    def remove(self) -> None:
        """Back to the address in the dashboard, so that the manual way works again."""
        self.check_owner()
        if self._saved():
            self._save("")

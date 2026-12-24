"""Sends messages through Meta's WhatsApp Cloud API.

Errors: https://developers.facebook.com/documentation/business-messaging/whatsapp/support/error-codes
"""

import logging
from typing import Protocol

import httpx

logger = logging.getLogger(__name__)
TIMEOUT_SECONDS = 15

# Codes for problems that have no number from Meta. The dashboard explains each of them.
WINDOW_CLOSED = "131047"  # Meta's own code, also used when we notice it first
TOKEN_EXPIRED = "190"
NO_CONNECTION = "no_connection"
NO_ANSWER = "no_answer"
OUTDATED = "outdated"  # a reminder for a visit that was cancelled, moved or has started

# Unknown error, service down, too fast for everybody, too fast for this person.
TRY_AGAIN = {"1", "2", "4", "80007", "130429", "131000", "131016", "131056"}
# Nothing can be sent until somebody fixes the settings: token, permission, blocked account.
BROKEN_SETUP = {TOKEN_EXPIRED, "0", "3", "10", "200", "368", "131031", "131042"}


class SendError(Exception):
    """`code` is Meta's error number, or one of the words above."""

    def __init__(self, code: str, try_again: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.try_again = try_again


class WhatsAppSender(Protocol):
    """Tests use a fake with the same two methods."""

    async def send(self, payload: dict) -> None:
        """Send one message, or raise SendError."""

    async def show_typing(self, message_id: str) -> None:
        """Mark a message as read and show "typing". It may fail silently."""


class WhatsAppClient:
    def __init__(self, api_url: str, phone_number_id: str, token: str) -> None:
        self._url = f"{api_url}/{phone_number_id}/messages"
        # In a header, never in the address, so it cannot end up in a log.
        headers = {"Authorization": f"Bearer {token}"}
        self._http = httpx.AsyncClient(headers=headers, timeout=TIMEOUT_SECONDS)

    async def send(self, payload: dict) -> None:
        try:
            answer = await self._http.post(self._url, json=payload)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as error:
            raise SendError(NO_CONNECTION, try_again=True) from error
        except httpx.HTTPError as error:
            # Meta may have the message. Sending it again could show it twice.
            raise SendError(NO_ANSWER) from error
        if answer.is_success:
            return
        try:
            code = str(answer.json()["error"]["code"])
        except (ValueError, KeyError, TypeError):
            code = f"http_{answer.status_code}"
        raise SendError(code, try_again=code in TRY_AGAIN or code.startswith("http_5"))

    async def show_typing(self, message_id: str) -> None:
        payload = {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": message_id,
            "typing_indicator": {"type": "text"},
        }
        try:
            await self.send(payload)
        except SendError as error:
            logger.info("Typing was not shown: %s", error.code)

    async def close(self) -> None:
        await self._http.aclose()

"""The WhatsApp webhook. Only this and the voice path (vapi.py) can be reached from the internet.

They are a separate small app on its own port (see app/serve.py). The website, the dashboard and the
other APIs do not exist on that port, so a wrong tunnel setting cannot publish them.
"""

import hashlib
import hmac
import logging
from datetime import UTC, datetime
from time import monotonic

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.responses import PlainTextResponse

from app.config import settings
from app.services.redact import mask_phone
from app.services.secrets import same_secret
from app.whatsapp.incoming import Incoming, read
from app.whatsapp.runtime import whatsapp

logger = logging.getLogger(__name__)
PATH = "/webhooks/whatsapp"
CHECK_HEADER = "x-tunnel-check"  # our own question, see app/services/tunnel_check.py
VERIFIED = "Meta has verified the WhatsApp webhook"  # start-demo looks for this in the log
MAX_BODY = 3 * 1024 * 1024  # Meta's limit
LATE_SECONDS = 20  # a normal message is here within 2 or 3

webhook_app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)


class AnswerLog:
    """Logs how every request was answered, so that a delay can be traced to the right side.

    Not the address, because the verify token is part of it when Meta checks the webhook.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        start, answer = monotonic(), "no answer"

        async def send_and_remember(message) -> None:
            nonlocal answer
            if message["type"] == "http.response.start":
                answer = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_and_remember)
        finally:
            names = {name for name, _ in scope["headers"]}
            tunnel = "Cloudflare" if b"cf-ray" in names else "ngrok"
            ms = (monotonic() - start) * 1000
            # Our own check comes twice a minute and would hide everything else.
            if not (CHECK_HEADER.encode() in names and answer == 403 and scope["method"] == "GET"):
                logger.warning("%s through %s: %s in %.0f ms", scope["method"], tunnel, answer, ms)


webhook_app.add_middleware(AnswerLog)


def signature_of(body: bytes, app_secret: str) -> str:
    return "sha256=" + hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()


async def _signed_body(request: Request) -> bytes:
    """Return the body if Meta signed it. Nothing in it is read before that."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            logger.error("Refused a WhatsApp webhook that is too big")
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE)
    secret = settings.whatsapp_app_secret.get_secret_value()
    given = request.headers.get("x-hub-signature-256", "")
    if not secret or not same_secret(given, signature_of(bytes(body), secret)):
        logger.warning("Refused a WhatsApp webhook with a wrong signature")
        raise HTTPException(status.HTTP_403_FORBIDDEN)
    return bytes(body)


def describe(incoming: Incoming) -> str:
    """What arrived, for the log: kinds, times and masked numbers, never the text of a message."""
    found = []
    for message in incoming.messages:
        seconds = round((datetime.now(UTC) - message.sent_at).total_seconds())
        late = "LATE, " if seconds > LATE_SECONDS else ""
        found.append(
            f"{message.kind} from {mask_phone(message.phone)} ({late}sent {seconds} s ago)"
        )
    for item in incoming.updates:
        at = f" at {item.at:%H:%M:%S}" if item.at else ""
        found.append(f"message {item.message_id} {item.delivery}{at}")
    return ", ".join(found) or "nothing for us"


@webhook_app.get(PATH)
async def verify(request: Request) -> PlainTextResponse:
    """Meta calls this once, when the address is saved in the app settings."""
    query = request.query_params
    expected = settings.whatsapp_verify_token.get_secret_value()
    if query.get("hub.mode") != "subscribe" or not same_secret(
        query.get("hub.verify_token", ""), expected
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN)
    if CHECK_HEADER not in request.headers:  # start-demo asks the same question before Meta does
        logger.warning(VERIFIED)
    return PlainTextResponse(query.get("hub.challenge", ""))


@webhook_app.post(PATH)
async def receive(request: Request) -> PlainTextResponse:
    """Meta sends the same message again after any other answer than 200."""
    body = await _signed_body(request)
    if whatsapp.inbox is None:
        logger.error("A WhatsApp webhook came while WhatsApp was not ready. Meta sends it again")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE)
    try:
        incoming = read(body, settings.whatsapp_phone_number_id)
    except (ValueError, TypeError, AttributeError, KeyError):
        # Sending it again would not help. No details, because they could hold patient text.
        logger.error("A WhatsApp webhook had an unknown form and was skipped")
        return PlainTextResponse("ok")
    logger.warning("WhatsApp webhook: %s", describe(incoming))
    await whatsapp.inbox.receive(incoming)
    return PlainTextResponse("ok")

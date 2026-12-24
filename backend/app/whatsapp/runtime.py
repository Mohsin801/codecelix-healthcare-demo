"""The WhatsApp parts of the running server. Without the values in .env they stay off."""

import asyncio
import logging
from contextlib import suppress

from app.api import chat
from app.config import settings
from app.db import SessionLocal
from app.redis_client import redis_client
from app.whatsapp.client import WhatsAppClient
from app.whatsapp.inbox import Inbox
from app.whatsapp.outbox import Outbox

logger = logging.getLogger(__name__)


class Runtime:
    """`inbox` and `outbox` are empty until the server starts, and in tests."""

    inbox: Inbox | None = None
    outbox: Outbox | None = None
    _client: WhatsAppClient | None = None
    _sending: asyncio.Task | None = None

    async def start(self) -> None:
        token = settings.whatsapp_access_token.get_secret_value()
        if not token or not settings.whatsapp_phone_number_id:
            logger.warning("WhatsApp is off: WHATSAPP_ACCESS_TOKEN or the number id is not set")
            return
        self._client = WhatsAppClient(
            settings.whatsapp_api_url, settings.whatsapp_phone_number_id, token
        )
        self.outbox = Outbox(SessionLocal, redis_client, self._client)
        faq = chat.get_faq_search(redis_client)
        self.inbox = Inbox(SessionLocal, redis_client, faq, chat.get_llm(), self.outbox)
        try:
            await self.inbox.recover()
        except Exception:
            logger.exception("Old WhatsApp messages could not be checked")
        self._sending = asyncio.create_task(self.outbox.run())

    def wake(self) -> None:
        """Send new messages now, instead of a few seconds later."""
        if self.outbox:
            self.outbox.wake()

    async def stop(self) -> None:
        if not self._client:
            return
        self._sending.cancel()
        with suppress(asyncio.CancelledError):
            await self._sending
        await self.outbox.stop()
        await self._client.close()
        self.inbox = self.outbox = self._client = None


whatsapp = Runtime()

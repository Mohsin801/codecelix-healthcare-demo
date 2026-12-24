"""Tells open browser windows that a chat has changed.

A signal only says "something changed". The browser then reads the chat through the API, so no
patient text goes through here, and a lost signal is repaired by the next refresh.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator

from redis.asyncio import Redis

logger = logging.getLogger(__name__)

REFRESH_SECONDS = 15
PUBLISH_TIMEOUT_SECONDS = 1


class Live:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis
        # Redis sends signals to every database number, so tests need another name than the demo.
        self.channel = f"chat_changed:{redis.connection_pool.connection_kwargs.get('db', 0)}"

    async def publish(self, session_id: uuid.UUID) -> None:
        """Never fails: the chat is already saved, and the next refresh will show it."""
        try:
            async with asyncio.timeout(PUBLISH_TIMEOUT_SECONDS):
                await self.redis.publish(self.channel, str(session_id))
        except Exception:
            logger.exception("The live signal was not sent")

    async def changes(self, session_id: uuid.UUID | None = None) -> AsyncIterator[None]:
        """Yield now, after every change of this chat (or any chat), and every 15 seconds."""
        clock = asyncio.get_running_loop().time
        async with self.redis.pubsub() as pubsub:
            await pubsub.subscribe(self.channel)
            # Wait until Redis confirms, so no change is missed after the first refresh.
            while await pubsub.get_message(timeout=REFRESH_SECONDS) is None:
                pass
            yield
            refresh_at = clock() + REFRESH_SECONDS
            while True:
                message = await pubsub.get_message(timeout=max(refresh_at - clock(), 0.01))
                ours = message and (session_id is None or message["data"] == str(session_id))
                if ours or clock() >= refresh_at:
                    yield
                    refresh_at = clock() + REFRESH_SECONDS

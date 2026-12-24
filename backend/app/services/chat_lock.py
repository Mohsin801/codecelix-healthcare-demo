"""Lets one message per chat run at a time, so a double click cannot answer twice."""

import asyncio
import uuid

from redis.asyncio import Redis

from app.services.slot_lock import RELEASE_IF_OWNER

# Longer than the slowest message, which waits up to 8 seconds for the LLM.
LOCK_SECONDS = 30
TRY_AGAIN_SECONDS = 0.1


class ChatBusy(Exception):
    """The previous message of this chat is still being answered."""


class ChatLock:
    """Make a new one for every message."""

    def __init__(self, redis: Redis, wait_seconds: float = 0) -> None:
        self.redis = redis
        self.wait_seconds = wait_seconds
        self.token = str(uuid.uuid4())
        self.key: str | None = None

    async def acquire(self, session_id: uuid.UUID, wait_seconds: float | None = None) -> None:
        wait_seconds = self.wait_seconds if wait_seconds is None else wait_seconds
        key = f"chat_lock:{session_id}"
        clock = asyncio.get_running_loop().time
        give_up_at = clock() + wait_seconds
        while not await self.redis.set(key, self.token, nx=True, ex=LOCK_SECONDS):
            if clock() >= give_up_at:
                raise ChatBusy
            await asyncio.sleep(TRY_AGAIN_SECONDS)
        self.key = key

    async def release(self) -> None:
        if self.key:
            await self.redis.eval(RELEASE_IF_OWNER, 1, self.key, self.token)
            self.key = None

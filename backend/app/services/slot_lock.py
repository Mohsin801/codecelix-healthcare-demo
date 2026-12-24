"""A short Redis lock that holds a slot for one session while the patient gives their details."""

import uuid

from redis.asyncio import Redis

LOCK_SECONDS = 5 * 60

# Compare and delete in one step, so a session can never delete a lock that has expired
# and now belongs to someone else.
RELEASE_IF_OWNER = """
if redis.call("GET", KEYS[1]) == ARGV[1] then
    return redis.call("DEL", KEYS[1])
end
return 0
"""


RESTART_IF_OWNER = """
if redis.call("GET", KEYS[1]) == ARGV[1] then
    return redis.call("EXPIRE", KEYS[1], ARGV[2])
end
return 0
"""


def lock_key(slot_id: int) -> str:
    return f"slot_lock:{slot_id}"


class SlotLock:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    async def acquire(self, slot_id: int, session_id: uuid.UUID) -> int | None:
        """Lock the slot and return the seconds left, or None if another session holds it.

        Asking again with the same session keeps the lock but does not extend it.
        """
        key = lock_key(slot_id)
        # SET NX EX is one atomic command: two sessions can never both succeed.
        if await self.redis.set(key, str(session_id), nx=True, ex=LOCK_SECONDS):
            return LOCK_SECONDS
        owner, seconds_left = await self.redis.pipeline().get(key).ttl(key).execute()
        return seconds_left if owner == str(session_id) else None

    async def restart(self, slot_id: int, session_id: uuid.UUID) -> None:
        """Give a hold its full time again. Nothing happens if this session no longer has it."""
        key = lock_key(slot_id)
        await self.redis.eval(RESTART_IF_OWNER, 1, key, str(session_id), LOCK_SECONDS)

    async def seconds_left(self, slot_id: int, session_id: uuid.UUID) -> int:
        """Return how long this session still holds the slot, or 0 if it does not."""
        key = lock_key(slot_id)
        owner, seconds = await self.redis.pipeline().get(key).ttl(key).execute()
        return max(seconds, 0) if owner == str(session_id) else 0

    async def owner(self, slot_id: int) -> uuid.UUID | None:
        value = await self.redis.get(lock_key(slot_id))
        return uuid.UUID(value) if value else None

    async def locked(self, slot_ids: list[int]) -> set[int]:
        """Return the slots that any session holds right now."""
        if not slot_ids:
            return set()
        owners = await self.redis.mget([lock_key(slot_id) for slot_id in slot_ids])
        return {slot_id for slot_id, owner in zip(slot_ids, owners, strict=True) if owner}

    async def release(self, slot_id: int, session_id: uuid.UUID) -> None:
        await self.redis.eval(RELEASE_IF_OWNER, 1, lock_key(slot_id), str(session_id))

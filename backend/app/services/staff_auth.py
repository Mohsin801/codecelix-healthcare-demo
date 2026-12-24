"""Staff login. The names and passwords come from STAFF_ACCOUNTS in .env."""

import hashlib
import secrets

from redis.asyncio import Redis

from app.config import settings

SESSION_SECONDS = 12 * 60 * 60
MAX_ATTEMPTS = 5
BLOCK_SECONDS = 60


class TooManyAttempts(Exception):
    """Too many wrong passwords for this name. The block ends after a minute."""


def _session_key(token: str) -> str:
    # Only a hash is stored, so reading Redis does not give away a working login.
    return f"staff_session:{hashlib.sha256(token.encode()).hexdigest()}"


class StaffAuth:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    async def log_in(self, name: str, password: str) -> tuple[str, str] | None:
        """Return the staff name and a new session token, or None for a wrong name or password."""
        name = name.strip().title()
        attempts_key = f"staff_attempts:{name}"
        # Counted before the password check, so many guesses at the same moment count as well.
        attempts, _ = await (
            self.redis.pipeline()
            .incr(attempts_key)
            .expire(attempts_key, BLOCK_SECONDS, nx=True)
            .execute()
        )
        if attempts > MAX_ATTEMPTS:
            raise TooManyAttempts
        expected = settings.staff_passwords().get(name)
        # Compared in constant time, also for an unknown name.
        right = secrets.compare_digest(password.encode(), (expected or "").encode())
        if not expected or not right:
            return None
        await self.redis.delete(attempts_key)
        token = secrets.token_urlsafe(32)
        await self.redis.set(_session_key(token), name, ex=SESSION_SECONDS)
        return name, token

    async def name_of(self, token: str | None) -> str | None:
        """Return who is logged in with this token. An account removed from .env no longer is."""
        name = token and await self.redis.get(_session_key(token))
        return name if name in settings.staff_passwords() else None

    async def log_out(self, token: str) -> None:
        await self.redis.delete(_session_key(token))

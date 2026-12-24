from redis.asyncio import Redis

from app.config import settings

# Connects on first use, so importing this never needs a running Redis.
redis_client = Redis.from_url(
    settings.redis_url,
    decode_responses=True,
    socket_connect_timeout=5,
    socket_timeout=5,  # nothing waits for ever, for example after the laptop slept
)


def get_redis() -> Redis:
    return redis_client

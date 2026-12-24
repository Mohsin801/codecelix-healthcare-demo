import asyncio
import logging
from collections.abc import Awaitable, Callable

import httpx
from fastapi import APIRouter, Response, status
from redis.asyncio import Redis
from sqlalchemy import text

from app.config import settings
from app.db import engine

logger = logging.getLogger(__name__)
router = APIRouter()

CHECK_TIMEOUT_SECONDS = 3


async def check_postgres() -> None:
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))


async def check_redis() -> None:
    async with Redis.from_url(settings.redis_url) as client:
        await client.ping()


async def check_qdrant() -> None:
    async with httpx.AsyncClient() as client:
        response = await client.get(f"{settings.qdrant_url}/healthz")
        response.raise_for_status()


async def _status_of(name: str, check: Callable[[], Awaitable[None]]) -> str:
    try:
        async with asyncio.timeout(CHECK_TIMEOUT_SECONDS):
            await check()
    except Exception:
        # Details go to the log only, so the response never leaks hosts or credentials.
        logger.exception("Health check failed: %s", name)
        return "down"
    return "ok"


@router.get("/health")
async def health(response: Response) -> dict:
    checks = {"postgres": check_postgres, "redis": check_redis, "qdrant": check_qdrant}
    results = await asyncio.gather(*(_status_of(name, check) for name, check in checks.items()))
    services = dict(zip(checks, results, strict=True))

    healthy = all(result == "ok" for result in results)
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ok" if healthy else "degraded", "services": services}

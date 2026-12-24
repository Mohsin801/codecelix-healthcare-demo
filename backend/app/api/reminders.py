"""Called by n8n every 30 seconds. Private: it is not on the port that the tunnel shows."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_session
from app.redis_client import get_redis
from app.services.reminders import Reminders, RunResult
from app.services.secrets import same_secret
from app.whatsapp.runtime import whatsapp

PATH = "/api/v1/reminders/run"


async def check_secret(x_reminder_secret: Annotated[str, Header()] = "") -> None:
    """While no secret is set in .env, nobody gets in."""
    expected = settings.reminder_secret.get_secret_value()
    if not same_secret(x_reminder_secret, expected):
        raise HTTPException(status.HTTP_403_FORBIDDEN)


router = APIRouter(tags=["reminders"], dependencies=[Depends(check_secret)])


@router.post(PATH)
async def run_reminders(
    session: Annotated[AsyncSession, Depends(get_session)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> RunResult:
    """Send what is due now. The answer has no patient data, because n8n keeps it."""
    if whatsapp.outbox is None:
        # Nothing is claimed, so the reminders are still sent when WhatsApp is back in time.
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "WhatsApp is off.")
    result = await Reminders(session, redis).run()
    whatsapp.wake()
    return result

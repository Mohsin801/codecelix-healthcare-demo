"""Notices when the public WhatsApp address has stopped, so that the dashboard can warn.

Without it nobody would see a problem: patients write, and nothing arrives. The server asks for its
own webhook from outside, so this also finds a lost internet connection, and it works for
Cloudflare and for ngrok.
"""

import asyncio
import logging

import httpx
from redis.asyncio import Redis

from app.api.whatsapp import CHECK_HEADER, PATH
from app.config import ROOT

logger = logging.getLogger(__name__)
# Written by start-demo and deleted by stop-demo. Without it no address is expected.
ADDRESS_FILE = ROOT / ".demo" / "public-address.txt"
DOWN_KEY = "tunnel_down"
CHECK_SECONDS = 30
AGAIN_SECONDS = 5  # one lost request is not a warning


async def _answers(client: httpx.AsyncClient, address: str) -> bool:
    try:
        answer = await client.get(address + PATH, headers={CHECK_HEADER: "1"})
    except httpx.HTTPError:
        return False
    return answer.status_code == 403  # our refusal of a question without the verify token


async def check(redis: Redis, client: httpx.AsyncClient) -> None:
    address = ADDRESS_FILE.read_text().strip() if ADDRESS_FILE.is_file() else ""
    works = not address or await _answers(client, address)
    if not works:
        await asyncio.sleep(AGAIN_SECONDS)
        works = await _answers(client, address)
    if works:
        if await redis.delete(DOWN_KEY):
            logger.warning("The public WhatsApp address works again")
    elif await redis.set(DOWN_KEY, "1", ex=CHECK_SECONDS * 5, get=True) is None:
        logger.error("The public WhatsApp address does not answer. No WhatsApp message arrives")


async def keep_checking(redis: Redis) -> None:
    async with httpx.AsyncClient(timeout=10) as client:
        while True:
            await asyncio.sleep(CHECK_SECONDS)
            try:
                await check(redis, client)
            except Exception:
                logger.exception("The check of the public address failed. It runs again soon.")

"""Runs the whole backend in one process, on two local ports.

8010: website, staff dashboard and APIs. Private.
8011: the WhatsApp webhook, the answers for Vapi and nothing else. The tunnel points here.
"""

import asyncio
import logging
import time

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from app.api.vapi import webhook_app  # with the voice path added to it
from app.main import app
from app.redis_client import redis_client
from app.services import tunnel_check

PORT = 8010
WEBHOOK_PORT = 8011


def log_with_times() -> None:
    """UTC, like the times of Meta and of the database, so that delays can be compared."""
    logging.Formatter.converter = time.gmtime
    logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s")
    for formatter in LOGGING_CONFIG["formatters"].values():
        formatter["fmt"] = "%(asctime)s " + formatter["fmt"]


async def serve() -> None:
    main = uvicorn.Server(uvicorn.Config(app, port=PORT, timeout_graceful_shutdown=3))
    webhook = uvicorn.Server(
        uvicorn.Config(
            webhook_app,
            port=WEBHOOK_PORT,
            timeout_graceful_shutdown=3,
            access_log=False,  # the verify token is part of the address Meta calls
            server_header=False,
        )
    )
    main_task = asyncio.create_task(main.serve())
    while not main.started and not main_task.done():  # noqa: ASYNC110 (uvicorn has no event)
        await asyncio.sleep(0.1)
    # The webhook opens last, when the database and the chat are ready. Meta tries again until then.
    if main.started:
        checking = asyncio.create_task(tunnel_check.keep_checking(redis_client))
        await webhook.serve()
        checking.cancel()
        main.should_exit = True
    await main_task


if __name__ == "__main__":
    log_with_times()
    asyncio.run(serve())

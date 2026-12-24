import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import chat, health, pms, reminders, staff, voice
from app.config import ROOT
from app.services.booking import BookingError
from app.services.chat_lock import ChatBusy
from app.services.chat_store import WrongChannel
from app.services.handoff_timeout import keep_checking
from app.services.staff_chats import StaffError
from app.whatsapp.runtime import whatsapp

logger = logging.getLogger(__name__)
WEBSITE = ROOT / "frontend" / "dist"  # made by "npm run build"


async def _load_embedding_model() -> None:
    try:
        await chat.get_embedder().embed(["warm up"])
    except Exception:
        logger.exception("The embedding model did not load. FAQ search will be skipped.")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Before the first request, because loading takes a few seconds and blocks everything else.
    await _load_embedding_model()
    await whatsapp.start()
    timeout_check = asyncio.create_task(keep_checking())
    yield
    await whatsapp.stop()
    timeout_check.cancel()
    with suppress(asyncio.CancelledError):
        await timeout_check


app = FastAPI(title="CodeCelix Healthcare AI (demo)", lifespan=lifespan)
app.include_router(health.router)
app.include_router(pms.router)
app.include_router(chat.router)
app.include_router(reminders.router)
app.include_router(voice.router)
app.include_router(staff.login_router)
app.include_router(staff.router)
app.add_exception_handler(BookingError, pms.booking_error_response)
app.add_exception_handler(ChatBusy, chat.chat_busy_response)
app.add_exception_handler(WrongChannel, chat.wrong_channel_response)
app.add_exception_handler(StaffError, staff.staff_error_response)
if WEBSITE.is_dir():
    # After the API routes, because this one answers every other path.
    app.mount("/", StaticFiles(directory=WEBSITE, html=True))

"""Messages that do not answer the patient: the end of a handoff, and fixed notices."""

import uuid

from app.agents.booking_flow import BookingFlow, Reply, buttons
from app.agents.nodes import add_reply, menu_of, then_continue
from app.agents.replies import say
from app.agents.state import ChatContext
from app.models import AlertOutcome, Channel
from app.services.booking import BookingService
from app.services.chat_store import ChatInfo, ChatStore
from app.services.insurance import MockInsurance


async def tell_patient(
    store: ChatStore, booking: BookingService, session_id: uuid.UUID, outcome: AlertOutcome
) -> None:
    """Say what happened and what the patient can do next. The caller has closed the handoff."""
    flow, chat = await _open(store, booking, session_id)
    if outcome == AlertOutcome.CLOSED:
        await flow.pause()  # ChatStore.open forgets the rest when the patient writes again
        reply = Reply(say("closed_by_staff", chat.language), buttons(chat.language, *menu_of(flow)))
    else:
        reply = await then_continue(flow, say("assistant_is_back", chat.language))
    flow.context.options = reply.options
    await add_reply(store, session_id, flow.context, reply)


async def say_and_continue(
    store: ChatStore, booking: BookingService, session_id: uuid.UUID, text: str
) -> None:
    """Say something, then repeat the open question or show the menu."""
    flow, _ = await _open(store, booking, session_id)
    reply = await then_continue(flow, text)
    flow.context.options = reply.options
    await add_reply(store, session_id, flow.context, reply)


async def _open(
    store: ChatStore, booking: BookingService, session_id: uuid.UUID
) -> tuple[BookingFlow, ChatInfo]:
    chat = await store.find(session_id)
    flow = BookingFlow(
        booking,
        MockInsurance(),
        await booking.pms.list_branches(),
        session_id,
        # After a call the patient goes on in the chat on the website.
        Channel.WEB if chat.channel == Channel.VOICE else chat.channel,
        chat.language,
        ChatContext.model_validate(chat.context),
        chat.phone,
    )
    return flow, chat

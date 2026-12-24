"""The steps of the chat graph. Each node reads the state and returns only what it changes."""

import asyncio
import logging
import uuid
from dataclasses import dataclass, field

from langgraph.runtime import Runtime

from app.agents import rules
from app.agents.booking_flow import BookingFlow, Reply, buttons
from app.agents.replies import (
    LABELS,
    ambulance_numbers,
    emergency_reply,
    label,
    name_of,
    say,
    text_for,
)
from app.agents.state import PRIVATE_STEPS, ChatContext, GraphState, Notice, Option, Step
from app.models import AlertReason, Channel, Language, Sender, SessionState
from app.services.booking import BookingService
from app.services.chat_lock import ChatLock
from app.services.chat_store import ChatInfo, ChatStore
from app.services.emergency import find_emergency
from app.services.faq import DIRECT_ANSWER_SCORE, FaqSearch
from app.services.insurance import InsuranceVerifier, MockInsurance
from app.services.llm import Choices, Intent, LLMProvider, LLMUnavailable
from app.services.patient_input import parse_name
from app.services.redact import mask_ids, mask_number, redact
from app.services.reminders import find_reminder
from app.services.text import BOOKING_REFERENCE, normalize
from app.services.text import detect_language as language_of
from app.voice import heard

logger = logging.getLogger(__name__)

MIN_CONFIDENCE = 0.70
ALERT_TIMEOUT_SECONDS = 5
MENU = ("action:book", "action:symptoms", "action:faq", "action:staff")
WHATSAPP_MENU = (*MENU[:3], "action:my-bookings", MENU[3])
# WhatsApp keeps old buttons on the screen. An old "Yes" must not confirm something new.
ONLY_WHILE_CURRENT = {"confirm", "change", "visit"}


@dataclass
class Tools:
    """What the nodes work with. Tests pass a fake LLM here."""

    store: ChatStore
    lock: ChatLock
    booking: BookingService
    faq: FaqSearch
    llm: LLMProvider
    insurance: InsuranceVerifier = field(default_factory=MockInsurance)


async def check_emergency(state: GraphState) -> dict:
    """Plain code, before the LLM and before the database."""
    return {"emergency": find_emergency(state["text"])}


async def detect_language(state: GraphState) -> dict:
    if state["channel"] == Channel.VOICE:  # decided for the whole call, see app/voice/turns.py
        return {"language": state["widget_language"]}
    return {"language": language_of(state["text"])}


async def alert_staff(state: GraphState, runtime: Runtime[Tools]) -> dict:
    """Show the ambulance numbers and alert staff. The reply never depends on the database."""
    store = runtime.context.store
    language, country, alerted = state.get("language"), None, False
    staff_joined = False
    if state.get("context"):
        country = state["context"].country
    try:
        async with asyncio.timeout(ALERT_TIMEOUT_SECONDS):
            if not state.get("message_saved"):
                chat = await store.open(state["session_id"], state["channel"])
                language, country = _choose_language(state, chat), chat.context.get("country")
                staff_joined = chat.taken_by is not None
                await store.set_language(state["session_id"], language)
                text = mask_ids(state["text"])
                await store.add_message(state["session_id"], Sender.PATIENT, text)
            await store.hand_off(state["session_id"], AlertReason.EMERGENCY, state["emergency"])
            reply = emergency_reply(
                state["emergency"], country, language, alerted=True, channel=state["channel"]
            )
            data = {"notice": Notice.EMERGENCY, "country": country}
            await store.add_message(state["session_id"], Sender.AI, reply, data)
            await store.commit()
            alerted = True
    except Exception:
        logger.critical("EMERGENCY in chat %s was not saved", state["session_id"], exc_info=True)
    language = language or state.get("widget_language") or Language.ENGLISH
    reply = emergency_reply(state["emergency"], country, language, alerted, state["channel"])
    return {
        "reply": reply,
        "options": [],
        "notice": Notice.EMERGENCY,
        "card": None,
        "country": country,
        "language": language,
        "session_state": SessionState.HUMAN_HANDOFF,
        "staff_joined": staff_joined,
        "alerted": alerted,
    }


async def load_chat(state: GraphState, runtime: Runtime[Tools]) -> dict:
    """Open the chat and save the patient's message, so staff always see the full transcript."""
    store = runtime.context.store
    await runtime.context.lock.acquire(state["session_id"])
    chat = await store.open(state["session_id"], state["channel"])
    context = ChatContext.model_validate(chat.context)
    text = state["text"]
    # While staff have the chat, a message is no answer to the open booking question.
    step = context.step if chat.state == SessionState.AI_ACTIVE else None
    is_name = step == Step.NAME and parse_name(text)
    if is_name or step == Step.INSURANCE_NUMBER:
        # "Sara Test" or "DEMO-123" in an Arabic chat does not mean the patient wants English.
        language = state.get("widget_language") or chat.language
    else:
        language = _choose_language(state, chat)
    if language != chat.language:
        await store.set_language(state["session_id"], language)
    if choice := state.get("choice"):
        text = _button_label(choice, context, language, runtime.context.faq)
    elif step in (Step.NATIONAL_ID, Step.INSURANCE_NUMBER):
        text = mask_number(text)  # also hides an ID with a digit too many
    else:
        text = mask_ids(text)
    await store.add_message(state["session_id"], Sender.PATIENT, text)
    await store.commit()
    return {
        "language": language,
        "session_state": chat.state,
        "staff_joined": chat.taken_by is not None,
        "context": context,
        "message_saved": True,
        "phone": chat.phone,
    }


async def code_rules(state: GraphState, runtime: Runtime[Tools]) -> dict:
    """Buttons and simple messages that need no AI."""
    context, language, text = state["context"], state["language"], state["text"]
    flow = await _flow(state, runtime.context)
    choice = state.get("choice")

    misheard, context.misheard = context.misheard, False
    if flow.on_call:
        choice = heard.choice(text, context.step, context.options, _first_spoken(context))
        if choice == "confirm:no":
            return _reply(await flow.not_confirmed())
        if not context.step and heard.said_goodbye(text):
            return _reply(Reply(flow.say("goodbye"), notice=Notice.GOODBYE))
        if not context.step and heard.wants_booking(text):
            await flow.set_wishes(*heard.wishes(text))
            return _reply(await flow.ask())
    elif not choice and (option := rules.match_option(context, text, flow.on_whatsapp)):
        choice = option.value
    if choice == "action:staff":
        return {"handoff": AlertReason.PATIENT_REQUEST}
    if choice == "action:book":
        return _reply(await flow.start_booking())
    if choice == "action:symptoms":
        return _reply(await flow.start_symptoms())
    if choice == "action:faq":
        return _reply(_faq_menu(flow, runtime.context.faq))
    if choice == "action:my-bookings" and flow.on_whatsapp:
        return _reply(await flow.change.start())
    if choice and flow.on_whatsapp and (button := rules.reminder_button(choice)):
        return await _reminder_answer(state, runtime.context, flow, *button)
    if choice in ("action:back", "action:language"):
        return _reply(await flow.ask() if context.step else await _menu(flow, "how_can_i_help"))
    if choice and (faq_id := rules.faq_button(choice)):
        return await _faq_answer(state, runtime.context, faq_id)
    if choice in ("hold:renew", "hold:other") and context.slot_id:
        renew = choice == "hold:renew"
        return _reply(await flow.renew_hold() if renew else await flow.choose_other_time())
    if choice:
        outdated = state.get("old_button") and choice.partition(":")[0] in ONLY_WHILE_CURRENT
        if not outdated and choice in [option.value for option in context.options]:
            return _reply(await flow.answer(choice))
        old = say("old_button", language)
        if context.step:
            return _reply(await flow.ask(old))
        return _reply(Reply(old, buttons(language, *menu_of(flow))))

    if rules.wants_staff(text):
        return {"handoff": AlertReason.PATIENT_REQUEST}
    if reference := BOOKING_REFERENCE.search(text):
        if flow.on_whatsapp:
            return _reply(await flow.change.start(reference.group()))
        return {"handoff": AlertReason.CHANGE_BOOKING}
    clean = normalize(text)
    if context.step and clean in rules.STOP:
        return _reply(await flow.stop())
    if flow.on_whatsapp and clean in rules.CHANGE:
        return _reply(await flow.change.start())
    if context.step and (reply := await flow.typed(text)):
        return _reply(reply)
    if clean in rules.BOOK:
        return _reply(await flow.start_booking())
    for words, key in ((rules.GREETINGS, "greeting"), (rules.THANKS, "thanks")):
        if clean in words:
            return _reply(await _menu(flow, key))
    if language_of(text) is None and context.step not in PRIVATE_STEPS:
        # Only digits or emoji, and no button matches them.
        return _reply(await flow.ask() if context.step else await _menu(flow, "greeting"))
    return {"local_only": context.step in PRIVATE_STEPS, "misheard": misheard}


async def search_faq(state: GraphState, runtime: Runtime[Tools]) -> dict:
    """Answer a known question without the LLM, or collect candidates for it."""
    faq, text = runtime.context.faq, state["text"]
    faq_id, matches = None, []
    try:
        faq_id = await faq.cached(text)
        if not faq_id:
            matches = await faq.search(text)
            if matches and matches[0].score >= DIRECT_ANSWER_SCORE:
                faq_id = matches[0].faq_id
                await faq.remember(text, faq_id)
    except Exception:
        # Qdrant or Redis is down. The LLM can still choose from the full list.
        logger.exception("FAQ search failed")

    if faq_id:
        return await _faq_answer(state, runtime.context, faq_id)
    if state.get("local_only"):
        flow = await _flow(state, runtime.context)
        key = f"invalid_{state['context'].step.value}"
        return _reply(await flow.ask(flow.say(key)))
    return {"matches": matches}


async def ask_llm(state: GraphState, runtime: Runtime[Tools]) -> dict:
    """The only LLM call. It returns a filled-in form, never text for the patient."""
    flow = await _flow(state, runtime.context)
    faqs = runtime.context.faq.file.faqs
    candidates = [match.faq_id for match in state["matches"]] or list(faqs)
    choices = Choices(
        specialties={code: item.name_en for code, item in flow.specialties.items()},
        branches={code: item.name_en for code, item in flow.branches.items()},
        faqs={faq_id: faqs[faq_id].question_en for faq_id in candidates},
    )
    try:
        understanding = await runtime.context.llm.understand(state["text"], choices)
    except LLMUnavailable:
        language = state["language"]
        numbers = ambulance_numbers(state["context"].country, language)
        text = flow.say("llm_unavailable", numbers=numbers)
        options = buttons(language, "action:staff", "action:book")
        return _reply(Reply(text, options, notice=Notice.LLM_UNAVAILABLE))

    if understanding.intent == Intent.EMERGENCY:
        return {"emergency": "found_by_llm"}
    if understanding.confidence < MIN_CONFIDENCE:
        if flow.on_call and not state.get("misheard"):  # a bad line is not a reason for staff yet
            state["context"].misheard = True
            return _reply(await _repeat_question(flow))
        return {"handoff": AlertReason.LOW_CONFIDENCE}
    return {"understanding": understanding}


async def _repeat_question(flow: BookingFlow) -> Reply:
    again = flow.say("say_again")
    return await flow.ask(again) if flow.context.step else Reply(again)


def _first_spoken(context: ChatContext) -> int:
    """On a call only a few times are read out. "The second one" counts from the first of those."""
    return context.page if context.step == Step.TIME else 0


async def respond(state: GraphState, runtime: Runtime[Tools]) -> dict:
    """Turn the LLM's form into one of our own replies."""
    form, context, language = state["understanding"], state["context"], state["language"]
    flow = await _flow(state, runtime.context)

    match form.intent:
        case Intent.HUMAN:
            return {"handoff": AlertReason.PATIENT_REQUEST}
        case Intent.CHANGE_BOOKING if flow.on_whatsapp:
            return _reply(await flow.change.start())
        case Intent.CHANGE_BOOKING:
            return {"handoff": AlertReason.CHANGE_BOOKING}
        case Intent.FAQ if form.faq_id:
            await _remember(runtime.context.faq, state["text"], form.faq_id)
            return await _faq_answer(state, runtime.context, form.faq_id)
        case Intent.FAQ:
            text = say("unknown_question", language)
            return _reply(Reply(text, buttons(language, "action:staff", "action:book")))
        case Intent.MEDICAL_ADVICE:
            return await _faq_answer(state, runtime.context, "medical-advice")
        case Intent.SYMPTOMS:
            # The patient's own words go to the doctor, without phone or ID numbers.
            words = redact(state["text"])
            context.reason = f"{context.reason}; {words}"[:500] if context.reason else words[:500]
            await flow.set_wishes(form.specialty or context.specialty or "general", form.branch)
            return _reply(await flow.ask())
        case Intent.BOOK:
            await flow.set_wishes(form.specialty, form.branch)
            return _reply(await flow.ask())
        case Intent.GREETING:
            return _reply(await _menu(flow, "greeting"))
        case _:
            return _reply(await _menu(flow, "other"))


async def hand_off(state: GraphState, runtime: Runtime[Tools]) -> dict:
    """Pass the chat to staff. The AI stays silent from the next message on."""
    store, reason = runtime.context.store, state["handoff"]
    reply = text_for(state["channel"], f"handoff_{reason.value}", state["language"])
    await store.hand_off(state["session_id"], reason)
    result = _reply(Reply(reply, notice=Notice.HANDOFF))
    await _save(state, store, result)
    return result | {"session_state": SessionState.HUMAN_HANDOFF}


async def save_reply(state: GraphState, runtime: Runtime[Tools]) -> dict:
    if not state["context"].step:
        state["context"].options = state["options"]  # so that "1" or a typed label also works
    await _save(state, runtime.context.store, state)
    return {}


async def _save(state: GraphState, store: ChatStore, result: dict) -> None:
    reply = Reply(
        result["reply"],
        result["options"],
        notice=result.get("notice"),
        card=result.get("card"),
        visit=result.get("visit"),
        held_slot=result.get("held_slot"),
    )
    await add_reply(store, state["session_id"], state["context"], reply)
    await store.commit()


async def add_reply(
    store: ChatStore, session_id: uuid.UUID, context: ChatContext, reply: Reply
) -> None:
    await store.save_context(session_id, context.model_dump(mode="json"))
    data = {
        "options": [option.model_dump() for option in reply.options],
        "notice": reply.notice,
        "card": reply.card.model_dump() if reply.card else None,
    }
    if reply.visit:
        data["visit"] = reply.visit.model_dump()
    if reply.held_slot:
        data["held_slot"] = reply.held_slot
    await store.add_message(session_id, Sender.AI, reply.text, data)


def _choose_language(state: GraphState, chat: ChatInfo) -> Language:
    """The message decides. A button or a number has no language, so then the widget does."""
    return state.get("language") or state.get("widget_language") or chat.language


def _button_label(choice: str, context: ChatContext, language: Language, faq: FaqSearch) -> str:
    """What staff read in the transcript when the patient pressed a button."""
    for option in context.options:
        if option.value == choice:
            return option.label
    if faq_id := rules.faq_button(choice):
        return faq.get(faq_id).question(language)
    if button := rules.reminder_button(choice):
        return label(f"reminder:{button[0]}", language)
    return label(choice, language) if choice in LABELS else choice


async def _flow(state: GraphState, tools: Tools) -> BookingFlow:
    return BookingFlow(
        tools.booking,
        tools.insurance,
        await tools.booking.pms.list_branches(),
        state["session_id"],
        state["channel"],
        state["language"],
        state["context"],
        state.get("phone"),
    )


async def _faq_answer(state: GraphState, tools: Tools, faq_id: str) -> dict:
    if faq_id == "talk-to-staff":
        return {"handoff": AlertReason.PATIENT_REQUEST}
    flow = await _flow(state, tools)
    answer = tools.faq.get(faq_id).answer(state["language"])
    if faq_id == "locations":
        maps = [f"{name_of(b, flow.language)}: {b.maps_url}" for b in flow.branches.values()]
        answer = "\n".join([answer, *maps])
    if flow.on_call and not flow.context.step:
        answer = f"{answer}\n{flow.say('anything_else')}"
    return _reply(await then_continue(flow, answer))


async def _reminder_answer(
    state: GraphState, tools: Tools, flow: BookingFlow, action: str, reminder_id: int
) -> dict:
    """Works at any time, because a reminder is not a question of the open conversation."""
    reminder = await find_reminder(tools.store.session, reminder_id, state["session_id"])
    answer = await flow.change.from_reminder(action, reminder)
    return _reply(await then_continue(flow, answer) if isinstance(answer, str) else answer)


def _faq_menu(flow: BookingFlow, faq: FaqSearch) -> Reply:
    questions = [
        Option(value=f"faq:{faq_id}", label=faq.get(faq_id).question(flow.language))
        for faq_id in rules.FAQ_MENU
    ]
    return Reply(say("ask_faq", flow.language), questions + buttons(flow.language, "action:back"))


async def then_continue(flow: BookingFlow, text: str) -> Reply:
    """Answer, then return to the open booking question or show the menu."""
    if flow.context.step:
        return await flow.ask(text)
    return Reply(text, buttons(flow.language, *menu_of(flow)))


def menu_of(flow: BookingFlow) -> tuple[str, ...]:
    return WHATSAPP_MENU if flow.on_whatsapp else MENU


async def _menu(flow: BookingFlow, text_key: str) -> Reply:
    return await then_continue(flow, flow.say(text_key))


async def _remember(faq: FaqSearch, text: str, faq_id: str) -> None:
    try:
        await faq.remember(text, faq_id)
    except Exception:
        logger.exception("FAQ cache failed")


def _reply(reply: Reply) -> dict:
    return {
        "reply": reply.text,
        "options": reply.options,
        "notice": reply.notice,
        "card": reply.card,
        "visit": reply.visit,
        "held_slot": reply.held_slot,
    }

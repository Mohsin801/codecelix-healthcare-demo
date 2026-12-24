"""What the graph remembers: during one message (GraphState) and between messages (ChatContext)."""

import uuid
from enum import StrEnum
from typing import Literal, TypedDict

from pydantic import BaseModel

from app.models import AlertReason, Channel, Language, SessionState
from app.services.faq import FaqMatch
from app.services.llm import Understanding


class Step(StrEnum):
    """The booking question that the patient is answering now."""

    SYMPTOM = "symptom"
    DURATION = "duration"
    AGE = "age"
    SPECIALTY = "specialty"
    BRANCH = "branch"
    DAY = "day"
    TIME = "time"
    NAME = "name"
    PHONE = "phone"
    NATIONAL_ID = "national_id"
    INSURANCE = "insurance"
    INSURANCE_NUMBER = "insurance_number"
    CONFIRM = "confirm"
    CHANGE = "change"  # WhatsApp: which booking to change, and how


# Personal details. What is typed here is read by plain code and never reaches the LLM.
PRIVATE_STEPS = frozenset(
    {Step.NAME, Step.PHONE, Step.NATIONAL_ID, Step.INSURANCE, Step.INSURANCE_NUMBER}
)


class Notice(StrEnum):
    """Something special happened, so the widget shows more than a text bubble."""

    EMERGENCY = "emergency"
    HANDOFF = "handoff"
    SLOT_TAKEN = "slot_taken"
    LLM_UNAVAILABLE = "llm_unavailable"
    INSURANCE_ACTIVE = "insurance_active"
    INSURANCE_INACTIVE = "insurance_inactive"
    GOODBYE = "goodbye"  # voice: the caller needs nothing else, so the call ends


class Option(BaseModel):
    """A button. The value comes back as `choice` when the patient presses it."""

    value: str
    label: str


class CardWords(BaseModel):
    """The parts of a card that read differently in each language."""

    insurance: str
    doctor: str
    branch: str
    time: str


class Card(BaseModel):
    """The appointment as separate fields. In both languages, so it follows a later switch."""

    kind: Literal["summary", "booking"]
    replaces: str  # the part of the reply text that says the same thing
    name: str
    phone: str
    national_id: str | None  # masked, and empty after a voice call
    en: CardWords
    ar: CardWords
    reference: str | None = None
    map_url: str | None = None


class Visit(BaseModel):
    """What WhatsApp sends after a booking: a location pin and a calendar button.

    The calendar link opens Google Calendar, so it holds nothing about the patient.
    """

    name: str
    latitude: float | None = None
    longitude: float | None = None
    calendar_url: str


class ChatContext(BaseModel):
    """Saved as JSON on the chat session."""

    step: Step | None = None
    options: list[Option] = []  # buttons of the current question; only these can be chosen
    reason: str | None = None  # symptoms, typed by the patient or from a button
    duration: str | None = None
    age: str | None = None  # "child" or "adult"
    routing_explained: bool = False
    specialty: str | None = None
    branch: str | None = None
    day: str | None = None
    page: int = 0  # of the free times. On a call: the first time that is read out
    slot_id: int | None = None
    full_name: str | None = None
    phone: str | None = None
    national_id: str | None = None  # masked, the full number is never stored
    insurance: str | None = None  # provider code, or "none" to pay without insurance
    insurance_number: str | None = None  # masked, and set only after the mock check passed
    # Changing a booking (WhatsApp only, see change_booking.py)
    changing: Literal["choose", "cancel", "move"] | None = None
    reference: str | None = None  # the booking that is being changed
    # Voice only
    phone_part: str = ""  # digits so far, when the caller pauses inside the number
    misheard: bool = False  # the last answer was "please say that again"
    country: str | None = None  # known once a branch is chosen; kept after the booking

    def start_over(self) -> "ChatContext":
        return ChatContext(country=self.country)


class GraphState(TypedDict, total=False):
    # Input
    session_id: uuid.UUID
    channel: Channel
    text: str
    choice: str | None
    widget_language: Language | None  # used when the message itself has no language
    old_button: bool  # WhatsApp: the button belongs to an older question
    # Filled in by the nodes
    emergency: str | None
    language: Language | None
    session_state: SessionState
    context: ChatContext
    staff_joined: bool  # a staff member has taken this chat
    message_saved: bool
    phone: str | None  # WhatsApp: the number that Meta says the message came from
    misheard: bool  # voice: the answer before this message was "please say that again"
    alerted: bool  # an emergency was saved, so staff can see it
    local_only: bool  # the patient is giving personal details, so the LLM must not see this text
    matches: list[FaqMatch]
    understanding: Understanding
    handoff: AlertReason | None
    # Output
    reply: str | None
    options: list[Option]
    notice: Notice | None
    card: Card | None
    visit: Visit | None
    held_slot: int | None
    country: str | None

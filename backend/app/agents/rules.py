"""Messages that plain code understands, so no LLM call is spent on them."""

import re

from app.agents.state import ChatContext, Option, Step
from app.services.text import normalize


def _phrases(*phrases: str) -> set[str]:
    return {normalize(phrase) for phrase in phrases}


GREETINGS = _phrases(
    *("hi", "hello", "hey", "good morning", "good afternoon", "good evening", "salam", "marhaba"),
    *("مرحبا", "مرحباً", "أهلا", "أهلاً", "هلا", "هلا والله", "السلام عليكم", "سلام"),
    *("صباح الخير", "مساء الخير", "assalamu alaikum", "salam alaikum"),
)
THANKS = _phrases(
    *("thanks", "thank you", "thank you so much", "thanks a lot", "شكرا", "شكراً جزيلاً"),
    *("مشكور", "مشكورين", "يعطيك العافية", "تسلم"),
)
BOOK = _phrases(
    *("book", "booking", "appointment", "book an appointment", "book appointment"),
    *("i want to book an appointment", "i want an appointment", "i need an appointment"),
    *("حجز", "موعد", "حجز موعد", "أريد حجز موعد", "أريد موعد", "أريد موعداً", "أبي موعد"),
    *("أبغى موعد", "أبي أحجز", "أبي أحجز موعد", "أبغى أحجز موعد"),
)
STOP = _phrases(
    "cancel", "stop", "start over", "never mind", "إلغاء", "ألغي", "الغاء", "توقف", "خلاص"
)
# Only used on WhatsApp, where a patient can change a booking in the chat.
CHANGE = _phrases(
    *("my appointments", "my appointment", "my bookings", "my booking", "cancel", "reschedule"),
    *("cancel my appointment", "cancel appointment", "cancel my booking", "cancel booking"),
    *("i want to cancel my appointment", "change my appointment", "change appointment"),
    *("reschedule my appointment", "reschedule appointment", "move my appointment"),
    *("i want to reschedule my appointment", "i want to change my appointment"),
    *("مواعيدي", "موعدي", "حجوزاتي", "إلغاء", "إلغاء الموعد", "إلغاء موعدي", "الغي موعدي"),
    *("أبي ألغي موعدي", "أبغى ألغي موعدي", "أريد إلغاء موعدي", "تغيير الموعد", "تغيير موعدي"),
    *("أبي أغير موعدي", "أبغى أغير موعدي", "أريد تغيير موعدي", "تأجيل الموعد", "تأجيل موعدي"),
)
NO = _phrases("no", "no thanks", "لا", "لا شكرا")
YES = _phrases("yes", "ok", "okay", "confirm", "yes please", "نعم", "اي", "أكد", "تمام", "اوكي")

# Symptom buttons and the department each one goes to. A choice of department, not a diagnosis.
SYMPTOMS = {
    "tooth": "dental",
    "skin": "dermatology",
    "cold": "general",
    "stomach": "general",
}
# FAQs shown as buttons. With "Back" they stay within the 10 lines of a WhatsApp list.
FAQ_MENU = (
    *("opening-hours", "locations", "specialties", "consultation-fee", "insurance"),
    *("payment-methods", "what-to-bring", "female-doctor"),
)

_PERSON_EN = (
    "human|person|someone|somebody|staff|receptionist|reception|agent|operator|representative"
)
_PERSON_AR = "موظف|موظفه|موظفين|الموظف|الموظفين|الاستقبال|استقبال|انسان|شخص|احد|حد|بشر"
WANTS_STAFF = re.compile(
    rf"^(?:real )?(?:{_PERSON_EN})(?: please)?$|^(?:{_PERSON_AR})$"
    rf"|\b(?:talk|speak|chat|connect|transfer|pass)\b(?: \w+){{0,4}} (?:{_PERSON_EN})\b"
    rf"|(?:اكلم|اتكلم|اتحدث|التحدث|تحدث|حولني|تحويلي|كلم|اتواصل)(?: \w+){{0,3}} (?:{_PERSON_AR})\b"
    r"|خدمه العملاء"
)


def faq_button(choice: str) -> str | None:
    """Return the FAQ id behind a button such as "faq:insurance"."""
    kind, _, faq_id = choice.partition(":")
    return faq_id if kind == "faq" and faq_id in FAQ_MENU else None


def reminder_button(choice: str) -> tuple[str, int] | None:
    """Return the action and the reminder id behind a button such as "reminder:confirm:12"."""
    found = re.fullmatch(r"reminder:(confirm|move|cancel):([0-9]{1,9})", choice)
    return (found[1], int(found[2])) if found else None


def wants_staff(text: str) -> bool:
    return bool(WANTS_STAFF.search(normalize(text)))


def match_option(context: ChatContext, text: str, numbered: bool = False) -> Option | None:
    """Find the button that a typed answer means, such as "2", "Dubai", "sunday" or "10:30".

    `numbered` means that the patient sees numbers in front of the options, as on WhatsApp.
    """
    typed = normalize(text)
    if not typed:
        return None
    if context.step == Step.CONFIRM and typed in YES:
        return context.options[0]
    if context.step == Step.CONFIRM and typed in NO:
        return context.options[-1]
    if typed in YES and context.options and context.options[0].value.startswith("reminder:"):
        return context.options[0]
    if typed in _phrases("today", "tomorrow", "اليوم", "غداً", "بكرة", "باجر"):
        return None  # handled by the booking flow, which knows the clinic's timezone
    labels = [normalize(option.label) for option in context.options]
    if typed in labels:
        return context.options[labels.index(typed)]
    # On the day and time questions a number means a date or an hour, not a menu line.
    if typed.isdigit() and numbered and 0 < int(typed) <= len(context.options):
        return context.options[int(typed) - 1]
    if typed.isdigit() and context.step not in (Step.DAY, Step.TIME):
        index = int(typed) - 1
        return context.options[index] if 0 <= index < len(context.options) else None
    found = [i for i, text_label in enumerate(labels) if f" {typed} " in f" {text_label} "]
    return context.options[found[0]] if len(found) == 1 else None

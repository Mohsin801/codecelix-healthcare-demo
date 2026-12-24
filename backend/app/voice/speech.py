"""Turns a reply of the chat brain into words for the voice. The screen shows the exact details."""

import re

from app.agents.booking_flow import SPOKEN_CHOICES, Reply
from app.agents.replies import EN, voice_text
from app.agents.state import ChatContext, Step
from app.models import Language

# Vapi ends the call as soon as the assistant has finished saying one of these (endCallPhrases).
GOODBYE = {
    Language.ENGLISH: "Goodbye and take care.",
    Language.ARABIC: "مع السلامة وانتبه لنفسك.",
}
_MONTHS = {
    "Jan": "January",
    "Feb": "February",
    "Mar": "March",
    "Apr": "April",
    "Jun": "June",
    "Jul": "July",
    "Aug": "August",
    "Sep": "September",
    "Oct": "October",
    "Nov": "November",
    "Dec": "December",
}
_MONTH = re.compile(rf"\b(\d{{1,2}}) ({'|'.join(_MONTHS)})\b")
_REFERENCE = re.compile(r"\bCC-([A-Z0-9]{4})([A-Z0-9]{4})\b")
# Phone and ambulance numbers. Times and dates never have three digits in a row.
_NUMBER = re.compile(r"\+?\d{3,}")


def _one_by_one(found: re.Match) -> str:
    """998 becomes "9 9 8", and a longer number gets a short pause after every three digits."""
    digits = found.group().lstrip("+")
    groups = [" ".join(digits[i : i + 3]) for i in range(0, len(digits), 3)]
    return ", ".join(groups)


def speakable(text: str) -> str:
    text = "\n".join(line for line in text.splitlines() if "http" not in line)
    text = re.sub(r"\((?:Demo|نسخة تجريبية)[^)]*\)", "", text)
    text = re.sub(r"\s*\(([^)]*)\)", r", \1", text)
    text = _MONTH.sub(lambda found: f"{found[1]} {_MONTHS[found[2]]}", text)
    text = text.replace("Dr.", "Doctor").replace("د. ", "")  # it would need the right gender
    text = _REFERENCE.sub(lambda found: f"C C, {' '.join(found[1])}, {' '.join(found[2])}", text)
    text = _NUMBER.sub(_one_by_one, text)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    ended = [line if line[-1] in ".?!؟،,:" else f"{line}." for line in lines]
    return " ".join(ended)


def _choices(context: ChatContext, language: Language) -> str:
    """Read out the options of the open question. More than a few cannot be remembered."""
    kinds = {
        Step.SPECIALTY: "specialty:",
        Step.BRANCH: "branch:",
        Step.DAY: "day:",
        Step.TIME: "slot:",
        Step.AGE: "age:",
    }
    if context.step not in kinds:
        return ""
    labels = [o.label for o in context.options if o.value.startswith(kinds[context.step])]
    more = ""
    if context.step in (Step.DAY, Step.TIME):
        start = context.page if context.step == Step.TIME else 0
        rest = len(labels) - start - SPOKEN_CHOICES
        labels = labels[start : start + SPOKEN_CHOICES]
        if rest > 0:
            more = " " + voice_text(f"more_{context.step.value}s", language)
    if not labels:
        return ""
    comma, last = (", ", ", or ") if language == EN else ("، ", "، أو ")
    listed = last.join([comma.join(labels[:-1]), labels[-1]]) if len(labels) > 1 else labels[0]
    return f"{listed}.{more}"


def spoken(reply: Reply | str, context: ChatContext | None, language: Language) -> str:
    text = reply if isinstance(reply, str) else reply.text
    options = _choices(context, language) if context else ""
    return speakable(f"{text}\n{options}" if options else text)

"""Turns one reply into WhatsApp messages, within Meta's limits.

Up to 3 options become buttons and up to 10 become a list. The message itself always holds the full
names with a number in front, so typing "2" works as well, also on a phone that shows no buttons.
"""

from app.agents.replies import CALENDAR_BUTTON, LIST_BUTTON, SHORT_LABELS, say
from app.agents.state import Option, Visit
from app.models import Language
from app.whatsapp.incoming import button_id

MAX_TEXT = 4096
MAX_BUTTONS, BUTTON_TITLE, BUTTONS_BODY = 3, 20, 1024
MAX_ROWS, ROW_TITLE, ROW_DESCRIPTION, LIST_BODY = 10, 24, 72, 4096


def messages(
    phone: str,
    message_id: int,
    text: str,
    language: Language,
    options: list[Option],
    visit: Visit | None = None,
    numbered: bool = True,
) -> list[dict]:
    """The first message is the reply itself. The others only add to it."""
    names = [f"{number}. {option.label}" for number, option in enumerate(options, 1)]
    if not numbered:  # a reminder while another question is open, which the numbers belong to
        names = []
    body = "\n\n".join(filter(None, [text, "\n".join(names)]))
    limit = BUTTONS_BODY if 0 < len(options) <= MAX_BUTTONS else LIST_BODY
    if not options or len(body) > limit:
        # Without buttons a longer text fits. The numbers still work.
        content = {"type": "text", "text": {"body": body[:MAX_TEXT], "preview_url": False}}
    else:
        content = {
            "type": "interactive",
            "interactive": _interactive(body, language, options, message_id),
        }
    found = [content]
    if visit:
        found += _visit(visit, language)
    to = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": phone}
    # Meta sends this back with every delivery update. Only the first message is followed.
    found[0]["biz_opaque_callback_data"] = str(message_id)
    return [to | content for content in found]


def titles(options: list[Option], language: Language, limit: int) -> list[str]:
    """Short names for buttons. Meta refuses two equal ones, so unclear names get their number."""
    short = [_short(option, language) for option in options]
    return [
        name if len(name) <= limit and short.count(name) == 1 else _cut(f"{number}. {name}", limit)
        for number, name in enumerate(short, 1)
    ]


def _short(option: Option, language: Language) -> str:
    if option.value in SHORT_LABELS:
        return SHORT_LABELS[option.value][language]
    if option.value.startswith("branch:"):  # "CodeCelix Demo Clinic, Dubai" becomes "Dubai"
        return option.label.replace("،", ",").rpartition(",")[2].strip()
    return option.label


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _interactive(body: str, language: Language, options: list[Option], message_id: int) -> dict:
    ids = [button_id(option.value, message_id) for option in options]
    if len(options) <= MAX_BUTTONS:
        names = titles(options, language, BUTTON_TITLE)
        buttons = [
            {"type": "reply", "reply": {"id": value, "title": name}}
            for value, name in zip(ids, names, strict=True)
        ]
        return {"type": "button", "body": {"text": body}, "action": {"buttons": buttons}}
    rows = []
    for value, name, option in zip(ids, titles(options, language, ROW_TITLE), options, strict=True):
        row = {"id": value, "title": name}
        if name != option.label:
            row["description"] = _cut(option.label, ROW_DESCRIPTION)
        rows.append(row)
    name = LIST_BUTTON[language]
    sections = [{"title": name, "rows": rows[:MAX_ROWS]}]
    return {
        "type": "list",
        "body": {"text": body},
        "action": {"button": name, "sections": sections},
    }


def _visit(visit: Visit, language: Language) -> list[dict]:
    """The place on the map, and a button that opens Google Calendar."""
    found = []
    if visit.latitude is not None and visit.longitude is not None:
        location = {
            "latitude": str(visit.latitude),
            "longitude": str(visit.longitude),
            "name": visit.name,
            "address": say("city_centre", language),
        }
        found.append({"type": "location", "location": location})
    link = {"display_text": CALENDAR_BUTTON[language], "url": visit.calendar_url}
    found.append(
        {
            "type": "interactive",
            "interactive": {
                "type": "cta_url",
                "body": {"text": say("add_to_calendar", language)},
                "action": {"name": "cta_url", "parameters": link},
            },
        }
    )
    return found

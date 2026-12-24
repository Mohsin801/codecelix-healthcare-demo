"""Reads the body of a webhook. Unknown parts are skipped, because Meta adds new ones over time."""

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TypeVar

from pydantic import BaseModel

from app.models import Delivery

logger = logging.getLogger(__name__)
T = TypeVar("T")
# What a value of an unexpected form can raise.
UNKNOWN_FORM = (ValueError, TypeError, AttributeError, KeyError, OverflowError, OSError)

# Not a message to answer: a thumbs-up, or news about the number itself.
IGNORED = {"reaction", "system", "request_welcome", "ephemeral"}
MAX_TEXT = 4096


class IncomingMessage(BaseModel):
    id: str
    phone: str  # digits only
    sent_at: datetime
    kind: str
    text: str = ""  # typed, or the caption of a picture
    choice: str | None = None  # the value of a pressed button
    asked_in: int | None = None  # our message that the button belongs to

    @property
    def is_supported(self) -> bool:
        return self.kind in ("text", "interactive", "button")


class DeliveryUpdate(BaseModel):
    message_id: int  # our own id
    delivery: Delivery
    error: str | None = None
    at: datetime | None = None  # by the clock of Meta


class Incoming(BaseModel):
    messages: list[IncomingMessage] = []
    updates: list[DeliveryUpdate] = []


def button_id(value: str, message_id: int) -> str:
    """The button carries the id of its message, so that an old one can be recognised."""
    return f"{value}|{message_id}"


def read(body: bytes, phone_number_id: str) -> Incoming:
    """Return what was sent to our number. Meta's own test button uses another, made-up number."""
    found = Incoming()
    for changes in _each(lambda entry: entry.get("changes"), json.loads(body).get("entry")):
        for value in _each(lambda change: change.get("value"), changes):
            if (value.get("metadata") or {}).get("phone_number_id") != phone_number_id:
                continue
            found.messages += _each(_message, value.get("messages"))
            found.updates += _each(_update, value.get("statuses"))
    # Meta does not promise the order. The sort keeps it for messages of the same second.
    found.messages.sort(key=lambda message: message.sent_at)
    return found


def _each(parse: Callable[[dict], T | None], items: list | None) -> list[T]:
    """Read every part on its own, so one of an unknown form does not hide the others."""
    found = []
    for item in items or []:
        try:
            part = parse(item)
        except UNKNOWN_FORM:
            # No details, because they could hold patient text.
            logger.error("A part of a WhatsApp webhook had an unknown form and was skipped")
            continue
        if part:
            found.append(part)
    return found


def _message(raw: dict) -> IncomingMessage | None:
    kind, phone = raw.get("type") or "unsupported", raw.get("from")
    # People with a WhatsApp username may have no number here. We could not answer them.
    if kind in IGNORED or not phone or not raw.get("id"):
        return None
    message = IncomingMessage(
        id=raw["id"],
        phone=phone.lstrip("+"),
        sent_at=datetime.fromtimestamp(int(raw["timestamp"]), UTC),
        kind=kind,
    )
    try:
        _read_content(message, raw.get(kind) or {})
    except UNKNOWN_FORM:
        message.kind = "unsupported"  # the patient is asked to type, instead of no answer
    message.text = message.text.strip()[:MAX_TEXT]
    if message.is_supported and not message.text and not message.choice:
        message.kind = "unsupported"
    return message


def _read_content(message: IncomingMessage, content: dict) -> None:
    kind = message.kind
    if kind == "text":
        message.text = content.get("body") or ""
    elif kind == "button":  # a button of a template
        message.text = content.get("text") or ""
    elif kind == "interactive":
        pressed = content.get(content.get("type")) or {}
        value, _, asked_in = (pressed.get("id") or "").rpartition("|")
        if not value or not asked_in.isdigit():
            message.kind = "unsupported"
        else:
            message.choice, message.asked_in = value, int(asked_in)
    else:
        message.text = content.get("caption") or ""


def _update(raw: dict) -> DeliveryUpdate | None:
    ours, status = raw.get("biz_opaque_callback_data") or "", raw.get("status")
    if not ours.isdigit() or status not in ("sent", "delivered", "read", "failed"):
        return None
    errors = raw.get("errors") or [{}]
    error = str(errors[0].get("code", "")) or None if status == "failed" else None
    seconds = str(raw.get("timestamp") or "")
    return DeliveryUpdate(
        message_id=int(ours),
        delivery=Delivery(status),
        error=error,
        at=datetime.fromtimestamp(int(seconds), UTC) if seconds.isdigit() else None,
    )

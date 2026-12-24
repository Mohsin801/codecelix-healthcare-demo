"""Remove phone numbers, IDs and emails before any text leaves this computer."""

import re

from app.services.text import BOOKING_REFERENCE, ascii_digits

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Seven or more digits, even when split by spaces, dashes, dots or invisible marks.
# This covers phones, Emirates ID, Iqama, QID and Civil ID without knowing each format.
LONG_NUMBER = re.compile(r"[+(]*\d(?:[^\w+]{0,3}\d){6,}")
# Passport and insurance numbers mix letters and digits.
MIXED_CODE = re.compile(r"\b(?=(?:[a-z]*\d){5})[a-z0-9]{7,}\b|\b[a-z]{1,3}[ -]?\d{6,}\b", re.I)


def redact(text: str) -> str:
    text = ascii_digits(text)
    text = EMAIL.sub("[EMAIL]", text)
    text = BOOKING_REFERENCE.sub("[REFERENCE]", text)
    text = LONG_NUMBER.sub("[NUMBER]", text)
    return MIXED_CODE.sub("[NUMBER]", text)


# IDs of the three demo countries (see patient_input.py) and demo policy numbers. Phone numbers
# do not match: they have another length, or start with 0, 5 or +.
ID_NUMBER = re.compile(
    r"(?<![\d+])(?:784(?:[^\w+]{0,3}\d){12}|[12](?:[^\w+]{0,3}\d){9}|[23](?:[^\w+]{0,3}\d){10}"
    r"|DEMO[ -]?\d{8})(?!\d)",
    re.IGNORECASE,
)


def mask_number(text: str) -> str:
    """Hide every digit except the last four: 1012345678 becomes ••••••5678."""
    text = ascii_digits(text)
    to_hide = max(sum(char.isdigit() for char in text) - 4, 0)
    return re.sub(r"\d", "•", text, count=to_hide) if to_hide else text


def mask_known_phone(text: str, phone: str | None) -> str:
    """Hide this phone number wherever it is written, also as 050 123 4567 or in Arabic digits."""
    if not phone:
        return text
    end = re.sub(r"\D", "", phone)[-8:]

    def hide(found: re.Match) -> str:
        digits = re.sub(r"\D", "", ascii_digits(found.group()))
        return mask_number(found.group()) if digits.endswith(end) else found.group()

    return LONG_NUMBER.sub(hide, text)


def mask_phone(phone: str) -> str:
    """For logs: 971500000067 becomes +971*****67. Short values are hidden completely."""
    digits = re.sub(r"\D", "", phone)
    return f"+{digits[:3]}*****{digits[-2:]}" if len(digits) >= 8 else "*****"


def mask_ids(text: str) -> str:
    """Mask ID and policy numbers inside a message before it is saved. Phones stay readable."""
    return ID_NUMBER.sub(lambda found: mask_number(found.group()), ascii_digits(text))

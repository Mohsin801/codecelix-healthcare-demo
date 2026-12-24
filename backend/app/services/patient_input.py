"""Read the name and phone number a patient types. Plain code, so the LLM never sees them."""

import re

from app.services.text import ascii_digits, normalize

INTRODUCTION = re.compile(
    r"^\s*(?:my (?:full )?name is|name is|name:|i am|i'm|the name is|اسمي|إسمي|الاسم|أنا)\s*:?\s+",
    re.IGNORECASE,
)
# A message with one of these is a question or an answer to something else, not a name.
NOT_A_NAME = set(
    normalize(
        "what how when where why who which is are do does can could i my the please want need book "
        "yes no ok okay thanks thank hello hi not cancel change "
        "متى كم وين أين هل كيف شلون شنو وش ايش ليش لماذا أبي أبغى أريد عندي ممكن نعم لا شكرا إلغاء"
    ).split()
)
PHONE = re.compile(r"\+?\d(?:[^\w+]{0,3}\d){6,14}")
# Country -> (calling code, mobile number without it)
LOCAL_PHONES = {
    "AE": ("971", re.compile(r"5\d{8}")),
    "SA": ("966", re.compile(r"5\d{8}")),
    "QA": ("974", re.compile(r"[3-7]\d{7}")),
}


def looks_like_question(text: str) -> bool:
    return "?" in text or "؟" in text or bool(NOT_A_NAME & set(normalize(text).split()))


def parse_name(text: str) -> str | None:
    name = " ".join(INTRODUCTION.sub("", text).split()).strip(" .,،")
    parts = name.split(" ")
    letters_only = all(re.fullmatch(r"[^\W\d_]+(?:[.'’-][^\W\d_]*)*", part) for part in parts)
    if not 2 <= len(parts) <= 6 or len(name) > 100 or not letters_only:
        return None
    return None if looks_like_question(name) else name


def parse_phone(text: str, country: str | None) -> str | None:
    """Return the number as +971501234567, or None. A local number uses the branch's country."""
    found = PHONE.search(ascii_digits(text))
    if not found:
        return None
    digits = re.sub(r"\D", "", found.group())
    if found.group().startswith("+") or digits.startswith("00"):
        number = digits.removeprefix("00")
        return f"+{number}" if re.fullmatch(r"[1-9]\d{7,14}", number) else None
    if country not in LOCAL_PHONES:
        return None
    code, mobile = LOCAL_PHONES[country]
    number = digits.removeprefix(code) if len(digits) > 10 else digits.removeprefix("0")
    return f"+{code}{number}" if mobile.fullmatch(number) else None


# Country -> the national ID as plain digits. Only the format is checked, never the owner.
NATIONAL_IDS = {
    "AE": re.compile(r"784(?:19|20)\d{10}"),  # Emirates ID: 784, birth year, 7 digits, 1 digit
    "SA": re.compile(r"[12]\d{9}"),  # 1 = citizen, 2 = resident (Iqama)
    "QA": re.compile(r"[23]\d{10}"),  # QID: 2 or 3 is the century of birth
}
# Made up. The first two fail the real checksum and no country has the code 000 inside the last,
# so none of them can belong to a person.
DEMO_NATIONAL_IDS = {"AE": "784-1990-1234567-1", "SA": "1012345678", "QA": "29000012345"}
ID_DIGITS = re.compile(r"\d(?:[^\w+]{0,3}\d)+")


def parse_national_id(text: str, country: str | None) -> str | None:
    """Return the digits of an ID with the right format for the branch's country, or None."""
    found = ID_DIGITS.search(ascii_digits(text))
    if not found or country not in NATIONAL_IDS:
        return None
    digits = re.sub(r"\D", "", found.group())
    return digits if NATIONAL_IDS[country].fullmatch(digits) else None

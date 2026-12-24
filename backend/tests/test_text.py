import pytest

from app.models import Language
from app.services.redact import redact
from app.services.text import detect_language, normalize


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("  Hello,   WORLD! ", "hello world"),
        ("I can’t", "i cant"),
        ("أُريدُ مَوْعِداً", "اريد موعدا"),
        ("الأسنـــان", "الاسنان"),
        ("مستشفى عيادة", "مستشفي عياده"),
        ("المممم", "الم"),
        ("٠٥٠ ۱۲۳", "050 123"),
        ("و\u200fين", "وين"),
    ],
)
def test_normalize(text, expected):
    assert normalize(text) == expected


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("I need an appointment", Language.ENGLISH),
        ("أحتاج موعد", Language.ARABIC),
        ("أبي موعد مع Dr. Sara", Language.ARABIC),
        ("Where is the Riyadh branch الرياض", Language.ENGLISH),
        ("sadri y3awrni", Language.ARABIC),
        ("tomorrow at 3pm or the 7th", Language.ENGLISH),
        ("2", None),
        ("٢", None),
        ("👍", None),
    ],
)
def test_detect_language(text, language):
    assert detect_language(text) == language


@pytest.mark.parametrize(
    "secret",
    [
        "+971501234567",
        "00971 50 123 4567",
        "050-123-4567",
        "(050) 123.4567",
        "+966 5 1234 5678",
        "٠٥٠١٢٣٤٥٦٧",
        "٠٥٠ ١٢٣ ٤٥٦٧",
        "۰۵۰۱۲۳۴۵۶۷",
        "050\u200f1234567",
        "0 5 0 1 2 3 4 5 6 7",
        "784-1990-1234567-1",  # Emirates ID
        "784199012345671",
        "1012345678",  # Saudi national ID
        "2012345678",  # Iqama
        "28512345678",  # Qatar ID
        "285010112345",  # Kuwait Civil ID
        "850112345",  # Bahrain CPR
        "A1234567",  # passport
        "AB 1234567",
        "INS12345678",
        "patient@example.com",
        "CC-7K4M9XQ2",
    ],
)
@pytest.mark.parametrize("message", ["My number is {} thanks", "رقمي {} شكرا", "{}", "id:{},ok"])
def test_redact_removes_private_numbers(message, secret):
    clean = redact(message.format(secret))

    assert not any(char.isdigit() for char in clean), clean
    assert "example" not in clean
    assert "[" in clean


@pytest.mark.parametrize(
    "text",
    [
        "I have had a fever of 38.5 for 3 days",
        "my son is 7 years old, book at 10:30",
        "عندي صداع من 5 أيام",
        "appointment on Sunday please",
    ],
)
def test_redact_keeps_ordinary_text(text):
    assert redact(text) == text


def test_a_booking_reference_has_no_language():
    assert detect_language("please cancel CC-K3WM5T2X") == Language.ENGLISH
    assert detect_language("ألغي cc-k3wm5t2x") == Language.ARABIC
    assert detect_language("CC-K3WM5T2X") is None

import pytest

from app.services.patient_input import parse_name, parse_phone


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("Sara Test", "Sara Test"),
        ("my name is  Sara   Test.", "Sara Test"),
        ("I'm Sara Al-Test", "Sara Al-Test"),
        ("اسمي سالم التجريبي", "سالم التجريبي"),
        ("علي بن سالم", "علي بن سالم"),
        ("Sara", None),
        ("Sara Test 2", None),
        ("how much is it", None),
        ("when open?", None),
        ("متى تفتحون العيادة", None),
        ("no thanks", None),
        ("0501234567", None),
        ("", None),
    ],
)
def test_parse_name(text, name):
    assert parse_name(text) == name


@pytest.mark.parametrize(
    ("text", "country", "phone"),
    [
        ("0501234567", "AE", "+971501234567"),
        ("50 123 4567", "SA", "+966501234567"),
        ("my number is 050-123-4567", "AE", "+971501234567"),
        ("971501234567", "AE", "+971501234567"),
        ("3312 3456", "QA", "+97433123456"),
        ("+44 7700 900123", "AE", "+447700900123"),
        ("00966501234567", "AE", "+966501234567"),
        ("٠٥٠١٢٣٤٥٦٧", "SA", "+966501234567"),
        ("050123456", "AE", None),
        ("05012345678", "AE", None),
        ("0501234567", None, None),
        ("call me", "AE", None),
    ],
)
def test_parse_phone(text, country, phone):
    assert parse_phone(text, country) == phone

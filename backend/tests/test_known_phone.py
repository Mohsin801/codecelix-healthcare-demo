"""Staff see a phone number only after "Show", so the rest of a chat hides it."""

import pytest

from app.services.redact import mask_known_phone


@pytest.mark.parametrize(
    "written", ["+971501234567", "0501234567", "050 123-4567", "00971 50 123 4567", "٠٥٠١٢٣٤٥٦٧"]
)
def test_a_known_phone_is_hidden_however_it_is_written(written):
    hidden = mask_known_phone(f"call {written} please", "+971501234567")
    assert sum(char.isdigit() for char in hidden) == 4 and "4567" in hidden


def test_other_numbers_stay_readable():
    text = "call 0509876543, reference CC-7K4M9XQ2, 29 Dec 11:30"
    assert mask_known_phone(text, "+971501234567") == text
    assert mask_known_phone(text, None) == text

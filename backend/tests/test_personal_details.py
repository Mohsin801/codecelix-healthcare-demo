"""National ID and insurance: format checks, the mock insurer and hiding the numbers."""

import pytest

from app.models import Language
from app.services.insurance import DEMO_POLICY_NUMBER, MockInsurance, parse_policy_number
from app.services.patient_input import DEMO_NATIONAL_IDS, parse_national_id
from app.services.pms import PatientDetails
from app.services.redact import mask_ids, mask_number, redact


@pytest.mark.parametrize(
    ("text", "country", "digits"),
    [
        ("784-1990-1234567-1", "AE", "784199012345671"),
        ("my ID is 784199012345671", "AE", "784199012345671"),
        ("٧٨٤-١٩٩٠-١٢٣٤٥٦٧-١", "AE", "784199012345671"),
        ("1012345678", "SA", "1012345678"),
        ("2012345678", "SA", "2012345678"),
        ("29000012345", "QA", "29000012345"),
        ("783-1990-1234567-1", "AE", None),
        ("784-1790-1234567-1", "AE", None),
        ("784-1990-1234567", "AE", None),
        ("784-1990-1234567-12", "AE", None),
        ("3012345678", "SA", None),
        ("1012345678", "AE", None),
        ("19000012345", "QA", None),
        ("later please", "SA", None),
        ("1012345678", None, None),
    ],
)
def test_parse_national_id(text, country, digits):
    assert parse_national_id(text, country) == digits


@pytest.mark.parametrize("country", DEMO_NATIONAL_IDS)
def test_demo_ids_have_the_right_format(country):
    assert parse_national_id(DEMO_NATIONAL_IDS[country], country)


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("DEMO-12345678", "DEMO-12345678"),
        ("demo 12345678", "DEMO-12345678"),
        ("it is DEMO-١٢٣٤٥٦٧٨", "DEMO-12345678"),
        ("DEMO-1234567", None),
        ("DEMO-123456789", None),
        ("12345678", None),
    ],
)
def test_parse_policy_number(text, number):
    assert parse_policy_number(text) == number


async def test_mock_insurance():
    insurance = MockInsurance()
    assert await insurance.is_active("demo-care", DEMO_POLICY_NUMBER)
    assert not await insurance.is_active("demo-care", "DEMO-12345670")


def test_mask_number_keeps_the_last_four_digits():
    assert mask_number("784-1990-1234567-1") == "•••-••••-••••567-1"
    assert mask_number("DEMO-12345678") == "DEMO-••••5678"
    assert mask_number(mask_number("1012345678")) == "••••••5678"
    assert mask_number("12") == "12"


@pytest.mark.parametrize(
    ("text", "saved"),
    [
        ("ID 784-1990-1234567-1 thanks", "ID •••-••••-••••567-1 thanks"),
        ("هويتي ١٠١٢٣٤٥٦٧٨", "هويتي ••••••5678"),
        ("29000012345", "•••••••2345"),
        ("policy DEMO-12345678", "policy DEMO-••••5678"),
        ("call 050 123 4567", "call 050 123 4567"),
        ("call +971501234567", "call +971501234567"),
        ("+97433123456 or 00966501234567", "+97433123456 or 00966501234567"),
    ],
)
def test_mask_ids_hides_ids_but_not_phones(text, saved):
    assert mask_ids(text) == saved


@pytest.mark.parametrize("number", [*DEMO_NATIONAL_IDS.values(), DEMO_POLICY_NUMBER])
def test_redact_removes_every_id_and_policy_number(number):
    assert not any(char.isdigit() for char in redact(f"my number is {number}, ok?"))


def test_a_full_id_can_never_be_saved():
    patient = PatientDetails(
        full_name="Sara Test",
        phone="+971501234567",
        language=Language.ENGLISH,
        national_id="784-1990-1234567-1",
        insurance_number="DEMO-12345678",
    )
    assert patient.national_id == "•••-••••-••••567-1"
    assert patient.insurance_number == "DEMO-••••5678"

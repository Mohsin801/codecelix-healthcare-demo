"""Spoken words to digits, times, days and choices."""

from datetime import date, time

import pytest

from app.agents.state import ChatContext, Option, Step
from app.models import Language
from app.voice import heard
from app.voice.speech import speakable, spoken

FRIDAY, SATURDAY = date(2026, 12, 25), date(2026, 12, 26)


@pytest.mark.parametrize(
    ("said", "written"),
    [
        ("oh five oh double one two three four five six", "0501123456"),
        ("zero, five, zero, one", "0501"),
        ("صفر خمسة صفر واحد", "0501"),
        ("050 one two three four", "0501234"),
        ("seven eight four, 1990, one two three four", "78419901234"),
        ("I want two or three", "I want two or three"),
        ("half past ten", "half past ten"),
        ("two weeks", "two weeks"),
    ],
)
def test_a_row_of_spoken_digits_becomes_a_number(said, written):
    assert heard.write_digits(said) == written


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("10:30", time(10, 30)),
        ("ten thirty please", time(10, 30)),
        ("half past ten", time(10, 30)),
        ("2 p.m.", time(14)),
        ("at three", time(15)),
        ("nine in the morning", time(9)),
        ("noon", time(12)),
        ("عشر ونص", time(10, 30)),
        ("الساعة الثانية والنصف", time(14, 30)),
        ("٤:٣٠", time(16, 30)),
        ("ten fifteen", time(10, 15)),  # not ten o'clock
        ("quarter to eleven", time(10, 45)),
        ("the first one", None),
        ("what do you have", None),
    ],
)
def test_times(said, expected):
    assert heard.find_time(said) == expected


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("Friday", FRIDAY),
        ("on the 26th", SATURDAY),
        ("the twenty fifth", FRIDAY),
        ("السبت", SATURDAY),
        ("Monday", None),
        ("whenever", None),
    ],
)
def test_days(said, expected):
    assert heard.find_day(said, [FRIDAY, SATURDAY]) == expected


@pytest.mark.parametrize(
    "said", ["yes", "Yes please.", "okay", "sure, go ahead", "that is correct", "نعم", "نعم أكد"]
)
def test_only_a_clear_yes_books(said):
    assert heard.choice(said, Step.CONFIRM, [], 0) == "confirm:yes"


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("no", "confirm:no"),
        ("I'm not sure", "confirm:no"),
        ("don't book it", "confirm:no"),
        ("لا", "confirm:no"),
        ("yes, but the name is wrong", "confirm:edit"),
        ("correct the name", "confirm:edit"),
        ("another time please", "hold:other"),
        ("okay cancel", "confirm:cancel"),
        ("is that okay", None),
        ("what is the price", None),
        ("um", None),
    ],
)
def test_anything_else_does_not_book(said, expected):
    assert heard.choice(said, Step.CONFIRM, [], 0) == expected


def test_the_second_one_counts_from_what_was_read_out():
    options = [Option(value=f"slot:{n}", label=str(n)) for n in range(9)]
    assert heard.choice("the second one", Step.TIME, options, 3) == "slot:4"
    assert heard.choice("a later one", Step.TIME, options, 3) == "page:next"


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("the second one", "day:2026-12-27"),  # not the 2nd of January
        ("January second", "day:2027-01-02"),
        ("the 2nd", "day:2027-01-02"),
        ("Saturday the 2nd of January", "day:2027-01-02"),
        ("the twenty seventh", "day:2026-12-27"),
        ("الثاني", "day:2026-12-27"),
    ],
)
def test_the_second_day_is_not_the_second_of_the_month(said, expected):
    days = ("2026-12-26", "2026-12-27", "2026-12-28", "2027-01-02")
    options = [Option(value=f"day:{day}", label=day) for day in days]
    assert heard.choice(said, Step.DAY, options, 0) == expected


def test_two_departments_in_one_answer_are_asked_again():
    options = [
        Option(value="specialty:dental", label="Dentistry"),
        Option(value="specialty:pediatrics", label="Pediatrics"),
    ]
    assert heard.choice("a dentist", Step.SPECIALTY, options, 0) == "specialty:dental"
    assert heard.choice("dentist for my child", Step.SPECIALTY, options, 0) is None


@pytest.mark.parametrize("said", ["no", "no thanks, that's all", "thank you, bye", "لا شكراً"])
def test_goodbyes(said):
    assert heard.said_goodbye(said)


@pytest.mark.parametrize("said", ["okay", "no I need a dentist", "is it good", "hello"])
def test_not_a_goodbye(said):
    assert not heard.said_goodbye(said)


@pytest.mark.parametrize(
    ("said", "wants"),
    [
        ("I'd like to book an appointment", True),
        ("I need a dentist in Dubai", True),
        ("I want an appointment for my son", True),
        ("أبغى أحجز موعد أسنان", True),
        ("cancel my appointment", False),
        ("how much does a dentist cost", False),
        ("how do I book an appointment", False),
    ],
)
def test_who_wants_to_book(said, wants):
    assert heard.wants_booking(said) is wants


def test_wishes_in_the_first_sentence():
    assert heard.wishes("I need a skin doctor in Riyadh") == ("dermatology", "riyadh")
    assert heard.wishes("I need a doctor") == (None, None)


def test_the_name_without_the_words_around_it():
    assert heard.clean_name("Yes, it's Sara Test please.") == "Sara Test"


def test_numbers_and_references_are_said_slowly_and_links_not_at_all():
    text = (
        "Call 998. Reference: CC-AB12CD34\nMap: https://maps.example/dubai\nDr. Fake (Dubai time)"
    )
    said = speakable(text)
    assert "9 9 8" in said and "C C, A B 1 2, C D 3 4" in said
    assert "http" not in said and "Doctor Fake, Dubai time." in said


def test_only_three_times_are_read_out():
    options = [Option(value=f"slot:{n}", label=f"{n}:00 PM") for n in range(1, 6)]
    context = ChatContext(step=Step.TIME, options=options)
    assert "1:00 PM, 2:00 PM, or 3:00 PM." in spoken("Free:", context, Language.ENGLISH)
    context.page = 3
    assert spoken("Free:", context, Language.ENGLISH) == "Free: 4:00 PM, or 5:00 PM."

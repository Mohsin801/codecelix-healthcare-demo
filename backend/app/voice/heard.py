"""Understands what a caller said. Plain code, so names and phone numbers never reach the LLM.

A speech recogniser writes "ten thirty", "10:30" or "عشر ونص" for the same thing, and callers answer
in whole sentences. The website and WhatsApp keep their own, stricter rules (agents/rules.py).
"""

import re
from datetime import date, datetime, time

from app.agents.state import Option, Step
from app.services.patient_input import LOCAL_PHONES, parse_phone
from app.services.pms import SlotInfo
from app.services.text import ascii_digits, normalize


def _words(text: str) -> set[str]:
    return {normalize(word) for word in text.split()}


# Digits, one by one

_DIGIT_WORDS = {
    0: "zero oh o صفر",
    1: "one واحد",
    2: "two اثنين اثنان ثنين اتنين",
    3: "three ثلاثة ثلاث تلاتة",
    4: "four أربعة أربع اربعه",
    5: "five خمسة خمس",
    6: "six ستة ست",
    7: "seven سبعة سبع",
    8: "eight ثمانية ثمان ثمانيه تمانية",
    9: "nine تسعة تسع",
}
DIGITS = {word: str(digit) for digit, words in _DIGIT_WORDS.items() for word in _words(words)}
REPEATS = {"double": 2, "triple": 3}
SPOKEN_RUN = 4  # fewer digit words in a row can be a time or a choice, such as "two or three"


def write_digits(text: str) -> str:
    """Turn a row of spoken digits into a number: "oh five oh, double one" becomes "05011".

    It runs before anything is saved or sent, so the masking of IDs and phones also finds them.
    """
    parts = re.split(r"([^\w]+)", ascii_digits(text))
    result: list[str] = []
    run: list[str] = []  # the original parts of the row that is being read
    digits, spoken, times = "", 0, 1

    def finish() -> None:
        nonlocal digits, spoken, times
        kept = []
        while run and not run[-1].strip(" ,.-"):  # the space after the row
            kept.insert(0, run.pop())
        result.append(digits if spoken >= SPOKEN_RUN and times == 1 else "".join(run))
        result.extend(kept)
        run.clear()
        digits, spoken, times = "", 0, 1

    for part in parts:
        word = normalize(part)
        if word in DIGITS:
            digits += DIGITS[word] * times
            spoken += times
            times = 1
        elif word in REPEATS:
            times = REPEATS[word]
        elif word.isdigit():
            digits += word * times
            times = 1
        elif not (run and part and not part.strip(" ,.-")):
            if run:
                finish()
            result.append(part)
            continue
        run.append(part)
    if run:
        finish()
    return "".join(result)


def only_digits(text: str) -> str:
    return re.sub(r"\D", "", write_digits(text))


# Yes and no

YES = _words(
    "yes yeah yep yup correct confirm confirmed absolutely perfect book ahead "
    "نعم ايوه ايوا اي أكيد أكد احجز احجزه احجزها"
)
MAYBE_YES = _words("ok okay sure right fine good تمام اوكي صح زين طيب")
NO = _words(
    "no nope not dont wrong wait stop cancel change different other another but "
    "لا مو مب غلط لحظة غير إلغاء ألغي الغي آخر اخرى"
)
FILLER = _words("that thats is it its please do yes me")
YES_MAX_WORDS = 8
STOP = _words("cancel stop forget إلغاء ألغي الغي توقف")
DETAILS = _words("details name number phone mobile بياناتي البيانات الاسم اسمي الرقم رقمي الجوال")
OTHER_TIME = _words("time day date hour وقت الوقت يوم اليوم موعد الموعد ساعة")


QUESTION = _words("is are was what which who when how can could did do does will هل كيف متى ما")


def said_yes(text: str) -> bool:
    """A clear yes. "Yes, but the name is wrong" is not one, and nothing is booked."""
    words = normalize(text).split()
    if not words or len(words) > YES_MAX_WORDS or words[0] in QUESTION:
        return False
    if (NO | DETAILS | OTHER_TIME) & set(words):  # "correct the name"
        return False
    return (
        bool(YES & set(words)) or bool(MAYBE_YES & set(words)) and set(words) <= MAYBE_YES | FILLER
    )


def said_no(text: str) -> bool:
    words = normalize(text).split()
    return 0 < len(words) <= YES_MAX_WORDS and bool(NO & set(words)) and words[0] not in YES


DONE = _words(
    "no nothing all done bye goodbye thanks thank thats لا خلاص بس شكرا شكراً السلامة باي مشكور"
)
DONE_WITH = _words("that is it else you im good ok okay great for now your help very much مع لك")


def said_goodbye(text: str) -> bool:
    """ "No thanks, that's all": only words of a farewell, and at least one clear one."""
    words = set(normalize(text).split())
    return bool(words & DONE) and words <= DONE | DONE_WITH


# Times

HOURS = {
    word: hour
    for hour, words in {
        1: "one واحدة الواحدة وحدة",
        2: "two ثنتين الثانية اثنين",
        3: "three ثلاث ثلاثة الثالثة",
        4: "four أربع أربعة الرابعة",
        5: "five خمس خمسة الخامسة",
        6: "six ست ستة السادسة",
        7: "seven سبع سبعة السابعة",
        8: "eight ثمان ثمانية الثامنة",
        9: "nine تسع تسعة التاسعة",
        10: "ten عشر عشرة العاشرة",
        11: "eleven احدعش الحادية",
        12: "twelve noon midday اثنعش اثناعش",
    }.items()
    for word in _words(words)
}
HALF = _words("thirty half نص ونص نصف ونصف النصف والنصف")
# The clinic has no such times, but "ten fifteen" must not become ten o'clock.
QUARTER = _words("quarter fifteen ربع وربع والربع الربع")
OTHER_MINUTES = {
    word: minutes
    for minutes, words in {
        20: "twenty ثلث وثلث والثلث",
        40: "forty",
        45: "fortyfive",
        50: "fifty",
    }.items()
    for word in _words(words)
}
BEFORE = _words("to before الا")
AFTERNOON = _words("pm afternoon evening noon midday ظهرا الظهر عصرا العصر مساء المساء")
MORNING = _words("am morning صباحا الصبح الصباح صباح")
CLOCK = re.compile(r"\b(\d{1,2})(?:\s*[:.]\s*|\s+)([0-5]\d)\b")
HOUR = re.compile(r"\b(\d{1,2})\b")


_NOT_AN_HOUR = re.compile(
    r"\b(first|second|third|last|other|another|this|that|later|earlier|next|the|a) one\b",
    re.IGNORECASE,
)


def find_time(text: str) -> time | None:
    """Read "10:30", "half past ten", "2 p.m." or "عشر ونص". Clinic hours are 9 to 5, so a small
    hour without "morning" means the afternoon."""
    text = _NOT_AN_HOUR.sub(r"\1", text)
    text = re.sub(r"\b([ap])\.?\s?m\b\.?", r"\1m", ascii_digits(text), flags=re.IGNORECASE)
    words = normalize(text).split()
    spoken_minutes = _minutes(set(words))
    if clock := CLOCK.search(text):
        hour, minute = int(clock[1]), int(clock[2])
    elif number := HOUR.search(text):
        hour, minute = int(number[1]), spoken_minutes
    else:
        hour = next((HOURS[word] for word in words if word in HOURS), None)
        minute = spoken_minutes
    if hour is None or hour > 23:
        return None
    if QUARTER & set(words) and BEFORE & set(words):
        hour, minute = hour - 1 or 12, 45
    if hour < 12 and (AFTERNOON & set(words) or (hour < 8 and not MORNING & set(words))):
        hour += 12
    return time(hour, minute)


def _minutes(words: set[str]) -> int:
    if words & HALF:
        return 30
    if words & QUARTER:
        return 15
    return next((OTHER_MINUTES[word] for word in words if word in OTHER_MINUTES), 0)


def part_of_day(text: str) -> str | None:
    words = set(normalize(text).split())
    if words & AFTERNOON:
        return "afternoon"
    return "morning" if words & MORNING else None


# Days

_WEEKDAYS = (
    "monday mon الاثنين الإثنين اثنين",
    "tuesday tue الثلاثاء ثلاثاء",
    "wednesday wed الأربعاء أربعاء الاربعا",
    "thursday thu الخميس خميس",
    "friday fri الجمعة جمعة",
    "saturday sat السبت سبت",
    "sunday sun الأحد أحد الاحد",
)
WEEKDAYS = {word: day for day, words in enumerate(_WEEKDAYS) for word in _words(words)}
_ONES = "first second third fourth fifth sixth seventh eighth ninth".split()
_TEENS = (
    "tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth "
    "nineteenth"
).split()
ORDINALS = {word: number for number, word in enumerate([*_ONES, *_TEENS, "twentieth"], start=1)}
ORDINALS |= {f"twenty {word}": 20 + number for number, word in enumerate(_ONES, start=1)}
ORDINALS |= {"thirtieth": 30, "thirty first": 31}


def find_day(text: str, days: list[date]) -> date | None:
    """The offered day that the caller means, by weekday or by date."""
    clean = normalize(text)
    number = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\b", clean)
    wanted = int(number[1]) if number else None
    if wanted is None:  # the longest first, so "twenty first" is not "first"
        spoken = sorted(ORDINALS, key=len, reverse=True)
        wanted = next((ORDINALS[word] for word in spoken if re.search(rf"\b{word}\b", clean)), None)
    same_date = [day for day in days if day.day == wanted]
    weekday = next((WEEKDAYS[word] for word in clean.split() if word in WEEKDAYS), None)
    if weekday is None:
        return same_date[0] if same_date else None
    # "Saturday the 2nd": the week after can be offered too. The number may also be a time.
    fitting = [day for day in days if day.weekday() == weekday]
    return next((day for day in fitting if day in same_date), fitting[0] if fitting else None)


MONTHS = _words(
    "january february march april may june july august september october november december"
)

# Choices

_SAME = {
    "specialty:general": "general gp doctor checkup عام العام باطنية",
    "specialty:dental": "dentist dental dentistry teeth tooth أسنان الأسنان سنون اسناني",
    "specialty:dermatology": "dermatology dermatologist skin جلدية الجلدية بشرة",
    "specialty:cosmetic": "cosmetic beauty aesthetic تجميل التجميل التجميلي تجميلي",
    "specialty:pediatrics": "pediatrics pediatric pediatrician paediatrics children kids child "
    "أطفال الأطفال طفل طفلي",
    "branch:dubai": "dubai دبي",
    "branch:riyadh": "riyadh الرياض رياض",
    "branch:doha": "doha الدوحة دوحة",
    "symptom:tooth": "tooth teeth gum toothache سني أسناني ضرسي",
    "symptom:skin": "skin rash acne طفح حبوب جلدي",
    "symptom:cold": "fever cough cold flu حرارة سعال زكام كحة",
    "symptom:stomach": "stomach stomachache tummy معدة معدتي بطني",
    "age:adult": "adult me myself i im wife husband mother father "
    "بالغ أنا لي كبير زوجتي زوجي أمي أبوي",
    "age:child": "child kid baby son daughter boy girl infant طفل طفلي ابني ولدي بنتي ابنتي",
    "page:next": "more other others another later else أخرى ثانية غيرها",
    "page:days": "day يوم",
}
SAME = {value: _words(words) for value, words in _SAME.items()}
_POSITIONS = (
    "first earliest soonest الأول الأولى أول",
    "second الثاني الثانية",
    "third الثالث الثالثة",
)
POSITIONS = [_words(words) for words in _POSITIONS]


def _choose(text: str, options: list[Option]) -> str | None:
    """The only option whose words were said. With two or none, the caller is asked again."""
    said = set(normalize(text).split())
    clean = normalize(text)
    options = [option for option in options if option.value != "symptom:other"]
    for option in options:
        if clean and clean == normalize(option.label):
            return option.value
    found = [o.value for o in options if said & SAME.get(o.value, set())]
    if not found:
        ignore = _words("a an the or and i my it more few since no of")
        found = [o.value for o in options if said & (_words(o.label) - ignore)]
    if len(found) > 1 and "specialty:general" in found:
        found.remove("specialty:general")  # "a skin doctor"
    return found[0] if len(found) == 1 else None


def choice(text: str, step: Step | None, options: list[Option], spoken: int) -> str | None:
    """The button that the caller means at a question with fixed answers. `spoken` is the number
    of the first option that was read out, for answers like "the second one"."""
    if step == Step.CONFIRM:
        return _confirm(text)
    said = set(normalize(text).split())
    if step == Step.DAY and not (set().union(*POSITIONS) & said and not said & MONTHS):
        days = {date.fromisoformat(o.value[4:]): o.value for o in options if o.value[:4] == "day:"}
        if day := find_day(text, list(days)):
            return days[day]
    if step in (Step.SPECIALTY, Step.BRANCH, Step.SYMPTOM, Step.AGE) and (
        value := _choose(text, options)
    ):
        return value
    if step == Step.TIME:
        if said & SAME["page:days"]:
            return "page:days"
        if find_time(text) is None and said & SAME["page:next"]:
            return "page:next"
    if step in (Step.SPECIALTY, Step.BRANCH, Step.DAY, Step.TIME):
        for offset, words in enumerate(POSITIONS):
            # In Arabic "the second" is also two o'clock.
            clear = words - set(HOURS) if step == Step.TIME else words
            if said & clear and spoken + offset < len(options):
                return options[spoken + offset].value
    return None


def _confirm(text: str) -> str | None:
    if said_yes(text):
        return "confirm:yes"
    words = set(normalize(text).split())
    if len(words) > YES_MAX_WORDS:
        return None
    if words & STOP:
        return "confirm:cancel"
    if words & DETAILS:
        return "confirm:edit"
    if words & OTHER_TIME:
        return "hold:other"
    return "confirm:no" if said_no(text) else None


def slot_at(text: str, slots: list[SlotInfo]) -> SlotInfo | None:
    wanted = find_time(text)
    return next((slot for slot in slots if _clock(slot.start_local) == wanted), None)


def _clock(moment: datetime) -> time:
    return time(moment.hour, moment.minute)


# A first sentence such as "I need a dentist in Dubai"

_WANTS_BOOKING = re.compile(
    r"\b(?:book|make|need|want|like|get|schedule|have|see)\b.*\b(?:appointment|booking|visit|doctor|"
    r"dentist|dermatologist|pediatrician)\b"
    r"|(?:احجز|حجز|ابي|ابغي|ابغا|اريد|بدي|ودي)(?: \w+){0,4} (?:موعد|موعدا|دكتور|طبيب|حجز|اسنان)"
)
_NOT_A_BOOKING = _words(
    "how what when where why who cost much price cancel change move reschedule already can "
    "كيف كم متى وين اين ليش الغاء الغي تغيير اغير موعدي"
)


def wants_booking(text: str) -> bool:
    clean = normalize(text)
    if re.search(r"\bmy (?:appointment|booking|visit)\b", clean):
        return False
    return bool(_WANTS_BOOKING.search(clean)) and not _NOT_A_BOOKING & set(clean.split())


def wishes(text: str) -> tuple[str | None, str | None]:
    """The department and the branch that were named, if any."""
    said = set(normalize(text).split())

    def named(kind: str) -> str | None:
        found = [v for v, words in SAME.items() if v.startswith(kind) and said & words]
        if len(found) > 1 and "specialty:general" in found:
            found.remove("specialty:general")
        # "I need a doctor" names no department.
        if found == ["specialty:general"] and not said & (SAME["specialty:general"] - {"doctor"}):
            found = []
        return found[0].partition(":")[2] if len(found) == 1 else None

    return named("specialty:"), named("branch:")


# Phone numbers


def phone_number(digits: str, country: str | None) -> str | None:
    """Also with the calling code of another branch's country."""
    if digits.startswith("00"):
        digits = digits[2:]
    for code, _ in LOCAL_PHONES.values():
        if digits.startswith(code):
            return next(
                (
                    p
                    for c, (own, _) in LOCAL_PHONES.items()
                    if own == code and (p := parse_phone(digits, c))
                ),
                None,
            )
    return parse_phone(digits, country)


def phone_length(digits: str, country: str | None) -> int:
    """How many digits this number has when it is complete."""
    if digits.startswith("00"):
        return 2 + phone_length(digits[2:], country)
    for owner, (code, _) in LOCAL_PHONES.items():
        if digits.startswith(code):
            return 3 + (8 if owner == "QA" else 9)
    if country == "QA":
        return 8
    return 10 if digits.startswith("0") else 9


# Names

_BEFORE_NAME = re.compile(
    r"^\s*(?:(?:yes|yeah|sure|okay|ok|well|um|uh|نعم|طيب)[\s,.]+)*"
    r"(?:it is|it's|its|this is|the patient is|(?:his|her|the patient's|the) name(?:'s| is)|"
    r"اسمه|اسمها|هو|هي)?\s*",
    re.IGNORECASE,
)
_AFTER_NAME = re.compile(
    r"[\s,.]*(?:please|thanks|thank you|من فضلك|لو سمحت|شكرا|شكراً)?[\s,.]*$", re.I
)


def clean_name(text: str) -> str:
    return _AFTER_NAME.sub("", _BEFORE_NAME.sub("", text, count=1))

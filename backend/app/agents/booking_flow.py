"""Symptom intake and booking, one question at a time. Plain code: no LLM is used here.

ask() looks at what is still missing and returns the next question. answer() stores a pressed
button and typed() stores typed text; both then ask again until the booking is saved.
"""

import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.agents import replies
from app.agents.change_booking import ChangeBooking
from app.agents.replies import label, name_of, say, text_for
from app.agents.rules import SYMPTOMS
from app.agents.state import Card, CardWords, ChatContext, Notice, Option, Step, Visit
from app.models import Channel, Language
from app.services.booking import BookingError, BookingService, ReservationExpired
from app.services.calendar import google_calendar_url
from app.services.insurance import DEMO_POLICY_NUMBER, InsuranceVerifier, parse_policy_number
from app.services.patient_input import (
    DEMO_NATIONAL_IDS,
    looks_like_question,
    parse_name,
    parse_national_id,
    parse_phone,
)
from app.services.pms import BranchInfo, NewBooking, PatientDetails, SlotInfo, SpecialtyInfo
from app.services.redact import mask_number, redact
from app.services.text import normalize
from app.voice import heard

MAX_DAYS = 7
SPOKEN_CHOICES = 3  # how many days or times are read out on a call
TIMES_PER_PAGE = 8  # plus "more times" and "another day" makes 10, the limit of a WhatsApp list
TODAY = {normalize(word) for word in ("today", "اليوم")}
TOMORROW = {normalize(word) for word in ("tomorrow", "غدا", "غداً", "بكرة", "باجر")}


@dataclass
class Reply:
    text: str
    options: list[Option] = field(default_factory=list)
    notice: Notice | None = None
    card: Card | None = None
    visit: Visit | None = None  # only on WhatsApp
    held_slot: int | None = None  # this reply tells the patient that a hold has started


def buttons(language: Language, *values: str) -> list[Option]:
    return [Option(value=value, label=label(value, language)) for value in values]


class BookingFlow:
    def __init__(
        self,
        booking: BookingService,
        insurance: InsuranceVerifier,
        branches: list[BranchInfo],
        session_id: uuid.UUID,
        channel: Channel,
        language: Language,
        context: ChatContext,
        phone: str | None = None,
    ) -> None:
        self.booking = booking
        self.insurance = insurance
        self.providers = {provider.code: provider for provider in insurance.providers()}
        self.branches = {branch.code: branch for branch in branches}
        self.specialties = {s.code: s for branch in branches for s in branch.specialties}
        self.session_id = session_id
        self.channel = channel
        self.language = language
        self.context = context
        self.phone = phone  # known on WhatsApp, so it is not asked there
        self.on_whatsapp = channel == Channel.WHATSAPP
        self.on_call = channel == Channel.VOICE
        self.change = ChangeBooking(self)

    # What the patient told us

    async def set_wishes(self, specialty: str | None, branch: str | None) -> None:
        """Store what the LLM understood. A new wish replaces an old one."""
        context = self.context
        if context.changing:
            await self.leave()
        if context.step == Step.SYMPTOM:  # the patient moved on from the symptom question
            context.step = None
        new_specialty = specialty and specialty != context.specialty
        new_branch = branch and branch != context.branch
        if new_specialty or new_branch:
            await self._drop_slot()
            context.day = None
        if new_specialty:
            context.specialty = specialty
            context.routing_explained = False
        if new_branch:
            self._set_branch(branch)

    async def answer(self, value: str) -> Reply:
        """Store a pressed button. The caller has checked that the button was offered."""
        context = self.context
        kind, _, choice = value.partition(":")
        if kind in ("visit", "change"):
            return await self.change.answer(value)
        if value == "symptom:other":
            return self.question(Step.SYMPTOM, "describe_symptom", [])
        if kind == "symptom":
            context.reason = label(value, Language.ENGLISH)  # for the doctor
            context.specialty = SYMPTOMS[choice]
        elif kind == "duration":
            context.duration = choice
        elif kind == "age":
            context.age = choice
            if choice == "child" and context.specialty == "general":
                context.specialty = "pediatrics"
        elif kind == "specialty":
            context.specialty = choice
        elif kind == "branch":
            self._set_branch(choice)
        elif kind == "day":
            context.day, context.page = choice, 0
        elif value == "page:next":
            context.page += SPOKEN_CHOICES if self.on_call else 1
        elif value == "page:days":
            context.day, context.page = None, 0
        elif kind == "slot":
            return await self._reserve(int(choice))
        elif value == "national_id:demo":
            context.national_id = mask_number(DEMO_NATIONAL_IDS[context.country])
        elif kind == "insurance":
            context.insurance, context.insurance_number = choice, None
        elif value == "policy:demo":
            return await self._check_insurance(DEMO_POLICY_NUMBER)
        elif value == "confirm:yes":
            return await self._book()
        elif value == "confirm:edit":
            context.full_name = context.phone = context.national_id = None
            context.phone_part = ""
            context.insurance = context.insurance_number = None
        elif value == "confirm:cancel":
            return await self.stop()
        return await self.ask()

    async def typed(self, text: str) -> Reply | None:
        """Read typed text as the answer to the current question, or return None."""
        context = self.context
        if self.on_call and (reply := await self._heard(text)):
            return reply
        if context.step == Step.DURATION and not looks_like_question(text):
            context.duration = redact(text.strip())[:100]
            return await self.ask()
        if context.step == Step.NAME and (name := parse_name(text)):
            context.full_name = name
            return await self.ask()
        if context.step == Step.PHONE and (phone := parse_phone(text, context.country)):
            context.phone = phone
            return await self.ask()
        if context.step == Step.NATIONAL_ID and (
            national_id := parse_national_id(text, context.country)
        ):
            context.national_id = mask_number(national_id)
            return await self.ask()
        if context.step == Step.INSURANCE_NUMBER and (number := parse_policy_number(text)):
            return await self._check_insurance(number)
        if context.step == Step.DAY and (day := self._today_or_tomorrow(text)):
            offered = f"day:{day.isoformat()}"
            if offered in [option.value for option in context.options]:
                return await self.answer(offered)
            return await self.ask()
        return None

    async def _heard(self, text: str) -> Reply | None:
        """What only a caller says: a time in words, or a number with pauses in it."""
        context = self.context
        if context.step == Step.TIME:
            slots = await self._slots_of_the_day()
            if slot := heard.slot_at(text, slots):
                return await self._reserve(slot.slot_id)
            if heard.find_time(text):
                return await self.ask(self.say("time_not_free"))
            if part := heard.part_of_day(text):
                fitting = [
                    i
                    for i, slot in enumerate(slots)
                    if (slot.start_local.hour < 12) == (part == "morning")
                ]
                if not fitting:
                    return await self.ask(self.say("time_not_free"))
                context.page = fitting[0]
                return await self.ask()
        if context.step == Step.NAME and (name := parse_name(heard.clean_name(text))):
            context.full_name = name
            return await self.ask()
        if context.step == Step.PHONE and (digits := heard.only_digits(text)):
            number = context.phone_part + digits
            context.phone_part = ""
            if phone := heard.phone_number(number, context.country):
                context.phone = phone
                return await self.ask()
            if len(number) < heard.phone_length(number, context.country):  # only a pause
                context.phone_part = number
                return self.question(Step.PHONE, "phone_part", [], digits=number)
            return await self.ask(self.say("invalid_phone"))
        return None

    async def not_confirmed(self) -> Reply:
        """The caller said no to the read back. Nothing is saved, and the time stays held."""
        return self.question(Step.CONFIRM, "not_confirmed", self.context.options)

    async def _slots_of_the_day(self) -> list[SlotInfo]:
        specialty, branch = (
            self.specialties[self.context.specialty],
            self.branches[self.context.branch],
        )
        slots = await self.booking.list_free_slots(specialty.id, branch.id)
        return [s for s in slots if s.start_local.date().isoformat() == self.context.day]

    async def start_booking(self) -> Reply:
        if self.context.changing:
            await self.leave()
        if self.context.step == Step.SYMPTOM:
            self.context.step = None
        return await self.ask()

    async def start_symptoms(self) -> Reply:
        await self.leave()
        self.context.step = Step.SYMPTOM
        return await self.ask()

    async def renew_hold(self) -> Reply:
        """The 5 minutes ended. Hold the same time again if nobody else has taken it."""
        return await self._reserve(self.context.slot_id)

    async def choose_other_time(self) -> Reply:
        await self._drop_slot()
        return await self.ask()

    async def stop(self) -> Reply:
        text = "kept" if self.context.changing else "stopped"
        await self.leave()
        return self.reply(text, "action:book", "action:staff")

    async def leave(self) -> None:
        """Forget the open question and free a held time."""
        await self._drop_slot()
        self._replace_context(self.context.start_over())

    async def pause(self) -> None:
        """Give up a held time and the open question, but keep the details for staff to read."""
        await self._drop_slot()
        self.context.step = self.context.changing = None

    # The next question

    async def ask(self, *before: str, notice: Notice | None = None) -> Reply:
        """Return the next question. `before` is said first, such as an error message."""
        question = await self._next_question()
        self.context.options = question.options
        return replace(question, text="\n".join([*before, question.text]), notice=notice)

    async def _next_question(self) -> Reply:
        context, language = self.context, self.language
        if context.changing:
            return await self.change.question()
        if context.step == Step.SYMPTOM and not context.reason:
            offered = [code for code, dept in SYMPTOMS.items() if dept in self.specialties]
            values = [f"symptom:{code}" for code in (*offered, "other")]
            return self.question(Step.SYMPTOM, "ask_symptom", buttons(language, *values))
        if context.reason and not context.duration:
            values = ("duration:today", "duration:days", "duration:week", "duration:month")
            return self.question(Step.DURATION, "ask_duration", buttons(language, *values))
        if context.reason and not context.age:
            if context.specialty == "pediatrics":
                context.age = "child"
            else:
                values = buttons(language, "age:adult", "age:child")
                return self.question(Step.AGE, "ask_age", values)
        if not context.specialty:
            branch = self.branches.get(context.branch)
            offered = branch.specialties if branch else self.specialties.values()
            return self.question(
                Step.SPECIALTY, "ask_specialty", self._choices("specialty", offered)
            )

        specialty = self.specialties[context.specialty]
        intro = []
        if context.reason and not context.routing_explained:
            context.routing_explained = True
            intro.append(self.say("routing", specialty=name_of(specialty, language)))
        if context.branch and not self._offers(self.branches[context.branch], specialty):
            intro.append(
                say(
                    "not_at_branch",
                    language,
                    specialty=name_of(specialty, language),
                    branch=name_of(self.branches[context.branch], language),
                )
            )
            context.branch = None
        question = await self.slot_question(specialty) or await self._details_question()
        return replace(question, text="\n".join([*intro, question.text]))

    async def slot_question(self, specialty: SpecialtyInfo) -> Reply | None:
        context, language = self.context, self.language
        if not context.branch:
            offering = [b for b in self.branches.values() if self._offers(b, specialty)]
            return self.question(Step.BRANCH, "ask_branch", self._choices("branch", offering))
        if context.slot_id:
            return None

        branch = self.branches[context.branch]
        slots = await self.booking.list_free_slots(specialty.id, branch.id)
        if not slots:
            context.branch = None
            others = [b for b in self.branches.values() if self._offers(b, specialty)]
            options = self._choices("branch", [b for b in others if b.id != branch.id])
            options += buttons(language, "action:staff")
            context.step = Step.BRANCH
            return Reply(say("no_slots", language, branch=name_of(branch, language)), options)

        by_day: dict[str, list[SlotInfo]] = {}
        for slot in slots:
            by_day.setdefault(slot.start_local.date().isoformat(), []).append(slot)
        if context.day not in by_day:
            context.day = None
            options = [
                Option(value=f"day:{day}", label=self._day_label(day))
                for day in list(by_day)[:MAX_DAYS]
            ]
            return self.question(Step.DAY, "ask_day", options)
        return self._time_question(by_day[context.day])

    def _time_question(self, slots: list[SlotInfo]) -> Reply:
        context, language = self.context, self.language
        per_page = SPOKEN_CHOICES if self.on_call else TIMES_PER_PAGE
        start = context.page if self.on_call else context.page * per_page
        if start >= len(slots):  # the last page emptied since it was offered
            context.page = start = 0
        # A caller may name any time of the day, not only one that was read out.
        page = slots if self.on_call else slots[start : start + per_page]
        options = [
            Option(
                value=f"slot:{slot.slot_id}", label=replies.time_label(slot.start_local, language)
            )
            for slot in page
        ]
        more = ["page:next"] if start + per_page < len(slots) else []
        options += buttons(language, *more, "page:days")
        day = self._day_label(context.day)
        return self.question(Step.TIME, "ask_time", options, day=day)

    async def _details_question(self) -> Reply:
        context, language = self.context, self.language
        if not context.full_name:
            return self.question(Step.NAME, "ask_name", [])
        context.phone = context.phone or self.phone
        if not context.phone:
            return self.question(Step.PHONE, "ask_phone", [])
        if not context.national_id and not self.on_call:  # never asked by voice
            id_name = replies.ID_NAMES[context.country][language]
            demo = buttons(language, "national_id:demo")
            return self.question(Step.NATIONAL_ID, "ask_national_id", demo, id_name=id_name)
        if not context.insurance and not self.on_call:
            options = self._choices("insurance", self.providers.values())
            options += buttons(language, "insurance:none")
            return self.question(Step.INSURANCE, "ask_insurance", options)
        if context.insurance not in (None, "none") and not context.insurance_number:
            options = buttons(language, "policy:demo", "insurance:none")
            return self.question(Step.INSURANCE_NUMBER, "ask_insurance_number", options)
        slot = await self.booking.pms.get_slot(context.slot_id)
        question = self.question(
            Step.CONFIRM,
            "ask_confirm",
            buttons(language, "confirm:yes", "confirm:edit", "confirm:cancel"),
            **self._patient(),
            **self._words(slot, language),
        )
        return replace(question, card=self._card("summary", question.text, slot))

    async def _check_insurance(self, number: str) -> Reply:
        context = self.context
        if await self.insurance.is_active(context.insurance, number):
            context.insurance_number = mask_number(number)
            text = self.say("insurance_active")
            return await self.ask(text, notice=Notice.INSURANCE_ACTIVE)
        context.insurance = None
        text = self.say("insurance_inactive")
        return await self.ask(text, notice=Notice.INSURANCE_INACTIVE)

    # Reserving and booking, with the same rules as the REST endpoints

    async def _reserve(self, slot_id: int) -> Reply:
        try:
            await self.booking.reserve(slot_id, self.session_id)
        except BookingError as error:
            return await self.ask_for_another_time(error)
        self.context.slot_id = slot_id
        reply = await self.ask(self.say("held"))
        reply.held_slot = slot_id
        return reply

    async def _book(self) -> Reply:
        context = self.context
        provider = self.providers.get(context.insurance)
        new = NewBooking(
            slot_id=context.slot_id,
            session_id=self.session_id,
            channel=self.channel,
            reason=self._reason(),
            patient=PatientDetails(
                full_name=context.full_name,
                phone=context.phone,
                language=self.language,
                national_id=context.national_id,
                insurance_provider=provider.name_en if provider else None,
                insurance_number=context.insurance_number,
            ),
        )
        try:
            try:
                booking = await self.booking.book(new)
            except ReservationExpired:
                # The patient was slow, but the time may still be free.
                await self.booking.reserve(context.slot_id, self.session_id)
                booking = await self.booking.book(new)
        except BookingError as error:
            return await self.ask_for_another_time(error)

        reference, map_url = booking.booking_reference, self.branches[context.branch].maps_url
        words = self._words(booking.slot, self.language)
        if self.on_whatsapp:
            visit = self.visit(booking.slot, context.branch, reference)
            await self.leave()
            reply = self.reply(
                *("booked_whatsapp", "action:my-bookings", "action:faq", "action:book"),
                reference=reference,
                **words,
            )
            reply.visit = visit
            return reply
        text = self.say("booked", reference=reference, map=map_url, **words)
        card = self._card("booking", text, booking.slot, reference=reference, map_url=map_url)
        self._replace_context(context.start_over())
        return Reply(text, buttons(self.language, "action:book", "action:faq"), card=card)

    async def ask_for_another_time(self, error: BookingError) -> Reply:
        self.context.slot_id = None
        self.context.page = 0
        return await self.ask(self.say(error.code), notice=Notice.SLOT_TAKEN)

    async def _drop_slot(self) -> None:
        if self.context.slot_id:
            await self.booking.release(self.context.slot_id, self.session_id)
        self.context.slot_id = None
        self.context.page = 0

    # Small helpers

    def question(
        self, step: Step, text: str, options: list[Option], before: str = "", **values: str
    ) -> Reply:
        self.context.step = step
        said = self.say(text, **values)
        return Reply(f"{before}\n{said}" if before else said, options)

    def reply(self, text: str, *options: str, **values: str) -> Reply:
        """An answer that is not a question of the booking."""
        return Reply(self.say(text, **values), self.buttons(*options))

    def say(self, text: str, **values: str) -> str:
        return text_for(self.channel, text, self.language, **values)

    def buttons(self, *values: str) -> list[Option]:
        return buttons(self.language, *values)

    def visit(self, slot: SlotInfo, branch_code: str, reference: str) -> Visit:
        branch = self.branches[branch_code]
        name = name_of(branch, self.language)
        return Visit(
            name=name,
            latitude=branch.latitude,
            longitude=branch.longitude,
            calendar_url=google_calendar_url(
                title=say("calendar_title", self.language, branch=name),
                details=say("calendar_details", self.language, reference=reference),
                place=name,
                start=slot.start_at,
                end=slot.end_at,
            ),
        )

    def visit_words(self, slot: SlotInfo) -> dict[str, str]:
        words = self._words(slot, self.language)
        return {key: words[key] for key in ("doctor", "branch", "time")}

    def _choices(self, kind: str, items) -> list[Option]:
        return [
            Option(value=f"{kind}:{item.code}", label=self._short(name_of(item, self.language)))
            for item in items
        ]

    def _short(self, name: str) -> str:
        """On a call only the city of "CodeCelix Demo Clinic, Dubai" is said."""
        return name.replace("،", ",").split(",")[-1].strip() if self.on_call else name

    def _offers(self, branch: BranchInfo, specialty: SpecialtyInfo) -> bool:
        return specialty.code in [offered.code for offered in branch.specialties]

    def _set_branch(self, code: str) -> None:
        country = self.branches[code].country_code
        if country != self.context.country:
            self.context.national_id = None  # each country has its own ID
        self.context.branch = code
        self.context.country = country

    def _replace_context(self, new: ChatContext) -> None:
        """Change the context in place, because the graph holds the same object."""
        for name in ChatContext.model_fields:
            setattr(self.context, name, getattr(new, name))

    def _day_label(self, day: str) -> str:
        return replies.day_label(date.fromisoformat(day), self.language)

    def _card(self, kind: str, replaces: str, slot: SlotInfo, **more: str) -> Card:
        words = {language.value: CardWords(**self._words(slot, language)) for language in Language}
        return Card(kind=kind, replaces=replaces, **self._patient(), **words, **more)

    def _patient(self) -> dict[str, str]:
        """What the patient typed, which reads the same in both languages."""
        context = self.context
        return {
            "name": context.full_name,
            # Not typed on WhatsApp, so the last digits are enough to recognise it.
            "phone": mask_number(context.phone) if self.on_whatsapp else context.phone,
            "national_id": context.national_id,
        }

    def _words(self, slot: SlotInfo, language: Language) -> dict[str, str]:
        provider = self.providers.get(self.context.insurance)
        insurance = say("self_pay", language)
        if self.on_call:
            insurance = replies.voice_text("at_reception", language)
        if provider:
            insurance = f"{name_of(provider, language)} ({self.context.insurance_number})"
        return {
            "insurance": insurance,
            "doctor": name_of(slot, language, "doctor_name"),
            "branch": name_of(slot, language, "branch_name"),
            "time": replies.appointment_label(slot.start_local, slot.timezone, language),
        }

    def _reason(self) -> str | None:
        """For the doctor: the patient's own words or symptom button, never text from the LLM."""
        context = self.context
        if not context.reason:
            return None
        duration = f"duration:{context.duration}"
        since = replies.LABELS[duration][Language.ENGLISH] if duration in replies.LABELS else ""
        return f"{context.reason} | {since or context.duration} | Patient: {context.age}"

    def _today_or_tomorrow(self, text: str) -> date | None:
        words = set(normalize(text).split())
        today = datetime.now(UTC).astimezone(ZoneInfo(self.branches[self.context.branch].timezone))
        if words & TODAY:
            return today.date()
        return (today + timedelta(days=1)).date() if words & TOMORROW else None

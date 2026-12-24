"""Cancel or move a booking in the chat. Only WhatsApp uses this; the website asks staff.

A booking can be changed only in the chat it was made in. On WhatsApp a chat belongs to one phone
number, which comes from Meta and not from the patient, so nobody can change another person's visit.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from app.agents.replies import appointment_label, name_of, say
from app.agents.state import Option, Step
from app.models import AppointmentStatus
from app.services.booking import BookingError, BookingNotFound, ReservationExpired
from app.services.pms import AppointmentInfo

if TYPE_CHECKING:
    from app.agents.booking_flow import BookingFlow, Reply
    from app.services.reminders import SentReminder

MAX_SHOWN = 9  # plus "Back" makes 10, the limit of a WhatsApp list


class ChangeBooking:
    def __init__(self, flow: BookingFlow) -> None:
        self.flow = flow

    async def start(self, reference: str | None = None, action: str = "choose") -> Reply:
        """Show the patient's coming visits, or go straight to the one they mean.

        `action` is "cancel" or "move" when the patient has already chosen that on a reminder.
        """
        flow, context = self.flow, self.flow.context
        await flow.leave()
        coming = await self._coming()
        if reference:
            coming = [item for item in coming if _plain(item) == _plain(reference)]
            if not coming:
                return flow.reply("booking_not_found", "action:my-bookings", "action:staff")
        if not coming:
            return flow.reply("no_bookings", "action:book", "action:staff")
        context.changing = action
        if len(coming) == 1:
            context.reference = coming[0].booking_reference
        return await flow.ask()

    async def question(self) -> Reply:
        flow, context = self.flow, self.flow.context
        coming = await self._coming()
        booking = next((b for b in coming if b.booking_reference == context.reference), None)
        if context.reference and not booking:
            return self._leave("booking_gone")
        if not booking:
            options = [
                Option(value=f"visit:{b.booking_reference}", label=self._line(b))
                for b in coming[:MAX_SHOWN]
            ]
            if not options:
                return self._leave("no_bookings")
            return flow.question(Step.CHANGE, "ask_visit", options + flow.buttons("change:keep"))
        if context.changing == "cancel":
            options = flow.buttons("change:yes_cancel", "change:keep")
            return flow.question(Step.CONFIRM, "ask_cancel", options, **self._words(booking))
        if context.changing == "move":
            return await self._move_question(booking)
        options = flow.buttons("change:move", "change:cancel", "change:keep")
        return flow.question(Step.CHANGE, "ask_change", options, **self._words(booking))

    async def _move_question(self, booking: AppointmentInfo) -> Reply:
        flow, context = self.flow, self.flow.context
        if not context.slot_id:
            specialty = flow.specialties[booking.specialty_code]
            branch = flow.branches[booking.branch_code]
            if not await flow.booking.list_free_slots(specialty.id, branch.id):
                context.changing = "choose"
                text = say("no_slots", flow.language, branch=name_of(branch, flow.language))
                options = flow.buttons("change:cancel", "change:keep", "action:staff")
                return flow.question(Step.CHANGE, "kept", options, before=text)
            context.specialty, context.branch = specialty.code, branch.code
            return await flow.slot_question(specialty)
        new = await flow.booking.pms.get_slot(context.slot_id)
        options = flow.buttons("change:yes_move", "hold:other", "change:keep")
        old_time = appointment_label(booking.slot.start_local, booking.slot.timezone, flow.language)
        words = flow.visit_words(new)
        return flow.question(Step.CONFIRM, "ask_move", options, old_time=old_time, **words)

    async def answer(self, value: str) -> Reply:
        """A pressed button. The caller has checked that it was offered."""
        flow, context = self.flow, self.flow.context
        kind, _, choice = value.partition(":")
        if kind == "visit":
            context.reference = choice
        elif choice in ("cancel", "move"):
            context.changing = choice
        elif choice == "keep":
            await flow.leave()
            return flow.reply("kept", "action:my-bookings", "action:book", "action:faq")
        elif choice == "yes_cancel":
            return await self._cancel()
        elif choice == "yes_move":
            return await self._move()
        return await flow.ask()

    async def from_reminder(self, action: str, reminder: SentReminder | None) -> Reply | str:
        """A button of a reminder. A text means: say this, then go on where the patient was."""
        flow = self.flow
        coming = await self._coming()
        reference = reminder and reminder.booking_reference
        visit = next((item for item in coming if item.booking_reference == reference), None)
        if not visit:
            return say("reminder_over", flow.language)
        if not reminder.is_current:  # an old "Confirm" must not confirm the new time
            old = say("reminder_old_time", flow.language)
            if flow.context.step:  # do not disturb the open question
                return f"{old}\n{say('visit_now', flow.language, **self._words(visit))}"
            question = await self.start(reference)
            return replace(question, text=f"{old}\n{question.text}")
        if action != "confirm":
            return await self.start(reference, action)
        if visit.status == AppointmentStatus.CONFIRMED:
            return say("already_confirmed", flow.language, **self._words(visit))
        if not await flow.booking.confirm(reference, flow.session_id):
            return say("reminder_over", flow.language)
        return say("visit_confirmed", flow.language, **self._words(visit))

    async def _cancel(self) -> Reply:
        flow, reference = self.flow, self.flow.context.reference
        if not await flow.booking.cancel(reference, flow.session_id):
            return self._leave("booking_gone")
        await flow.leave()
        return flow.reply("cancelled", "action:book", "action:faq", reference=reference)

    async def _move(self) -> Reply:
        flow, context = self.flow, self.flow.context
        slot_id, reference = context.slot_id, context.reference
        try:
            try:
                await flow.booking.move(reference, flow.session_id, slot_id)
            except ReservationExpired:
                # The patient was slow, but the time may still be free.
                await flow.booking.reserve(slot_id, flow.session_id)
                await flow.booking.move(reference, flow.session_id, slot_id)
        except BookingNotFound:
            await flow.leave()
            return flow.reply("booking_gone", "action:book", "action:staff")
        except BookingError as error:
            return await flow.ask_for_another_time(error)
        slot, branch = await flow.booking.pms.get_slot(slot_id), context.branch
        visit = flow.visit(slot, branch, reference)
        words = flow.visit_words(slot)
        await flow.leave()
        reply = flow.reply(
            *("moved", "action:my-bookings", "action:faq", "action:book"),
            reference=reference,
            **words,
        )
        reply.visit = visit
        return reply

    def _leave(self, text: str) -> Reply:
        context = self.flow.context
        context.changing = context.reference = context.step = None
        return self.flow.reply(text, "action:book", "action:staff")

    async def _coming(self) -> list[AppointmentInfo]:
        return await self.flow.booking.pms.list_coming(self.flow.session_id)

    def _line(self, booking: AppointmentInfo) -> str:
        words = self._words(booking)
        return f"{words['time']} - {words['doctor']}"

    def _words(self, booking: AppointmentInfo) -> dict[str, str]:
        return self.flow.visit_words(booking.slot) | {"reference": booking.booking_reference}


def _plain(reference: AppointmentInfo | str) -> str:
    text = reference if isinstance(reference, str) else reference.booking_reference
    return text.upper().replace("-", "")

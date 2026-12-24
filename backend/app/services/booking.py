"""Booking rules shared by every channel: web chat, WhatsApp and voice."""

import uuid
from datetime import UTC, datetime

from app.services.pms import Booking, NewBooking, PMSAdapter, SlotInfo
from app.services.slot_lock import SlotLock


class BookingError(Exception):
    """A problem the patient can act on. The API turns it into a JSON error."""

    status_code: int
    code: str
    message: str


class SlotNotFound(BookingError):
    status_code = 404
    code = "SLOT_NOT_FOUND"
    message = "This slot does not exist."


class SlotInPast(BookingError):
    status_code = 400
    code = "SLOT_IN_PAST"
    message = "This time has already passed. Please choose a later slot."


class SlotTaken(BookingError):
    status_code = 409
    code = "SLOT_TAKEN"
    message = "Someone else has taken this slot. Please choose another one."


class ReservationExpired(BookingError):
    status_code = 410
    code = "RESERVATION_EXPIRED"
    message = "Your 5-minute hold on this slot has ended. Please reserve it again."


class BookingNotFound(BookingError):
    status_code = 404
    code = "BOOKING_NOT_FOUND"
    message = "This chat has no coming appointment with this reference."


class BookingService:
    def __init__(self, pms: PMSAdapter, lock: SlotLock) -> None:
        self.pms = pms
        self.lock = lock

    async def list_free_slots(self, specialty_id: int, branch_id: int) -> list[SlotInfo]:
        slots = await self.pms.list_free_slots(specialty_id, branch_id)
        locked = await self.lock.locked([slot.slot_id for slot in slots])
        return [slot for slot in slots if slot.slot_id not in locked]

    async def reserve(self, slot_id: int, session_id: uuid.UUID) -> int:
        """Hold the slot for this session. Returns the seconds left."""
        await self._check_slot_is_upcoming(slot_id)
        seconds_left = await self.lock.acquire(slot_id, session_id)
        if seconds_left is None:
            raise SlotTaken
        # Check after locking. Checking first would miss a booking saved in between.
        if await self.pms.find_booking(slot_id):
            await self.lock.release(slot_id, session_id)
            raise SlotTaken
        return seconds_left

    async def book(self, new: NewBooking) -> Booking:
        # Read the lock before the booking. A lock is released only after its booking is saved,
        # so in this order a finished booking is never mistaken for an expired hold.
        owner = await self.lock.owner(new.slot_id)
        if await self.pms.find_booking(new.slot_id):
            return await self._own_booking(new)
        await self._check_slot_is_upcoming(new.slot_id)
        if owner is None:
            raise ReservationExpired
        if owner != new.session_id:
            raise SlotTaken

        await self.pms.create_booking(new)
        # If another booking won the race, this raises SlotTaken.
        booking = await self._own_booking(new)
        await self.lock.release(new.slot_id, new.session_id)
        return booking

    async def cancel(self, reference: str, session_id: uuid.UUID) -> bool:
        """Cancel a coming booking of this chat. False if there is none with this reference."""
        return await self.pms.cancel_booking(reference, session_id)

    async def confirm(self, reference: str, session_id: uuid.UUID) -> bool:
        """The patient will come. False if this chat has no such coming booking."""
        return await self.pms.confirm_booking(reference, session_id)

    async def move(self, reference: str, session_id: uuid.UUID, slot_id: int) -> None:
        """Give a booking of this chat another time, which this chat must be holding.

        The old time stays booked until the new one is saved, so a failure loses nothing.
        """
        await self._check_slot_is_upcoming(slot_id)
        owner = await self.lock.owner(slot_id)
        if owner is None:
            raise ReservationExpired
        if owner != session_id:
            raise SlotTaken
        if not await self.pms.move_booking(reference, session_id, slot_id):
            await self.lock.release(slot_id, session_id)
            coming = await self.pms.list_coming(session_id)
            if reference not in [booking.booking_reference for booking in coming]:
                raise BookingNotFound
            raise SlotTaken
        await self.lock.release(slot_id, session_id)

    async def hold_seconds(self, slot_id: int, session_id: uuid.UUID) -> int:
        return await self.lock.seconds_left(slot_id, session_id)

    async def release(self, slot_id: int, session_id: uuid.UUID) -> None:
        """Give up a hold, so others can take the slot before its 5 minutes end."""
        await self.lock.release(slot_id, session_id)

    async def _own_booking(self, new: NewBooking) -> Booking:
        """Return the slot's booking if this session made it, so a repeated request is safe."""
        booking = await self.pms.find_booking(new.slot_id)
        if booking is None or booking.session_id != new.session_id:
            raise SlotTaken
        return booking

    async def _check_slot_is_upcoming(self, slot_id: int) -> None:
        slot = await self.pms.get_slot(slot_id)
        if slot is None:
            raise SlotNotFound
        if slot.start_at <= datetime.now(UTC):
            raise SlotInPast

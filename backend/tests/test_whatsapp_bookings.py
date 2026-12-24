"""Cancel and move a booking on WhatsApp, only from the number that made it."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Appointment,
    AppointmentStatus,
    Base,
    Channel,
    ChatSession,
    Doctor,
    Language,
    SessionState,
    Slot,
)
from app.services.booking import BookingService, SlotTaken
from app.services.pms import MockPMS
from app.services.slot_lock import SlotLock
from tests.chat_helpers import make_clinic
from tests.factories import make_appointment, make_doctor, make_slot
from tests.whatsapp_helpers import text_of


async def booking_of(session) -> Appointment:
    return await session.scalar(select(Appointment).execution_options(populate_existing=True))


async def open_change(phone, choice: str) -> str:
    await phone.write("my appointments")
    return await phone.press(f"change:{choice}")


async def test_cancel_asks_first(phone, session):
    await phone.book()
    answer = await open_change(phone, "cancel")
    assert "Cancel this appointment?" in answer
    assert (await booking_of(session)).status == AppointmentStatus.BOOKED
    answer = await phone.press("change:yes_cancel")
    booking = await booking_of(session)
    assert booking.status == AppointmentStatus.CANCELLED
    assert booking.booking_reference in answer
    assert "found no coming appointment" in await phone.write("my appointments")


async def test_keep_changes_nothing(phone, session):
    await phone.book()
    await open_change(phone, "cancel")
    assert "has not changed" in await phone.press("change:keep")
    assert (await booking_of(session)).status == AppointmentStatus.BOOKED


async def test_a_cancelled_time_can_be_booked_again(phone, session):
    await phone.book()
    first = (await booking_of(session)).slot_id
    await open_change(phone, "cancel")
    await phone.press("change:yes_cancel")
    await phone.book("Omar Test")
    slots = list(await session.scalars(select(Appointment.slot_id)))
    assert slots == [first, first]


async def test_move_keeps_the_reference_and_frees_the_old_time(phone, session, redis):
    await phone.book()
    before = await booking_of(session)
    reference, old_slot = before.booking_reference, before.slot_id
    assert "Which day" in await open_change(phone, "move")
    await phone.press(phone.first("day"))
    new_slot = phone.first("slot")
    answer = await phone.press(new_slot)
    assert "Old time" in answer and "New time" in answer
    assert (await booking_of(session)).slot_id == old_slot  # nothing changes before "Yes"
    answer = await phone.press("change:yes_move")
    after = await booking_of(session)
    assert (after.booking_reference, f"slot:{after.slot_id}") == (reference, new_slot)
    assert reference in answer
    assert phone.meta.sent[-1]["interactive"]["type"] == "cta_url"  # a new calendar link
    assert await redis.keys("slot_lock:*") == []
    free = await MockPMS(session).list_free_slots(*await _dental_dubai(session, old_slot))
    assert old_slot in [slot.slot_id for slot in free]


async def _dental_dubai(session, slot_id: int) -> tuple[int, int]:
    rows = await session.execute(
        select(Doctor.specialty_id, Doctor.branch_id)
        .join(Slot, Slot.doctor_id == Doctor.id)
        .where(Slot.id == slot_id)
    )
    return tuple(rows.one())


async def test_move_in_arabic_by_typing(phone, session):
    await phone.book()
    old_slot = (await booking_of(session)).slot_id
    assert "ماذا تريد أن تفعل" in await phone.write("أبي أغير موعدي")
    await phone.write("1")
    await phone.write("2")
    assert "الوقت الجديد" in await phone.write("1")
    assert "تم تغيير موعدك" in await phone.write("نعم")
    assert (await booking_of(session)).slot_id != old_slot


async def test_the_llm_can_open_it_and_no_staff_are_called(phone, llm):
    await phone.book()
    llm.will_say("change_booking")
    answer = await phone.write("something came up at work so I will not make it on that day")
    assert "What would you like to do?" in answer
    assert (await phone.chat()).state == SessionState.AI_ACTIVE


async def test_choose_one_of_two(phone, session):
    await phone.book()
    await phone.book("Omar Test")
    assert "Which appointment" in await phone.write("reschedule")
    [first, second] = [value for value in phone.buttons if value.startswith("visit:")]
    await phone.press(second)
    await phone.press("change:cancel")
    await phone.press("change:yes_cancel")
    rows = await session.execute(select(Appointment.booking_reference, Appointment.status))
    assert dict(rows.all()) == {
        first.removeprefix("visit:"): AppointmentStatus.BOOKED,
        second.removeprefix("visit:"): AppointmentStatus.CANCELLED,
    }


# Who may change what


async def test_another_number_cannot_see_or_change_it(phone, session):
    await phone.book()
    reference = (await booking_of(session)).booking_reference
    other = phone.second_phone("971500000099")
    assert "found no coming appointment" in await other.write("my appointments")
    for text in (reference, reference.lower(), reference.replace("-", "")):
        answer = await other.write(f"cancel {text}")
        assert "no coming appointment with that reference" in answer
        assert "Dr." not in answer
    # A forged button does not help either, because it was never offered in this chat.
    await other.press("", button=f"visit:{reference}|1")
    await other.press("", button="change:yes_cancel|1")
    assert (await booking_of(session)).status == AppointmentStatus.BOOKED


async def test_the_same_phone_typed_on_the_website_gives_no_access(phone, session):
    """The patient's own words are not proof. Only the number that Meta reports counts."""
    web = make_appointment(make_slot(make_doctor()), booking_reference="CC-WEBWEB22")
    web.patient.phone = f"+{phone.number}"
    session.add(web)
    await session.flush()
    assert "found no coming appointment" in await phone.write("my appointments")
    assert "no coming appointment with that" in await phone.write("CC-WEBWEB22")


async def test_own_reference_opens_that_booking(phone, session):
    await phone.book()
    reference = (await booking_of(session)).booking_reference
    assert reference in await phone.write(f"please change {reference.lower()}")


async def test_a_past_or_finished_booking_cannot_be_changed(phone, session):
    await phone.book()
    booking = await booking_of(session)
    slot = await session.get(Slot, booking.slot_id)
    await open_change(phone, "cancel")
    slot.start_at, slot.end_at = datetime.now(UTC) - timedelta(minutes=1), datetime.now(UTC)
    await session.flush()
    assert "can no longer be changed" in await phone.press("change:yes_cancel")
    assert (await booking_of(session)).status == AppointmentStatus.BOOKED


async def test_an_old_yes_button_does_not_confirm_something_new(phone, session):
    await phone.book()
    await open_change(phone, "cancel")
    old_yes = phone.buttons["change:yes_cancel"]
    await phone.press("change:keep")
    await phone.press("action:my-bookings")
    await phone.press("change:cancel")
    answer = await phone.press("", button=old_yes)
    assert "no longer active" in answer and "Cancel this appointment?" in answer
    assert (await booking_of(session)).status == AppointmentStatus.BOOKED
    await phone.press("change:yes_cancel")
    assert (await booking_of(session)).status == AppointmentStatus.CANCELLED


async def test_new_time_taken_by_someone_else_keeps_the_old_one(phone, session, redis):
    await phone.book()
    old_slot = (await booking_of(session)).slot_id
    await open_change(phone, "move")
    await phone.press(phone.first("day"))
    slot = phone.first("slot")
    await phone.press(slot)
    slot_id = int(slot.removeprefix("slot:"))
    await redis.set(f"slot_lock:{slot_id}", str(uuid.uuid4()))  # our 5 minutes ended
    answer = await phone.press("change:yes_move")
    assert "someone else has just taken" in answer
    booking = await booking_of(session)
    assert (booking.slot_id, booking.status) == (old_slot, AppointmentStatus.BOOKED)


async def test_an_expired_hold_is_renewed_when_the_time_is_free(phone, session, redis):
    await phone.book()
    await open_change(phone, "move")
    await phone.press(phone.first("day"))
    slot = phone.first("slot")
    await phone.press(slot)
    await redis.flushdb()
    assert "is changed" in await phone.press("change:yes_move")
    assert f"slot:{(await booking_of(session)).slot_id}" == slot


async def test_booking_something_new_leaves_the_change(phone, session):
    await phone.book()
    await open_change(phone, "move")
    assert "Which department" in await phone.write("book")
    assert (await phone.chat()).context["changing"] is None
    assert await session.scalar(select(func.count(Appointment.id))) == 1


async def test_a_question_during_a_change_returns_to_it(phone):
    await phone.book()
    await phone.write("my appointments")
    answer = text_of((await phone.receive(phone.typed("thanks")))[0])
    assert "You are welcome" in answer and "What would you like to do?" in answer


# Two patients want the same free time at the same moment


@pytest.fixture
async def two_bookings(test_engine):
    """Two chats, each with one booking, and one free time."""
    chats = [uuid.uuid4(), uuid.uuid4()]
    async with AsyncSession(test_engine) as session:
        slots = make_clinic()
        session.add_all(slots)
        for number, chat in enumerate(chats):
            session.add(
                ChatSession(
                    id=chat,
                    channel=Channel.WHATSAPP,
                    language=Language.ENGLISH,
                    external_id=f"97150000000{number}",
                )
            )
        await session.flush()
        for number, chat in enumerate(chats):
            session.add(
                make_appointment(slots[number], session_id=chat, booking_reference=f"CC-{number}")
            )
        free = slots[5].id
        await session.commit()
    yield chats, free
    async with test_engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            await connection.execute(delete(table))


@pytest.mark.parametrize("attempt", range(10))
async def test_two_bookings_cannot_move_to_one_time(test_engine, two_bookings, attempt):
    """Without the Redis lock, so that the database alone has to decide."""
    chats, free = two_bookings
    both_ready = asyncio.Barrier(2)

    async def move(number: int) -> bool:
        async with AsyncSession(test_engine) as session:
            await session.execute(select(1))
            await both_ready.wait()
            return await MockPMS(session).move_booking(f"CC-{number}", chats[number], free)

    assert sorted(await asyncio.gather(move(0), move(1))) == [False, True]
    async with AsyncSession(test_engine) as session:
        slots = list(await session.scalars(select(Appointment.slot_id)))
    assert slots.count(free) == 1 and len(set(slots)) == 2


async def test_the_service_needs_the_hold(test_engine, redis, two_bookings):
    chats, free = two_bookings
    async with AsyncSession(test_engine) as session:
        service = BookingService(MockPMS(session), SlotLock(redis))
        await service.reserve(free, chats[0])
        with pytest.raises(SlotTaken):
            await service.move("CC-1", chats[1], free)
        await service.move("CC-0", chats[0], free)

"""Load the fake clinic data. Safe to run again: existing rows are kept, not duplicated.

Run it again on a later day to add slots for the new days.
"""

import asyncio
import json
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import ROOT
from app.db import SessionLocal, engine
from app.models import Branch, Doctor, Slot, Specialty

DAYS_AHEAD = 14
SLOT_LENGTH = timedelta(minutes=30)
WORKING_HOURS = [(time(9), time(13)), (time(14), time(17))]  # clinic local time
FRIDAY = 4


def day_slots(day: date, timezone: ZoneInfo) -> list[tuple[datetime, datetime]]:
    """Return the slots of one clinic day as (start, end) pairs in UTC."""
    if day.weekday() == FRIDAY:
        return []
    slots = []
    for opens, closes in WORKING_HOURS:
        start = datetime.combine(day, opens, tzinfo=timezone).astimezone(UTC)
        closing = datetime.combine(day, closes, tzinfo=timezone).astimezone(UTC)
        while start + SLOT_LENGTH <= closing:
            slots.append((start, start + SLOT_LENGTH))
            start += SLOT_LENGTH
    return slots


async def _upsert(session: AsyncSession, model, rows: list[dict]) -> dict[str, int]:
    """Insert or update rows by their code. Returns the id of each code."""
    statement = insert(model).values(rows)
    changes = {key: statement.excluded[key] for key in rows[0] if key != "code"}
    await session.execute(statement.on_conflict_do_update(index_elements=["code"], set_=changes))
    return dict((await session.execute(select(model.code, model.id))).all())


async def seed(session: AsyncSession, now: datetime | None = None) -> None:
    now = now or datetime.now(UTC)
    clinic = json.loads((ROOT / "data" / "clinic.json").read_text(encoding="utf-8"))

    branch_ids = await _upsert(session, Branch, clinic["branches"])
    specialty_ids = await _upsert(session, Specialty, clinic["specialties"])
    doctor_ids = await _upsert(
        session,
        Doctor,
        [
            {
                "code": doctor["code"],
                "name_en": doctor["name_en"],
                "name_ar": doctor["name_ar"],
                "branch_id": branch_ids[doctor["branch"]],
                "specialty_id": specialty_ids[doctor["specialty"]],
            }
            for doctor in clinic["doctors"]
        ],
    )

    timezones = {branch["code"]: ZoneInfo(branch["timezone"]) for branch in clinic["branches"]}
    slots = []
    for doctor in clinic["doctors"]:
        timezone = timezones[doctor["branch"]]
        today = now.astimezone(timezone).date()
        for offset in range(DAYS_AHEAD):
            for start, end in day_slots(today + timedelta(days=offset), timezone):
                slots.append(
                    {"doctor_id": doctor_ids[doctor["code"]], "start_at": start, "end_at": end}
                )
    await session.execute(
        insert(Slot).on_conflict_do_nothing(index_elements=["doctor_id", "start_at"]), slots
    )


async def main() -> None:
    async with SessionLocal() as session:
        await seed(session)
        await session.commit()
        for model in (Branch, Specialty, Doctor, Slot):
            count = await session.scalar(select(func.count()).select_from(model))
            print(f"{model.__tablename__}: {count}")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())

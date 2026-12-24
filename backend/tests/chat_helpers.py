"""A small fake clinic and a patient who talks to the chat endpoint."""

import uuid
from datetime import UTC, datetime, time, timedelta

import httpx

from app.models import Branch, Doctor, Slot, Specialty

URL = "/api/v1/chat/messages"


class Chat:
    def __init__(self, client: httpx.AsyncClient, session_id: str | None = None) -> None:
        self.client = client
        self.session_id = session_id or str(uuid.uuid4())
        self.last: dict = {}

    async def say(self, text: str) -> dict:
        return await self._send({"text": text})

    async def press(self, value: str) -> dict:
        return await self._send({"choice": value})

    async def _send(self, body: dict) -> dict:
        response = await self.client.post(URL, json=body | {"session_id": self.session_id})
        assert response.status_code == 200, response.text
        self.last = response.json()
        assert len(self.last["options"]) <= 10
        return self.last

    async def give_id_without_insurance(self) -> dict:
        await self.press("national_id:demo")
        return await self.press("insurance:none")

    @property
    def values(self) -> list[str]:
        return [option["value"] for option in self.last["options"]]

    def first(self, kind: str) -> str:
        return next(value for value in self.values if value.startswith(f"{kind}:"))


def make_clinic() -> list:
    """Dubai has general and dental. Riyadh has general and pediatrics."""
    dubai = Branch(
        code="dubai",
        name_en="Dubai Clinic",
        name_ar="عيادة دبي",
        country_code="AE",
        timezone="Asia/Dubai",
        maps_url="https://maps.example/dubai",
        latitude=25.2,
        longitude=55.27,
    )
    riyadh = Branch(
        code="riyadh",
        name_en="Riyadh Clinic",
        name_ar="عيادة الرياض",
        country_code="SA",
        timezone="Asia/Riyadh",
        maps_url="https://maps.example/riyadh",
    )
    general = Specialty(code="general", name_en="General Medicine", name_ar="الطب العام")
    dental = Specialty(code="dental", name_en="Dentistry", name_ar="طب الأسنان")
    pediatrics = Specialty(code="pediatrics", name_en="Pediatrics", name_ar="طب الأطفال")
    slots = []
    for number, (branch, specialty) in enumerate(
        [(dubai, general), (dubai, dental), (riyadh, general), (riyadh, pediatrics)]
    ):
        doctor = Doctor(
            code=f"doctor-{number}",
            name_en=f"Dr. Fake {number}",
            name_ar=f"د. وهمي {number}",
            branch=branch,
            specialty=specialty,
        )
        for days in (1, 2):
            # 06:00 to 11:30 UTC: 12 slots, all on one calendar day in both clinics
            day = datetime.now(UTC).date() + timedelta(days=days)
            opens = datetime.combine(day, time(6), tzinfo=UTC)
            for half_hours in range(12):
                start = opens + timedelta(minutes=30 * half_hours)
                end = start + timedelta(minutes=30)
                slots.append(Slot(doctor=doctor, start_at=start, end_at=end))
    return slots

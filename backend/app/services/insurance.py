"""Insurance check, behind an interface like the PMS. The demo never contacts a real insurer."""

import re
from typing import Protocol

from pydantic import BaseModel

from app.services.text import ascii_digits

# Eight digits on purpose: redact() removes any number of 7 or more digits before the LLM.
POLICY_NUMBER = re.compile(r"\bDEMO[\s-]*(\d{8})\b", re.IGNORECASE)
DEMO_POLICY_NUMBER = "DEMO-12345678"


class InsuranceProvider(BaseModel):
    code: str
    name_en: str
    name_ar: str


class InsuranceVerifier(Protocol):
    def providers(self) -> list[InsuranceProvider]: ...

    async def is_active(self, provider: str, policy_number: str) -> bool: ...


class MockInsurance:
    """Two made-up insurers. A policy number that ends in 0 is not active, any other is."""

    def providers(self) -> list[InsuranceProvider]:
        return [
            InsuranceProvider(
                code="demo-care", name_en="Demo Care Insurance", name_ar="ديمو كير للتأمين"
            ),
            InsuranceProvider(
                code="demo-shield", name_en="Demo Shield Insurance", name_ar="ديمو شيلد للتأمين"
            ),
        ]

    async def is_active(self, provider: str, policy_number: str) -> bool:
        return not policy_number.endswith("0")


def parse_policy_number(text: str) -> str | None:
    found = POLICY_NUMBER.search(ascii_digits(text))
    return f"DEMO-{found[1]}" if found else None

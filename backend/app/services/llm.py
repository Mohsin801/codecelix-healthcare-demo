"""The language model, behind an interface so that Gemini can be swapped for another one.

The model only fills in a small form (Understanding). Patients never see text written by it.
"""

import asyncio
import json
import logging
import random
from abc import ABC, abstractmethod
from enum import StrEnum

import httpx
from pydantic import BaseModel, Field, SecretStr, ValidationError

from app.agents.prompts import SYSTEM_PROMPT
from app.services.redact import redact

logger = logging.getLogger(__name__)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
TIMEOUT_SECONDS = 8  # for the whole answer, retry included, so the patient never waits longer
RETRY_DELAY_SECONDS = 1.0
RETRY_STATUSES = {429, 503}  # too many requests, Google overloaded: both pass quickly
NONE = "none"


class Intent(StrEnum):
    EMERGENCY = "emergency"
    SYMPTOMS = "symptoms"
    BOOK = "book_appointment"
    CHANGE_BOOKING = "change_booking"
    FAQ = "faq"
    MEDICAL_ADVICE = "medical_advice"
    HUMAN = "human"
    GREETING = "greeting"
    OTHER = "other"


class Understanding(BaseModel):
    intent: Intent
    confidence: float = Field(ge=0, le=1)
    specialty: str | None = None
    branch: str | None = None
    faq_id: str | None = None


class Choices(BaseModel):
    """What the model may choose from, as code -> description."""

    specialties: dict[str, str]
    branches: dict[str, str]
    faqs: dict[str, str]


class LLMUnavailable(Exception):
    """No usable answer: quota, timeout, server error or an invalid response."""


class LLMProvider(ABC):
    async def understand(self, message: str, choices: Choices) -> Understanding:
        # Redacting here, in the only public method, means no caller can forget it.
        raw = await self._complete(_system_prompt(choices), redact(message), _schema(choices))
        return _parse(raw, choices)

    @abstractmethod
    async def _complete(self, system: str, message: str, schema: dict) -> str:
        """Return the model's JSON text, or raise LLMUnavailable."""


class GeminiProvider(LLMProvider):
    def __init__(self, api_key: SecretStr, model: str, client: httpx.AsyncClient) -> None:
        self.api_key = api_key
        self.model = model
        self.client = client

    async def _complete(self, system: str, message: str, schema: dict) -> str:
        if not self.api_key.get_secret_value() or not self.model:
            logger.error("GEMINI_API_KEY or GEMINI_MODEL is missing in .env")
            raise LLMUnavailable("not configured")

        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": message}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
                "thinkingConfig": {"thinkingLevel": "MINIMAL"},
                "maxOutputTokens": 512,
            },
        }
        try:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                response = await self._post(body)
                if response.status_code in RETRY_STATUSES:
                    # The refused request gave no answer, so one retry is still one answered call.
                    await asyncio.sleep(RETRY_DELAY_SECONDS + random.random())
                    response = await self._post(body)
        except (TimeoutError, httpx.HTTPError) as error:
            logger.warning("Gemini request failed: %s", type(error).__name__)
            raise LLMUnavailable(type(error).__name__) from None
        if response.status_code != 200:
            # The status only. The response body could repeat what the patient wrote.
            logger.warning("Gemini returned status %s", response.status_code)
            raise LLMUnavailable(f"status {response.status_code}")
        return _answer_text(response)

    async def _post(self, body: dict) -> httpx.Response:
        return await self.client.post(
            GEMINI_URL.format(model=self.model),
            json=body,
            headers={"x-goog-api-key": self.api_key.get_secret_value()},
            timeout=TIMEOUT_SECONDS,
        )


def _answer_text(response: httpx.Response) -> str:
    try:
        # A blocked prompt has no candidates. A cut-off answer has another finishReason.
        candidate = response.json()["candidates"][0]
        if candidate["finishReason"] != "STOP":
            raise LLMUnavailable("incomplete answer")
        return "".join(part.get("text", "") for part in candidate["content"]["parts"])
    except (ValueError, LookupError, TypeError, AttributeError):
        logger.warning("Gemini sent a response without an answer")
        raise LLMUnavailable("no answer") from None


def _system_prompt(choices: Choices) -> str:
    return SYSTEM_PROMPT.format(
        specialties=", ".join(f"{code} ({name})" for code, name in choices.specialties.items()),
        branches=", ".join(f"{code} ({name})" for code, name in choices.branches.items()),
        faqs="\n".join(f"- {faq_id}: {question}" for faq_id, question in choices.faqs.items()),
    )


def _schema(choices: Choices) -> dict:
    def one_of(options: dict[str, str]) -> dict:
        return {"type": "string", "enum": [*options, NONE]}

    properties = {
        "intent": {"type": "string", "enum": [intent.value for intent in Intent]},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "specialty": one_of(choices.specialties),
        "branch": one_of(choices.branches),
        "faq_id": one_of(choices.faqs),
    }
    return {"type": "object", "properties": properties, "required": list(properties)}


def _parse(raw: str, choices: Choices) -> Understanding:
    """Check the answer in code. The schema asks for valid values but does not guarantee them."""
    try:
        data = json.loads(raw)
        if data["intent"] == Intent.EMERGENCY:
            # Accept an emergency even when the rest of the form is wrong or missing.
            return Understanding(intent=Intent.EMERGENCY, confidence=1)
        allowed = {
            "specialty": choices.specialties,
            "branch": choices.branches,
            "faq_id": choices.faqs,
        }
        for field, options in allowed.items():
            data[field] = None if data.get(field) in (None, NONE) else data[field]
            if data[field] is not None and data[field] not in options:
                raise LLMUnavailable(f"unknown {field}")
        return Understanding.model_validate(data)
    except (ValueError, LookupError, TypeError, AttributeError, ValidationError):
        logger.warning("The LLM sent an invalid form")
        raise LLMUnavailable("invalid form") from None

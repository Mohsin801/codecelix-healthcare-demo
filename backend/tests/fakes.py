"""Stand-ins for the embedding model and Gemini, so tests need no big model and no quota."""

import hashlib
import json
import random

from app.services.embeddings import VECTOR_SIZE
from app.services.llm import LLMProvider
from app.services.text import normalize


class FakeEmbedder:
    """The same words always give the same vector. Different words give unrelated ones."""

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(normalize(text)) for text in texts]

    def _vector(self, text: str) -> list[float]:
        numbers = random.Random(hashlib.sha256(text.encode()).digest())
        return [numbers.gauss(0, 1) for _ in range(VECTOR_SIZE)]


class FakeLLM(LLMProvider):
    """Answers from a list and records exactly what a real LLM would have received."""

    def __init__(self) -> None:
        self.answers: list[dict | Exception] = []
        self.received: list[str] = []

    def will_say(self, intent: str, confidence: float = 0.95, **fields) -> None:
        form = {"intent": intent, "confidence": confidence}
        self.answers.append(form | {"specialty": "none", "branch": "none"} | fields)

    async def _complete(self, system: str, message: str, schema: dict) -> str:
        self.received.append(message)
        assert self.answers, "The LLM was called, but this test did not expect it"
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return json.dumps(answer)

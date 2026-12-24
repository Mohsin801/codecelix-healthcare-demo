"""FAQ search in Qdrant with a Redis cache. Answers always come word for word from faqs.json."""

import hashlib
import json
import uuid
from functools import lru_cache

from pydantic import BaseModel
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams
from redis.asyncio import Redis

from app.config import ROOT
from app.models import Language
from app.services.embeddings import VECTOR_SIZE, Embedder
from app.services.text import normalize

FAQ_FILE = ROOT / "data" / "faqs.json"
COLLECTION = "faqs"
CANDIDATES = 3
CACHE_SECONDS = 24 * 60 * 60

# At this score the FAQ is answered without the LLM. Measured in tests/test_faq_quality.py:
# the highest score of a symptom or booking message was 0.85.
DIRECT_ANSWER_SCORE = 0.90


class Faq(BaseModel):
    id: str
    question_en: str
    answer_en: str
    question_ar: str
    answer_ar: str
    variants_en: list[str] = []
    variants_ar: list[str] = []

    @property
    def questions(self) -> list[str]:
        return [self.question_en, self.question_ar, *self.variants_en, *self.variants_ar]

    def question(self, language: Language) -> str:
        return self.question_ar if language == Language.ARABIC else self.question_en

    def answer(self, language: Language) -> str:
        return self.answer_ar if language == Language.ARABIC else self.answer_en


class FaqMatch(BaseModel):
    faq_id: str
    score: float


class FaqFile(BaseModel):
    faqs: dict[str, Faq]
    version: str  # changes with the file, so answers cached for an old file are ignored


@lru_cache
def load_faqs() -> FaqFile:
    content = FAQ_FILE.read_bytes()
    faqs = [Faq.model_validate(row) for row in json.loads(content)]
    return FaqFile(
        faqs={faq.id: faq for faq in faqs}, version=hashlib.sha256(content).hexdigest()[:12]
    )


class FaqSearch:
    def __init__(
        self,
        qdrant: AsyncQdrantClient,
        embedder: Embedder,
        redis: Redis,
        collection: str = COLLECTION,
    ) -> None:
        self.qdrant = qdrant
        self.embedder = embedder
        self.redis = redis
        self.collection = collection
        self.file = load_faqs()

    def get(self, faq_id: str) -> Faq:
        return self.file.faqs[faq_id]

    async def index(self) -> int:
        """Rebuild the collection from the file. Returns the number of questions stored."""
        rows = [(faq.id, question) for faq in self.file.faqs.values() for question in faq.questions]
        vectors = await self.embedder.embed([question for _, question in rows])
        if await self.qdrant.collection_exists(self.collection):
            await self.qdrant.delete_collection(self.collection)
        await self.qdrant.create_collection(
            self.collection, VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE)
        )
        points = [
            PointStruct(id=str(uuid.uuid4()), vector=vector, payload={"faq_id": faq_id})
            for (faq_id, _), vector in zip(rows, vectors, strict=True)
        ]
        await self.qdrant.upsert(self.collection, points, wait=True)
        return len(points)

    async def search(self, text: str) -> list[FaqMatch]:
        """Return the closest FAQs, best first, each one once."""
        [vector] = await self.embedder.embed([text])
        result = await self.qdrant.query_points_groups(
            self.collection, query=vector, group_by="faq_id", limit=CANDIDATES, group_size=1
        )
        return [FaqMatch(faq_id=str(g.id), score=g.hits[0].score) for g in result.groups]

    async def cached(self, text: str) -> str | None:
        """Return the FAQ id that answered the same question before."""
        return await self.redis.get(self._cache_key(text))

    async def remember(self, text: str, faq_id: str) -> None:
        await self.redis.set(self._cache_key(text), faq_id, ex=CACHE_SECONDS)

    def _cache_key(self, text: str) -> str:
        # Only a hash is stored, never what the patient wrote.
        digest = hashlib.sha256(normalize(text).encode()).hexdigest()
        return f"faq:{self.file.version}:{digest}"

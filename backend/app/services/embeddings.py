"""Turn text into vectors on this computer, so no patient text is sent out for FAQ search."""

import asyncio
from typing import TYPE_CHECKING, Protocol

from app.config import BACKEND

if TYPE_CHECKING:
    from fastembed import TextEmbedding

MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
VECTOR_SIZE = 384


class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class LocalEmbedder:
    """Loads the model on first use. It takes about 525 MB of RAM."""

    def __init__(self) -> None:
        self._model: TextEmbedding | None = None
        self._lock = asyncio.Lock()

    async def embed(self, texts: list[str]) -> list[list[float]]:
        async with self._lock:
            # The model is slow, blocking code, so it runs in a thread.
            return await asyncio.to_thread(self._embed, texts)

    def _embed(self, texts: list[str]) -> list[list[float]]:
        if self._model is None:
            self._model = self._load()
        return [vector.tolist() for vector in self._model.embed(texts, batch_size=8)]

    def _load(self) -> "TextEmbedding":
        # Imported here because it is heavy, and tests with a fake embedder never need it.
        from fastembed import TextEmbedding

        options = {"cache_dir": str(BACKEND / ".models"), "threads": 2}
        try:
            return TextEmbedding(MODEL_NAME, local_files_only=True, **options)
        except Exception:
            # First run only: download the model (about 240 MB). Later runs work offline.
            return TextEmbedding(MODEL_NAME, **options)

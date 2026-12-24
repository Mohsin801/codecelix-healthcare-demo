"""Load data/faqs.json into Qdrant. Run it again after editing the file."""

import asyncio

from qdrant_client import AsyncQdrantClient

from app.config import settings
from app.redis_client import redis_client
from app.services.embeddings import LocalEmbedder
from app.services.faq import FaqSearch


async def main() -> None:
    qdrant = AsyncQdrantClient(settings.qdrant_url)
    count = await FaqSearch(qdrant, LocalEmbedder(), redis_client).index()
    print(f"FAQ questions in Qdrant: {count}")
    await qdrant.close()
    await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(main())

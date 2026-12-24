import asyncio
import os
from pathlib import Path

import asyncpg
import httpx
import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from qdrant_client import AsyncQdrantClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import vapi
from app.api.chat import get_faq_search, get_llm
from app.config import settings
from app.db import get_session
from app.main import app
from app.redis_client import get_redis
from app.services.faq import FaqSearch, load_faqs
from app.voice.turns import Turns
from tests.chat_helpers import make_clinic
from tests.fakes import FakeEmbedder, FakeLLM
from tests.vapi_helpers import SECRET, Caller
from tests.whatsapp_helpers import Phone, same_session

# No test can spend Gemini quota, even by mistake.
settings.gemini_api_key = SecretStr("")
# And none can send a real WhatsApp message.
settings.whatsapp_access_token = SecretStr("")
# And none can reach Vapi, where a call costs credit.
settings.vapi_private_key = SecretStr("")
settings.vapi_public_key = ""
settings.vapi_webhook_secret = SecretStr("")
settings.vapi_api_url = "http://vapi.invalid"
# The tests decide this themselves, whatever the .env of this laptop says.
settings.demo_mode = False

# Give each pytest process its own TEST_RUN number (1 to 9) to run several at the same time.
TEST_RUN = int(os.environ.get("TEST_RUN", "0"))
TEST_DATABASE = f"{settings.postgres_db}_test" + (f"_{TEST_RUN}" if TEST_RUN else "")
# The demo uses Redis database 0, so its locks are never touched.
TEST_REDIS_URL = f"{settings.redis_url.rsplit('/', 1)[0]}/{15 - TEST_RUN}"
TEST_COLLECTION = f"faqs_test_{TEST_RUN}"


async def _recreate_test_database() -> None:
    connection = await asyncpg.connect(
        user=settings.postgres_user,
        password=settings.postgres_password,
        host=settings.postgres_host,
        port=settings.postgres_port,
        database="postgres",
    )
    await connection.execute(f'DROP DATABASE IF EXISTS "{TEST_DATABASE}" WITH (FORCE)')
    await connection.execute(f'CREATE DATABASE "{TEST_DATABASE}"')
    await connection.close()


def _migrate_test_database() -> None:
    config = Config(Path(__file__).resolve().parents[1] / "alembic.ini")
    config.attributes["database"] = TEST_DATABASE
    command.upgrade(config, "head")
    command.check(config)  # fails if a model changed without a migration


@pytest.fixture(scope="session")
async def test_engine():
    """A fresh database built by the real migrations. The demo database is never touched."""
    await _recreate_test_database()
    # Alembic starts its own event loop, so it needs its own thread.
    await asyncio.to_thread(_migrate_test_database)
    engine = create_async_engine(settings.database_url(TEST_DATABASE), poolclass=NullPool)
    yield engine
    await engine.dispose()


@pytest.fixture
async def session(test_engine):
    """A database session whose changes are rolled back after each test."""
    async with test_engine.connect() as connection:
        transaction = await connection.begin()
        async with AsyncSession(
            connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
        ) as session:
            yield session
        await transaction.rollback()


@pytest.fixture
async def redis():
    async with Redis.from_url(TEST_REDIS_URL, decode_responses=True) as redis:
        await redis.flushdb()
        yield redis
        await redis.flushdb()


@pytest.fixture
async def client(session, redis):
    """An API client whose requests share the rolled-back test session."""
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_redis] = lambda: redis
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture
def faqs():
    return list(load_faqs().faqs.values())


@pytest.fixture(scope="session")
async def indexed_qdrant():
    """A Qdrant client whose test collection holds the FAQs. The demo collection is not used."""
    qdrant = AsyncQdrantClient(settings.qdrant_url)
    await FaqSearch(qdrant, FakeEmbedder(), redis=None, collection=TEST_COLLECTION).index()
    yield qdrant
    await qdrant.delete_collection(TEST_COLLECTION)
    await qdrant.close()


@pytest.fixture
def faq_search(indexed_qdrant, redis):
    return FaqSearch(indexed_qdrant, FakeEmbedder(), redis, TEST_COLLECTION)


@pytest.fixture
def llm(client, faq_search):
    """Connects the fake LLM and the test FAQs to the API client."""
    fake = FakeLLM()
    app.dependency_overrides[get_llm] = lambda: fake
    app.dependency_overrides[get_faq_search] = lambda: faq_search
    return fake


@pytest.fixture
async def phone(session, redis, faq_search, llm):
    """A patient with a made-up WhatsApp number, and a clinic with free times."""
    session.add_all(make_clinic())
    await session.flush()
    return Phone(session, redis, faq_search, llm)


@pytest.fixture
async def caller(session, redis, faq_search, llm, monkeypatch):
    """Someone who calls the clinic. The requests come in on the public port."""
    session.add_all(make_clinic())
    await session.flush()
    turns = Turns(same_session(session), redis, lambda: faq_search, lambda: llm)
    monkeypatch.setattr(vapi, "get_turns", lambda: turns)
    monkeypatch.setattr(settings, "vapi_webhook_secret", SecretStr(SECRET))
    transport = httpx.ASGITransport(app=vapi.webhook_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield Caller(client, session)

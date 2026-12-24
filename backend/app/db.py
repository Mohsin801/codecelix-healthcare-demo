from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings

engine = create_async_engine(
    settings.database_url(),
    pool_pre_ping=True,
    connect_args={"timeout": 10, "command_timeout": 30},  # seconds, so nothing waits for ever
    hide_parameters=True,  # an error in the log must not show a phone number or a message
)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session

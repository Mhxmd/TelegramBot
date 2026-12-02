import os
import tempfile
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.db import Base, create_engine


@pytest_asyncio.fixture
async def db_session() -> AsyncSession:
    test_url = os.getenv("TEST_DATABASE_URL")
    tmp_file = None
    if not test_url:
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        tmp_file = tmp.name
        test_url = f"sqlite+aiosqlite:///{tmp_file}"

    engine = create_engine(test_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    async with session_factory() as session:
        yield session

    await engine.dispose()
    if tmp_file and os.path.exists(tmp_file):
        os.remove(tmp_file)


@pytest_asyncio.fixture
async def session_factory():
    test_url = os.getenv("TEST_DATABASE_URL")
    tmp_file = None
    if not test_url:
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        tmp_file = tmp.name
        test_url = f"sqlite+aiosqlite:///{tmp_file}"

    engine = create_engine(test_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    yield factory

    await engine.dispose()
    if tmp_file and os.path.exists(tmp_file):
        os.remove(tmp_file)

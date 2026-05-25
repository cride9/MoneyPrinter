"""Database engine and session factory.

Supports SQLite (development) and PostgreSQL (production) via the
DATABASE_URL environment variable. Uses SQLAlchemy 2.0 async pattern.
"""

import os
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    f"sqlite+aiosqlite:///{Path(__file__).parent.parent.parent / 'moneyprinter.db'}",
)

# SQLite-specific configuration
_connect_args = {}
if DATABASE_URL.startswith("sqlite"):
    _connect_args["check_same_thread"] = False

engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    connect_args=_connect_args,
    pool_pre_ping=True,
)

async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def create_tables() -> None:
    """Create all tables defined in the ORM models.

    Only used for SQLite (no Alembic available) or one-shot setup.
    In production, use Alembic migrations instead.
    """
    import app.db.models  # noqa: F401, PLC0415
    from app.db.base import Base  # noqa: PLC0415

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

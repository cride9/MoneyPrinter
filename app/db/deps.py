"""FastAPI dependency injection for database sessions."""

from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import async_session_factory


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Yield an async database session, automatically closed after the request."""
    async with async_session_factory() as session:
        try:
            yield session
        finally:
            await session.close()

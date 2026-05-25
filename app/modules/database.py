"""SQLite deduplication database — prevents re-processing of Reddit posts.

Uses aiosqlite for async, non-blocking database access.
Maintains a processed_posts table with unique constraint on reddit_url.
"""

import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import aiosqlite  # type: ignore[import-untyped]

# Database file lives in the project root
DB_PATH = Path(__file__).parent.parent.parent / "moneyprinter.db"

# Singleton connection
_connection: Optional[aiosqlite.Connection] = None


async def _get_connection() -> aiosqlite.Connection:
    """Get or create the database connection, ensuring the schema exists."""
    global _connection

    if _connection is None:
        conn = await aiosqlite.connect(str(DB_PATH))
        conn.row_factory = aiosqlite.Row  # type: ignore[assignment]
        await conn.execute("PRAGMA journal_mode=WAL")
        await conn.execute("PRAGMA foreign_keys=ON")
        await _create_schema(conn)
        _connection = conn

    return _connection


async def _create_schema(conn: aiosqlite.Connection) -> None:
    """Create the processed_posts table if it doesn't exist."""
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS processed_posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reddit_post_id TEXT NOT NULL,
            reddit_url TEXT NOT NULL UNIQUE,
            title TEXT,
            subreddit TEXT,
            processed_at TIMESTAMP NOT NULL,
            status TEXT NOT NULL DEFAULT 'completed',
            rewrite_hash TEXT
        )
    """)
    await conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_reddit_post_id
        ON processed_posts(reddit_post_id)
    """)
    await conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_reddit_url
        ON processed_posts(reddit_url)
    """)
    await conn.commit()


async def is_processed(reddit_url: str) -> bool:
    """Check if a Reddit post URL has already been processed.

    Args:
        reddit_url: Full Reddit permalink/URL to check.

    Returns:
        True if the URL exists in the database (already processed).
    """
    conn = await _get_connection()
    cursor = await conn.execute(
        "SELECT 1 FROM processed_posts WHERE reddit_url = ? LIMIT 1",
        (reddit_url,),
    )
    row = await cursor.fetchone()
    return row is not None


async def is_post_id_processed(reddit_post_id: str) -> bool:
    """Check if a Reddit post ID has already been processed.

    Args:
        reddit_post_id: Reddit post ID (e.g., 't3_abc123').

    Returns:
        True if the post ID exists in the database.
    """
    conn = await _get_connection()
    cursor = await conn.execute(
        "SELECT 1 FROM processed_posts WHERE reddit_post_id = ? LIMIT 1",
        (reddit_post_id,),
    )
    row = await cursor.fetchone()
    return row is not None


async def mark_processed(
    reddit_post_id: str,
    reddit_url: str,
    title: str = "",
    subreddit: str = "",
    rewrite_hash: Optional[str] = None,
    status: str = "completed",
) -> bool:
    """Mark a Reddit post as processed.

    Args:
        reddit_post_id: Reddit post ID.
        reddit_url: Full Reddit permalink/URL.
        title: Post title.
        subreddit: Subreddit name.
        rewrite_hash: Optional hash of the rewritten text for dedup.
        status: Processing status (completed, failed, skipped).

    Returns:
        True if inserted, False if already existed (duplicate).
    """
    conn = await _get_connection()
    now = datetime.now(timezone.utc).isoformat()

    try:
        await conn.execute(
            """
            INSERT INTO processed_posts
                (reddit_post_id, reddit_url, title, subreddit, processed_at, status, rewrite_hash)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (reddit_post_id, reddit_url, title, subreddit, now, status, rewrite_hash),
        )
        await conn.commit()
        return True
    except aiosqlite.IntegrityError:
        # Duplicate URL — already exists
        return False


async def get_stats() -> dict:
    """Get database statistics.

    Returns:
        Dict with total_processed count and breakdown by subreddit.
    """
    conn = await _get_connection()

    cursor = await conn.execute("SELECT COUNT(*) as count FROM processed_posts")
    row = await cursor.fetchone()
    total = row["count"] if row else 0

    cursor = await conn.execute(
        "SELECT subreddit, COUNT(*) as count FROM processed_posts GROUP BY subreddit ORDER BY count DESC"
    )
    by_subreddit = {row["subreddit"]: row["count"] for row in await cursor.fetchall()}

    return {
        "total_processed": total,
        "by_subreddit": by_subreddit,
    }


async def close() -> None:
    """Close the database connection."""
    global _connection
    if _connection is not None:
        await _connection.close()
        _connection = None


def _hash_text(text: str) -> str:
    """Create a short hash of text for dedup comparison."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

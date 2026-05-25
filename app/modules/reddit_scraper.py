"""Reddit scraper — fetches posts from Reddit's JSON API (no auth required).

Uses old.reddit.com domain with a browser-like User-Agent to access
the public JSON API. Falls back to OAuth2 if client_id is configured.

Supports configurable subreddits and sort modes.
Built-in filtering rejects low-quality / deleted / NSFW posts.
"""

import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import List, Optional

import httpx

from app.config import get_config
from app.modules.database import is_processed, is_post_id_processed
from app.modules.text_normalizer import normalize_text

logger = logging.getLogger(__name__)

# ── Sort mode → Reddit JSON path mapping ────────────────────────
SORT_PATH_MAP = {
    "hot": "hot",
    "top_day": "top",
    "top_week": "top",
    "rising": "rising",
}

SORT_TIME_MAP = {
    "top_day": "day",
    "top_week": "week",
}

# Browser-like User-Agent to avoid 403 blocks
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36"
)

# ── OAuth (optional, for higher rate limits) ────────────────────
TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
API_BASE_OAUTH = "https://oauth.reddit.com"
API_BASE_PUBLIC = "https://old.reddit.com"

_cached_token: Optional[str] = None
_cached_token_expiry: float = 0.0


class RedditPost:
    """Normalized Reddit post data."""

    __slots__ = (
        "post_id", "title", "body", "subreddit", "author",
        "permalink", "url", "upvotes", "comment_count",
        "created_utc", "is_nsfw", "sort_mode",
    )

    def __init__(
        self, post_id: str, title: str, body: str, subreddit: str,
        author: str, permalink: str, url: str, upvotes: int,
        comment_count: int, created_utc: float, is_nsfw: bool,
        sort_mode: str = "",
    ):
        self.post_id = post_id
        self.title = title
        self.body = body
        self.subreddit = subreddit
        self.author = author
        self.permalink = permalink
        self.url = url
        self.upvotes = upvotes
        self.comment_count = comment_count
        self.created_utc = created_utc
        self.is_nsfw = is_nsfw
        self.sort_mode = sort_mode

    def to_dict(self) -> dict:
        return {
            "post_id": self.post_id,
            "title": self.title,
            "body": self.body,
            "subreddit": self.subreddit,
            "author": self.author,
            "permalink": self.permalink,
            "url": self.url,
            "upvotes": self.upvotes,
            "comment_count": self.comment_count,
            "created_utc": self.created_utc,
            "is_nsfw": self.is_nsfw,
            "sort_mode": self.sort_mode,
        }

    @property
    def full_text(self) -> str:
        return f"{self.title}\n\n{self.body}"

    @property
    def created_datetime(self) -> datetime:
        return datetime.fromtimestamp(self.created_utc, tz=timezone.utc)


# ── OAuth helpers (optional) ────────────────────────────────────

def _get_client_id() -> Optional[str]:
    """Get Reddit client_id from config or environment (optional)."""
    config = get_config()
    reddit_cfg = config.get("reddit", {})
    client_id = reddit_cfg.get("client_id", "")
    if not client_id:
        client_id = os.environ.get("REDDIT_CLIENT_ID", "")
    return client_id.strip() if client_id else None


async def _get_oauth_token(client_id: str) -> str:
    """Get OAuth2 access token for higher rate limits (optional)."""
    global _cached_token, _cached_token_expiry
    import time
    import base64

    if _cached_token and time.time() < _cached_token_expiry - 60:
        return _cached_token

    auth_str = base64.b64encode(f"{client_id}:".encode()).decode()
    headers = {
        "User-Agent": BROWSER_UA,
        "Content-Type": "application/x-www-form-urlencoded",
        "Authorization": f"Basic {auth_str}",
    }
    data = {
        "grant_type": "https://oauth.reddit.com/grants/installed_client",
        "device_id": "DO_NOT_TRACK_THIS_DEVICE",
    }

    async with httpx.AsyncClient() as client:
        response = await client.post(TOKEN_URL, headers=headers, data=data, timeout=15.0)
        response.raise_for_status()
        token_data = response.json()

    _cached_token = token_data.get("access_token", "")
    expires_in = token_data.get("expires_in", 3600)
    _cached_token_expiry = time.time() + expires_in

    if not _cached_token:
        raise RuntimeError("Reddit OAuth returned empty access token.")

    logger.info(f"Reddit OAuth token acquired (expires in {expires_in}s)")
    return _cached_token


# ── Filtering ───────────────────────────────────────────────────

def _should_reject(
    post: RedditPost, min_upvotes: int, min_comments: int,
    min_body_len: int, max_body_len: int, allow_nsfw: bool,
) -> Optional[str]:
    """Check if a post should be rejected. Returns reason or None."""
    if post.body in ("[deleted]", "[removed]", "") or post.title in ("[deleted]", "[removed]"):
        return "deleted_or_removed"
    if not post.body.strip():
        return "empty_body"
    if post.is_nsfw and not allow_nsfw:
        return "nsfw"
    if post.upvotes < min_upvotes:
        return f"below_min_upvotes ({post.upvotes} < {min_upvotes})"
    if post.comment_count < min_comments:
        return f"below_min_comments ({post.comment_count} < {min_comments})"
    body_len = len(post.body)
    if body_len < min_body_len:
        return f"too_short ({body_len} < {min_body_len})"
    if body_len > max_body_len:
        return f"too_long ({body_len} > {max_body_len})"
    return None


# ── Fetching ────────────────────────────────────────────────────

async def _fetch_subreddit_page(
    client: httpx.AsyncClient,
    subreddit: str,
    sort_mode: str,
    limit: int = 25,
    access_token: str = "",
) -> List[dict]:
    """Fetch a page of posts from a subreddit.

    Uses old.reddit.com JSON API by default (no auth needed).
    Falls back to oauth.reddit.com if access_token is provided.
    """
    sort_path = SORT_PATH_MAP.get(sort_mode, "hot")

    if access_token:
        base = API_BASE_OAUTH
    else:
        base = API_BASE_PUBLIC

    if sort_mode in ("top_day", "top_week"):
        time_filter = SORT_TIME_MAP.get(sort_mode, "week")
        url = f"{base}/r/{subreddit}/{sort_path}.json?t={time_filter}&limit={limit}&raw_json=1"
    else:
        url = f"{base}/r/{subreddit}/{sort_path}.json?limit={limit}&raw_json=1"

    headers = {"User-Agent": BROWSER_UA}
    if access_token:
        headers["Authorization"] = f"bearer {access_token}"

    try:
        response = await client.get(url, headers=headers, timeout=30.0)

        if response.status_code == 429:
            retry_after = response.headers.get("retry-after", "3")
            logger.warning(f"Rate limited on r/{subreddit} — waiting {retry_after}s")
            await asyncio.sleep(min(float(retry_after), 10))
            response = await client.get(url, headers=headers, timeout=30.0)

        if response.status_code == 401 and access_token:
            logger.warning(f"OAuth token expired for r/{subreddit}")
            return []

        response.raise_for_status()
        data = response.json()
    except httpx.HTTPStatusError as e:
        logger.warning(f"HTTP {e.response.status_code} fetching r/{subreddit} ({sort_mode})")
        return []
    except httpx.RequestError as e:
        logger.warning(f"Request error fetching r/{subreddit} ({sort_mode}): {e}")
        return []
    except ValueError as e:
        logger.warning(f"JSON parse error for r/{subreddit} ({sort_mode}): {e}")
        return []

    children = data.get("data", {}).get("children", [])
    return [c["data"] for c in children if c.get("data")]


def _parse_reddit_post(raw: dict, sort_mode: str = "") -> Optional[RedditPost]:
    """Parse a raw Reddit API post dict into a RedditPost object."""
    try:
        post_id = raw.get("id", "")
        if not post_id:
            return None
        permalink = raw.get("permalink", "")
        url = f"https://www.reddit.com{permalink}" if permalink else ""
        return RedditPost(
            post_id=post_id,
            title=raw.get("title", "").strip(),
            body=raw.get("selftext", "").strip(),
            subreddit=raw.get("subreddit", ""),
            author=raw.get("author", "[unknown]"),
            permalink=permalink,
            url=url,
            upvotes=raw.get("ups", 0) or raw.get("score", 0),
            comment_count=raw.get("num_comments", 0),
            created_utc=raw.get("created_utc", 0.0),
            is_nsfw=raw.get("over_18", False),
            sort_mode=sort_mode,
        )
    except Exception as e:
        logger.warning(f"Failed to parse Reddit post: {e}")
        return None


# ── Main scraper ────────────────────────────────────────────────

async def scrape_subreddits(
    subreddits: Optional[List[str]] = None,
    sort_mode: str = "top_week",
    limit: int = 25,
) -> List[RedditPost]:
    """Scrape posts from multiple subreddits with filtering and dedup.

    Uses public API (old.reddit.com) by default — no credentials needed.
    If reddit.client_id is configured, uses OAuth2 for higher rate limits.

    Args:
        subreddits: List of subreddit names. If None, uses config defaults.
        sort_mode: Sort mode (hot, top_day, top_week, rising).
        limit: Max posts to fetch per subreddit.

    Returns:
        List of RedditPost objects that passed all filters.
    """
    config = get_config()
    reddit_cfg = config.get("reddit", {})
    filter_cfg = config.get("filtering", {})

    if subreddits is None:
        subreddits = reddit_cfg.get("subreddits", [
            "AmItheAsshole", "AITAH", "relationship_advice",
            "TrueOffMyChest", "tifu", "pettyrevenge",
            "prorevenge", "MaliciousCompliance",
        ])
    resolved_subreddits: List[str] = subreddits  # type: ignore[assignment]

    # Try OAuth if client_id is configured, otherwise use public API
    access_token = ""
    client_id = _get_client_id()
    if client_id:
        try:
            access_token = await _get_oauth_token(client_id)
            logger.info("Using OAuth2 (higher rate limits)")
        except Exception as e:
            logger.warning(f"OAuth failed ({e}), falling back to public API")

    request_delay = reddit_cfg.get("request_delay", 2.0)
    min_upvotes = filter_cfg.get("min_upvotes", 100)
    min_comments = filter_cfg.get("min_comments", 10)
    min_body_len = filter_cfg.get("min_body_length", 200)
    max_body_len = filter_cfg.get("max_body_length", 8000)
    allow_nsfw = filter_cfg.get("allow_nsfw", False)

    all_posts: List[RedditPost] = []
    rejected_counts: dict[str, int] = {}
    skipped_duplicates = 0

    async with httpx.AsyncClient() as client:
        for subreddit in resolved_subreddits:
            logger.info(f"Scraping r/{subreddit} ({sort_mode})...")

            raw_posts = await _fetch_subreddit_page(
                client=client, subreddit=subreddit,
                sort_mode=sort_mode, limit=limit,
                access_token=access_token,
            )

            logger.info(f"  r/{subreddit}: got {len(raw_posts)} raw posts from API")

            for raw in raw_posts:
                post = _parse_reddit_post(raw, sort_mode=sort_mode)
                if post is None:
                    continue

                if await is_processed(post.url) or await is_post_id_processed(post.post_id):
                    skipped_duplicates += 1
                    continue

                rejection = _should_reject(
                    post, min_upvotes, min_comments,
                    min_body_len, max_body_len, allow_nsfw,
                )
                if rejection:
                    rejected_counts[rejection] = rejected_counts.get(rejection, 0) + 1
                    continue

                post.title = normalize_text(post.title)
                post.body = normalize_text(post.body)
                all_posts.append(post)

            if request_delay > 0:
                await asyncio.sleep(request_delay)

    logger.info(
        f"Scraped {len(all_posts)} valid posts "
        f"({skipped_duplicates} duplicates, "
        f"{sum(rejected_counts.values())} rejected: {dict(rejected_counts)})"
    )

    return all_posts


async def scrape_single_subreddit(
    subreddit: str, sort_mode: str = "top_week", limit: int = 25,
) -> List[RedditPost]:
    """Scrape a single subreddit (convenience wrapper)."""
    return await scrape_subreddits(
        subreddits=[subreddit], sort_mode=sort_mode, limit=limit,
    )

"""Pydantic models for API request/response schemas."""

from typing import Optional

from pydantic import BaseModel, Field


# ── Story Generation (existing) ──────────────────────────────────

class StoryGenerateRequest(BaseModel):
    """Request to generate a story via AI."""

    genre: str = Field(default="scary", description="Story genre")
    word_count: int = Field(default=60, ge=20, le=300, description="Target word count")


class StoryGenerateResponse(BaseModel):
    """Response with generated story."""

    text: str
    word_count: int


# ── Render (existing) ────────────────────────────────────────────

class RenderRequest(BaseModel):
    """Request to render a video."""

    text: str = Field(..., min_length=10, max_length=10000, description="Text to convert to speech")
    voice: str = Field(default="en-US-AriaNeural", description="Edge TTS voice name")
    pitch: Optional[str] = Field(default=None, description="Voice pitch (e.g., +5Hz, -2Hz)")
    rate: Optional[str] = Field(default=None, description="Voice rate (e.g., +10%, -5%)")


class RenderResponse(BaseModel):
    """Response with render result."""

    status: str
    output_file: Optional[str] = None
    duration_seconds: Optional[float] = None
    message: Optional[str] = None


# ── Voices (existing) ────────────────────────────────────────────

class VoiceInfo(BaseModel):
    """Information about a TTS voice."""

    name: str
    locale: str
    gender: str
    friendly_name: str


class VoicesResponse(BaseModel):
    """Response with available voices."""

    voices: list[VoiceInfo]


# ── Config (existing) ────────────────────────────────────────────

class ConfigUpdateRequest(BaseModel):
    """Request to update configuration."""

    section: str = Field(..., description="Config section to update (ai, story, tts, video, subtitles, reddit, etc.)")
    data: dict = Field(..., description="New config values for the section")


# ── Log (existing) ───────────────────────────────────────────────

class LogMessage(BaseModel):
    """A single log message sent over WebSocket."""

    timestamp: str
    level: str  # "info", "success", "warning", "error"
    message: str
    step: Optional[str] = None  # Current pipeline step
    progress: Optional[float] = None  # 0.0 to 1.0


# ── Reddit Scraping (new) ────────────────────────────────────────

class ScrapeRequest(BaseModel):
    """Request to scrape Reddit for stories."""

    subreddits: Optional[list[str]] = Field(
        default=None,
        description="List of subreddits to scrape. If None, uses config defaults.",
    )
    sort_mode: str = Field(
        default="top_week",
        description="Sort mode: hot, top_day, top_week, rising",
    )
    limit: int = Field(
        default=25,
        ge=5,
        le=100,
        description="Max posts to fetch per subreddit",
    )
    include_comments: bool = Field(
        default=False,
        description="Whether to fetch top comments for each post",
    )


class RedditPostResponse(BaseModel):
    """A single Reddit post with metadata and virality score."""

    post_id: str
    title: str
    body: str
    subreddit: str
    author: str
    permalink: str
    url: str
    upvotes: int
    comment_count: int
    created_utc: float
    is_nsfw: bool
    sort_mode: str
    virality_score: int = Field(default=0, description="Heuristic virality score 1-100")
    virality_breakdown: dict = Field(default_factory=dict, description="Score breakdown by category")


class ScrapeResponse(BaseModel):
    """Response from a Reddit scrape operation."""

    status: str
    total_fetched: int = Field(default=0, description="Total valid posts after filtering")
    posts: list[RedditPostResponse] = Field(default_factory=list, description="Scored posts sorted by virality")
    duplicates_skipped: int = Field(default=0)
    rejected: dict = Field(default_factory=dict, description="Rejection reason → count")


# ── Rewrite & Render (new) ───────────────────────────────────────

class RewriteRenderRequest(BaseModel):
    """Request to rewrite a Reddit post and render it as a video."""

    post_id: str = Field(..., description="Reddit post ID")
    title: str = Field(..., description="Post title")
    body: str = Field(..., description="Post body/selftext")
    url: str = Field(default="", description="Reddit URL for dedup tracking")
    subreddit: str = Field(default="", description="Subreddit name")
    voice: str = Field(default="en-US-AriaNeural", description="Edge TTS voice name")
    pitch: Optional[str] = Field(default=None, description="Voice pitch")
    rate: Optional[str] = Field(default=None, description="Voice rate")
    custom_prompt: Optional[str] = Field(default=None, description="Override rewrite prompt")


class RewriteResponse(BaseModel):
    """Response from the rewrite step (dry-run, no render)."""

    original_title: str
    rewritten_text: str
    word_count: int
    rewrite_hash: str


# ── Database Stats (new) ─────────────────────────────────────────

class DbStatsResponse(BaseModel):
    """Database statistics response."""

    total_processed: int
    by_subreddit: dict

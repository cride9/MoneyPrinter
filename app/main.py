"""FastAPI backend — REST endpoints + WebSocket for real-time render logs.

Supports three content sources:
  1. Reddit scraping (new) — fetch, filter, score, rewrite, render
  2. AI story generation (existing) — generate stories via OpenAI-compatible API
  3. Manual text input (existing) — paste your own script
"""

import asyncio
import json
import os
import traceback
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from fastapi import Depends, FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_active_user
from app.auth.routes import router as auth_router
from app.billing.routes import router as billing_router
from app.billing.webhook import router as billing_webhook_router
from app.config import load_config, save_config, get_config
from app.db.deps import get_db
from app.models import (
    StoryGenerateRequest,
    StoryGenerateResponse,
    RenderRequest,
    RenderResponse,
    VoicesResponse,
    ConfigUpdateRequest,
    LogMessage,
    ScrapeRequest,
    ScrapeResponse,
    RedditPostResponse,
    RewriteRenderRequest,
    RewriteResponse,
    DbStatsResponse,
)
from app.modules.tts import list_voices
from app.modules.story import generate_story
from app.modules.renderer import render_video, render_from_reddit
from app.modules.reddit_scraper import scrape_subreddits, RedditPost
from app.modules.virality import batch_score
from app.modules.rewrite import rewrite_post, hash_rewrite
from app.modules.database import get_stats

app = FastAPI(title="MoneyPrinter", version="3.0.0")


def _deep_merge(base: dict, override: dict) -> None:
    """Recursively merge override into base (mutates base)."""
    for key, value in override.items():
        if key in base and isinstance(base[key], dict) and isinstance(value, dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value


# ── CORS ──────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Restrict in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routers ───────────────────────────────────────────────────
app.include_router(auth_router)
app.include_router(billing_router)
app.include_router(billing_webhook_router)

# ── In-memory cache for the latest scrape results ────────────────
_scrape_cache: List[dict] = []
_scrape_cache_lock = asyncio.Lock()

# ── WebSocket connections ──────────────────────────────────────
active_connections: List[WebSocket] = []


def _now() -> str:
    return datetime.now().strftime("%H:%M:%S")


async def _broadcast_log(level: str, message: str, step: str = "", progress: float | None = None) -> None:
    """Send a log message to all connected WebSocket clients."""
    log_msg = LogMessage(
        timestamp=_now(),
        level=level,
        message=message,
        step=step,
        progress=progress,
    )
    data = log_msg.model_dump_json()
    dead: list[WebSocket] = []
    for ws in active_connections:
        try:
            await ws.send_text(data)
        except Exception:
            dead.append(ws)
    for ws in dead:
        if ws in active_connections:
            active_connections.remove(ws)


# ── Startup check ──────────────────────────────────────────────
@app.on_event("startup")
async def startup_check():
    """Verify FFmpeg is available on startup."""
    import subprocess
    try:
        subprocess.run(["ffmpeg", "-version"], capture_output=True, check=True)
    except (subprocess.CalledProcessError, FileNotFoundError):
        print("[!] WARNING: FFmpeg not found in PATH. Video rendering will fail.")
    else:
        print("[OK] FFmpeg found - ready to render.")


@app.on_event("shutdown")
async def shutdown_cleanup():
    """Cleanly dispose database connections on shutdown to prevent hangs."""
    from app.db import engine
    from app.modules import database as old_db
    await engine.dispose()
    await old_db.close()


# ═══════════════════════════════════════════════════════════════
# Config Endpoints (per-user, DB-backed)
# ═══════════════════════════════════════════════════════════════

@app.get("/api/config")
async def api_get_config(
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get the current user's configuration."""
    from app.config import get_user_config
    return await get_user_config(current_user.id, db)


@app.patch("/api/config")
async def api_update_config(
    data: dict,
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Update the current user's configuration (partial deep merge)."""
    from app.config import get_user_config, save_user_config
    current = await get_user_config(current_user.id, db)
    _deep_merge(current, data)
    await save_user_config(current_user.id, current, db)
    return {"status": "ok"}


@app.post("/api/config/reset")
async def api_reset_config(
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Reset user config to system defaults."""
    from app.config import reset_user_config
    return await reset_user_config(current_user.id, db)


@app.get("/api/user/history")
async def api_user_history(
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get the current user's render history."""
    from sqlalchemy import select
    from app.db.models import RenderedVideo
    result = await db.execute(
        select(RenderedVideo)
        .where(RenderedVideo.user_id == current_user.id)
        .order_by(RenderedVideo.created_at.desc())
        .limit(50)
    )
    videos = result.scalars().all()
    return [
        {
            "id": v.id,
            "source_type": v.source_type,
            "ai_backend_used": v.ai_backend_used,
            "output_filename": v.output_filename,
            "output_path": v.output_path,
            "duration_seconds": v.duration_seconds,
            "status": v.status,
            "created_at": v.created_at.isoformat() if v.created_at else "",
        }
        for v in videos
    ]


# ═══════════════════════════════════════════════════════════════
# Voice Endpoints
# ═══════════════════════════════════════════════════════════════

@app.get("/api/voices", response_model=VoicesResponse)
async def api_list_voices():
    """List available Edge TTS voices."""
    try:
        voices = await list_voices()
        return VoicesResponse(voices=voices)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to list voices: {str(e)}")


# ═══════════════════════════════════════════════════════════════
# Story Generation (existing — AI-generated stories)
# ═══════════════════════════════════════════════════════════════

@app.post("/api/generate-story", response_model=StoryGenerateResponse)
async def api_generate_story(req: StoryGenerateRequest):
    """Generate a story using the configured AI API."""
    try:
        await _broadcast_log("info", f"Generating {req.genre} story ({req.word_count} words)...", step="story")
        text = await generate_story(
            genre=req.genre,
            word_count=req.word_count,
        )
        word_count = len(text.split())
        await _broadcast_log("success", f"Story generated — {word_count} words", step="story")
        return StoryGenerateResponse(text=text, word_count=word_count)
    except Exception as e:
        await _broadcast_log("error", str(e), step="story")
        raise HTTPException(status_code=500, detail=str(e))


# ═══════════════════════════════════════════════════════════════
# Reddit Scraping (new)
# ═══════════════════════════════════════════════════════════════

@app.post("/api/scrape-reddit", response_model=ScrapeResponse)
async def api_scrape_reddit(req: ScrapeRequest):
    """Scrape Reddit for stories, apply filters, score by virality."""
    global _scrape_cache

    try:
        await _broadcast_log(
            "info",
            f"Scraping {len(req.subreddits or ['all configured'])} subreddit(s) ({req.sort_mode})...",
            step="scrape",
        )

        posts = await scrape_subreddits(
            subreddits=req.subreddits,
            sort_mode=req.sort_mode,
            limit=req.limit,
        )

        if not posts:
            await _broadcast_log("warning", "No posts found matching criteria.", step="scrape")
            return ScrapeResponse(status="empty", total_fetched=0, posts=[])

        # Score by virality
        scored = batch_score(posts)

        # Convert to response models
        post_responses = []
        for d in scored:
            post_responses.append(RedditPostResponse(
                post_id=d["post_id"],
                title=d["title"],
                body=d["body"],
                subreddit=d["subreddit"],
                author=d["author"],
                permalink=d["permalink"],
                url=d["url"],
                upvotes=d["upvotes"],
                comment_count=d["comment_count"],
                created_utc=d["created_utc"],
                is_nsfw=d["is_nsfw"],
                sort_mode=d["sort_mode"],
                virality_score=d["virality_score"],
                virality_breakdown=d["virality_breakdown"],
            ))

        # Cache for retrieval
        cache_data = [p.model_dump() for p in post_responses]
        async with _scrape_cache_lock:
            _scrape_cache = cache_data

        await _broadcast_log(
            "success",
            f"Scraped {len(post_responses)} posts. Top score: {post_responses[0].virality_score if post_responses else 0}/100",
            step="scrape",
        )

        return ScrapeResponse(
            status="ok",
            total_fetched=len(post_responses),
            posts=post_responses,
            duplicates_skipped=0,
            rejected={},
        )

    except Exception as e:
        await _broadcast_log("error", f"Scrape failed: {str(e)}", step="scrape")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/reddit-posts", response_model=ScrapeResponse)
async def api_get_cached_posts():
    """Get the most recent scrape results from cache."""
    global _scrape_cache

    async with _scrape_cache_lock:
        posts = [RedditPostResponse(**d) for d in _scrape_cache]

    return ScrapeResponse(
        status="ok" if posts else "empty",
        total_fetched=len(posts),
        posts=posts,
    )


# ═══════════════════════════════════════════════════════════════
# Rewrite & Render (new — Reddit pipeline)
# ═══════════════════════════════════════════════════════════════

@app.post("/api/rewrite", response_model=RewriteResponse)
async def api_rewrite_post(req: RewriteRenderRequest):
    """Rewrite a Reddit post for TTS narration (dry-run, no render)."""
    try:
        await _broadcast_log("info", "Rewriting post for TTS narration...", step="rewrite")

        rewritten = await rewrite_post(
            title=req.title,
            body=req.body,
            custom_prompt=req.custom_prompt,
        )

        wc = len(rewritten.split())
        rw_hash = hash_rewrite(rewritten)

        await _broadcast_log("success", f"Rewrite complete — {wc} words", step="rewrite")

        return RewriteResponse(
            original_title=req.title,
            rewritten_text=rewritten,
            word_count=wc,
            rewrite_hash=rw_hash,
        )
    except Exception as e:
        await _broadcast_log("error", str(e), step="rewrite")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/rewrite-and-render", response_model=RenderResponse)
async def api_rewrite_and_render(
    req: RewriteRenderRequest,
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Rewrite a Reddit post and render the full video pipeline."""
    # Check quota
    from app.billing.quota import check_render_quota, increment_render_count
    allowed, backend, _ = await check_render_quota(current_user, db)
    if not allowed:
        raise HTTPException(status_code=402, detail=backend)

    try:
        import uuid
        render_id = uuid.uuid4().hex[:12]

        # Broadcast logs via callback
        async def log_callback(msg: str):
            level_map = {"✅": "success", "❌": "error", "⚠": "warning"}
            level = "info"
            for emoji, lvl in level_map.items():
                if msg.startswith(emoji): level = lvl; break
            if "failed" in msg.lower(): level = "error"
            emoji_map = {"🔊": "tts", "✂️": "video", "💬": "subtitles", "🎬": "composite", "📝": "rewrite"}
            step = ""
            for emoji, s in emoji_map.items():
                if emoji in msg: step = s; break
            await _broadcast_log(level, msg, step=step)

        output_file = await render_from_reddit(
            title=req.title, body=req.body, url=req.url,
            subreddit=req.subreddit, post_id=req.post_id,
            voice=req.voice, pitch=req.pitch, rate=req.rate,
            custom_prompt=req.custom_prompt, render_id=render_id,
            on_log=log_callback,
        )

        from app.modules.video import get_video_duration
        duration = get_video_duration(output_file)
        filename = os.path.basename(output_file)

        # Save to history
        from app.db.models import RenderedVideo
        db.add(RenderedVideo(
            user_id=current_user.id, source_type="reddit",
            ai_backend_used=backend, output_filename=filename,
            output_path=output_file, duration_seconds=int(duration),
            status="completed",
        ))
        await increment_render_count(current_user, db)

        await _broadcast_log("success", f"Render complete! Duration: {duration:.1f}s. File: {filename}", step="done", progress=1.0)
        return RenderResponse(status="complete", output_file=output_file, duration_seconds=round(duration, 1))
    except Exception as e:
        tb = traceback.format_exc()
        await _broadcast_log("error", f"Render failed: {str(e)}\n{tb}")
        raise HTTPException(status_code=500, detail=str(e))


# ═══════════════════════════════════════════════════════════════
# Render (existing — manual/AI text)
# ═══════════════════════════════════════════════════════════════

@app.post("/api/render", response_model=RenderResponse)
async def api_render(
    req: RenderRequest,
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Start the full render pipeline (manual or AI-generated text)."""
    # Check quota
    from app.billing.quota import check_render_quota, increment_render_count
    allowed, backend, _ = await check_render_quota(current_user, db)
    if not allowed:
        raise HTTPException(status_code=402, detail=backend)

    try:
        import uuid
        render_id = uuid.uuid4().hex[:12]

        async def log_callback(msg: str):
            level_map = {"✅": "success", "❌": "error", "⚠": "warning"}
            level = "info"
            for emoji, lvl in level_map.items():
                if msg.startswith(emoji): level = lvl; break
            if "failed" in msg.lower(): level = "error"
            emoji_map = {"🔊": "tts", "✂️": "video", "💬": "subtitles", "🎬": "composite"}
            step = ""
            for emoji, s in emoji_map.items():
                if emoji in msg: step = s; break
            await _broadcast_log(level, msg, step=step)

        output_file = await render_video(
            text=req.text, voice=req.voice, pitch=req.pitch,
            rate=req.rate, render_id=render_id, on_log=log_callback,
        )

        from app.modules.video import get_video_duration
        duration = get_video_duration(output_file)
        filename = os.path.basename(output_file)

        # Save to history
        from app.db.models import RenderedVideo
        db.add(RenderedVideo(
            user_id=current_user.id, source_type="manual",
            ai_backend_used=backend, output_filename=filename,
            output_path=output_file, duration_seconds=int(duration),
            status="completed",
        ))
        await increment_render_count(current_user, db)

        await _broadcast_log("success", f"Render complete! Duration: {duration:.1f}s. File: {filename}", step="done", progress=1.0)
        return RenderResponse(status="complete", output_file=output_file, duration_seconds=round(duration, 1))
    except Exception as e:
        tb = traceback.format_exc()
        await _broadcast_log("error", f"Render failed: {str(e)}\n{tb}")
        raise HTTPException(status_code=500, detail=str(e))


# ═══════════════════════════════════════════════════════════════
# Database Stats
# ═══════════════════════════════════════════════════════════════

@app.get("/api/db-stats", response_model=DbStatsResponse)
async def api_db_stats():
    """Get database statistics."""
    try:
        stats = await get_stats()
        return DbStatsResponse(**stats)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to get DB stats: {str(e)}")


# ═══════════════════════════════════════════════════════════════
# Download
# ═══════════════════════════════════════════════════════════════

@app.get("/api/download/{filename}")
async def download_file(filename: str):
    """Download a rendered video from the output directory."""
    config = get_config()
    output_dir = config.get("video", {}).get("output_dir", "output")
    file_path = Path(output_dir) / filename

    if not file_path.exists():
        raise HTTPException(status_code=404, detail=f"File not found: {filename}")

    return FileResponse(
        path=str(file_path),
        media_type="video/mp4",
        filename=filename,
    )


# ═══════════════════════════════════════════════════════════════
# WebSocket
# ═══════════════════════════════════════════════════════════════

@app.websocket("/ws/logs")
async def websocket_logs(ws: WebSocket):
    """WebSocket endpoint for real-time log streaming."""
    await ws.accept()
    active_connections.append(ws)
    try:
        await ws.send_text(
            LogMessage(
                timestamp=_now(),
                level="info",
                message="Connected to MoneyPrinter. Ready to render!",
                step="init",
            ).model_dump_json()
        )
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        if ws in active_connections:
            active_connections.remove(ws)


# ═══════════════════════════════════════════════════════════════
# Static Files / Frontend
# ═══════════════════════════════════════════════════════════════

STATIC_DIR = Path(__file__).parent / "static"

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def serve_frontend():
    """Serve the main frontend page."""
    index_path = STATIC_DIR / "index.html"
    if index_path.exists():
        return FileResponse(str(index_path))
    return {"message": "MoneyPrinter API is running. Frontend not found in static/"}

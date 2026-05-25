"""Render pipeline orchestrator — ties TTS, video, subtitles, and FFmpeg together.

Supports two entry points:
  1. render_video() — render from plain text (manual/AI)
  2. render_from_reddit() — rewrite Reddit post then render

Each render gets a unique ID for isolated temp files — prevents
race conditions when multiple users render simultaneously.
"""

import asyncio
import os
import subprocess
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from app.config import get_config
from app.modules.tts import generate_tts, get_audio_duration
from app.modules.video import cut_clip_for_audio
from app.modules.subtitles import generate_ass_subtitles
from app.modules.rewrite import rewrite_post, hash_rewrite
from app.modules.database import mark_processed


async def render_video(
    text: str,
    voice: str = "en-US-AriaNeural",
    pitch: str | None = None,
    rate: str | None = None,
    render_id: str | None = None,
    on_log: Callable | None = None,
) -> str:
    """Full render pipeline: TTS → cut video → subtitles → composite.

    Args:
        text: Text to convert to speech.
        voice: Edge TTS voice name.
        pitch: Voice pitch adjustment.
        rate: Voice rate adjustment.
        render_id: Unique ID for this render (UUID if not provided).
        on_log: Optional callback(str) for progress messages.

    Returns:
        Path to the final rendered video.

    Raises:
        RuntimeError: On any pipeline failure.
    """
    config = get_config()
    video_cfg = config.get("video", {})
    base_output = str(video_cfg.get("output_dir", "output"))
    render_id = render_id or uuid.uuid4().hex[:12]

    # Per-render temp directory — prevents concurrent render collisions
    work_dir = os.path.join(base_output, render_id)
    os.makedirs(work_dir, exist_ok=True)

    def log(msg: str) -> None:
        if on_log:
            on_log(msg)

    # ── Step 1: TTS ────────────────────────────────────────────
    log("🔊 Generating TTS audio...")
    t_start = time.time()

    try:
        audio_path, words = await generate_tts(
            text=text,
            voice=voice,
            pitch=pitch,
            rate=rate,
            output_dir=work_dir,
        )
    except Exception as e:
        raise RuntimeError(f"TTS generation failed: {str(e)}")

    audio_duration = get_audio_duration(audio_path)
    tts_elapsed = time.time() - t_start
    log(f"✅ TTS complete — {audio_duration:.1f}s audio, {len(words)} words ({tts_elapsed:.1f}s)")

    # ── Step 2 & 3: Cut video + generate subtitles (parallel) ──
    log("✂️ Cutting clip & generating subtitles (parallel)...")
    t_start = time.time()

    subs_path = os.path.join(work_dir, "subs.ass")

    try:
        clip_path, _ = await asyncio.gather(
            asyncio.to_thread(
                cut_clip_for_audio,
                audio_duration=audio_duration,
                output_dir=work_dir,
            ),
            asyncio.to_thread(
                generate_ass_subtitles,
                words,
                subs_path,
            ),
        )
    except FileNotFoundError as e:
        raise RuntimeError(str(e))
    except Exception as e:
        raise RuntimeError(f"Video cut or subtitle generation failed: {str(e)}")

    parallel_elapsed = time.time() - t_start
    log(f"✅ Clip + subtitles ready — {len(words)} words ({parallel_elapsed:.1f}s)")

    # ── Step 4: FFmpeg composite ───────────────────────────────
    log("🎬 Compositing final video (FFmpeg)...")
    t_start = time.time()

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    # Final output goes to base output dir with a recognizable name
    output_file = os.path.join(base_output, f"final_{timestamp}_{render_id}.mp4")

    try:
        _composite_video(
            clip_path=clip_path,
            audio_path=audio_path,
            subs_path=subs_path,
            output_path=output_file,
            work_dir=work_dir,
        )
    except Exception as e:
        raise RuntimeError(f"FFmpeg compositing failed: {str(e)}")

    composite_elapsed = time.time() - t_start
    log(f"✅ Video ready! — {output_file} ({composite_elapsed:.1f}s)")

    return output_file


async def render_from_reddit(
    title: str,
    body: str,
    url: str = "",
    subreddit: str = "",
    post_id: str = "",
    voice: str = "en-US-AriaNeural",
    pitch: str | None = None,
    rate: str | None = None,
    custom_prompt: str | None = None,
    render_id: str | None = None,
    on_log: Callable | None = None,
) -> str:
    """Reddit pipeline: rewrite → TTS → cut video → subtitles → composite.

    Also marks the post as processed in the dedup database.
    Each render gets a unique work directory to prevent collisions.
    """
    config = get_config()
    video_cfg = config.get("video", {})
    base_output = str(video_cfg.get("output_dir", "output"))
    render_id = render_id or uuid.uuid4().hex[:12]

    # Per-render temp directory — prevents concurrent render collisions
    work_dir = os.path.join(base_output, render_id)
    os.makedirs(work_dir, exist_ok=True)

    def log(msg: str) -> None:
        if on_log:
            on_log(msg)

    # ── Step 0: Rewrite Reddit post for TTS ────────────────────
    log("📝 Rewriting Reddit post for narration...")
    t_start = time.time()

    try:
        rewritten = await rewrite_post(
            title=title,
            body=body,
            custom_prompt=custom_prompt,
        )
    except Exception as e:
        raise RuntimeError(f"Rewrite failed: {str(e)}")

    rewrite_elapsed = time.time() - t_start
    rw_hash = hash_rewrite(rewritten)
    log(f"✅ Rewrite complete — {len(rewritten.split())} words ({rewrite_elapsed:.1f}s)")

    # ── Step 1: TTS ────────────────────────────────────────────
    log("🔊 Generating TTS audio...")
    t_start = time.time()

    try:
        audio_path, words = await generate_tts(
            text=rewritten,
            voice=voice,
            pitch=pitch,
            rate=rate,
            output_dir=work_dir,
        )
    except Exception as e:
        # Mark as failed in DB
        if url:
            await mark_processed(
                reddit_post_id=post_id, reddit_url=url,
                title=title, subreddit=subreddit, status="failed_tts",
            )
        raise RuntimeError(f"TTS generation failed: {str(e)}")

    audio_duration = get_audio_duration(audio_path)
    tts_elapsed = time.time() - t_start
    log(f"✅ TTS complete — {audio_duration:.1f}s audio, {len(words)} words ({tts_elapsed:.1f}s)")

    # ── Step 2 & 3: Cut video + generate subtitles (parallel) ──
    log("✂️ Cutting clip & generating subtitles (parallel)...")
    t_start = time.time()

    subs_path = os.path.join(work_dir, "subs.ass")

    try:
        clip_path, _ = await asyncio.gather(
            asyncio.to_thread(
                cut_clip_for_audio,
                audio_duration=audio_duration,
                output_dir=work_dir,
            ),
            asyncio.to_thread(
                generate_ass_subtitles,
                words,
                subs_path,
            ),
        )
    except FileNotFoundError as e:
        raise RuntimeError(str(e))
    except Exception as e:
        raise RuntimeError(f"Video cut or subtitle generation failed: {str(e)}")

    parallel_elapsed = time.time() - t_start
    log(f"✅ Clip + subtitles ready — {len(words)} words ({parallel_elapsed:.1f}s)")

    # ── Step 4: FFmpeg composite ───────────────────────────────
    log("🎬 Compositing final video (FFmpeg)...")
    t_start = time.time()

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_file = os.path.join(base_output, f"final_{timestamp}_{render_id}.mp4")

    try:
        _composite_video(
            clip_path=clip_path,
            audio_path=audio_path,
            subs_path=subs_path,
            output_path=output_file,
            work_dir=work_dir,
        )
    except Exception as e:
        if url:
            await mark_processed(
                reddit_post_id=post_id, reddit_url=url,
                title=title, subreddit=subreddit, status="failed_composite",
            )
        raise RuntimeError(f"FFmpeg compositing failed: {str(e)}")

    composite_elapsed = time.time() - t_start
    log(f"✅ Video ready! — {output_file} ({composite_elapsed:.1f}s)")

    # ── Mark as processed ──────────────────────────────────────
    if url:
        await mark_processed(
            reddit_post_id=post_id, reddit_url=url,
            title=title, subreddit=subreddit,
            rewrite_hash=rw_hash, status="completed",
        )

    return output_file


def _composite_video(
    clip_path: str,
    audio_path: str,
    subs_path: str,
    output_path: str,
    work_dir: str = "",
) -> None:
    """Run FFmpeg to burn subtitles into the video and merge audio.

    Uses libass for GPU-accelerated subtitle rendering with full ASS tag support.
    """
    config = get_config()
    video_cfg = config.get("video", {})
    width = video_cfg.get("resolution_width", 1080)
    height = video_cfg.get("resolution_height", 1920)
    encoder = video_cfg.get("encoder", "libx264")

    # Build encoder-specific arguments
    if encoder == "h264_nvenc":
        encoder_args = [
            "-c:v", "h264_nvenc",
            "-preset", "p4",
            "-rc", "vbr",
            "-tune", "hq",
            "-cq", "22",
            "-b:v", "0",
            "-bf", "3",
            "-spatial-aq", "1",
        ]
    else:
        encoder_args = [
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "22",
        ]

    cmd = [
        "ffmpeg",
        "-i", clip_path,
        "-i", audio_path,
        "-vf",
        f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},"
        f"ass={Path(subs_path).as_posix()}",
        *encoder_args,
        "-c:a", "aac",
        "-b:a", "128k",
        "-shortest",
        "-y",
        output_path,
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        stderr_lines = result.stderr.strip().split("\n")
        error_lines = [l for l in stderr_lines if "error" in l.lower() or "Error" in l]
        error_msg = "\n".join(error_lines[-5:]) if error_lines else result.stderr[-500:]
        raise RuntimeError(f"FFmpeg failed with exit code {result.returncode}:\n{error_msg}")

    if not os.path.isfile(output_path):
        raise RuntimeError(f"FFmpeg ran but output file was not created: {output_path}")

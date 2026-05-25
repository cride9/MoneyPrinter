"""Video processing — cut random segment from Minecraft parkour source."""

import os
import random
import subprocess
from pathlib import Path

from app.config import get_config


def get_video_duration(video_path: str) -> float:
    """Get video duration in seconds using FFprobe."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        video_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"FFprobe failed for '{video_path}': {result.stderr}\n"
            "Make sure FFmpeg is installed and the file exists."
        )
    try:
        return float(result.stdout.strip())
    except ValueError:
        raise RuntimeError(
            f"Could not parse duration from FFprobe output: {result.stdout}"
        )


def cut_video_clip(
    source_path: str,
    output_path: str,
    target_duration: float,
    padding: float = 1.0,
) -> str:
    """Cut a random segment from the source video matching the target duration.

    Uses stream-copy (-c:v copy) for near-instant cutting — the clip is only
    re-encoded once during the final FFmpeg composite step.

    Args:
        source_path: Path to the source parkour video.
        output_path: Where to save the cut clip.
        target_duration: Desired clip duration in seconds.
        padding: Extra seconds added on each side of the clip.
                 Increased from 0.5 to 1.0 since stream-copy cuts at keyframes.

    Returns:
        Path to the cut clip.

    Raises:
        FileNotFoundError: If source video doesn't exist.
        RuntimeError: If source video is too short.
    """
    if not os.path.isfile(source_path):
        raise FileNotFoundError(
            f"Parkour source video not found: {source_path}\n"
            "Place your Minecraft parkour video at this path or update config.yaml."
        )

    total_duration = get_video_duration(source_path)
    clip_duration = target_duration + (padding * 2)

    if clip_duration >= total_duration:
        raise RuntimeError(
            f"Source video too short. "
            f"Need {clip_duration:.1f}s (audio: {target_duration:.1f}s + padding: {padding * 2:.1f}s), "
            f"but source is only {total_duration:.1f}s."
        )

    # Pick a random start position
    max_start = total_duration - clip_duration
    start_time = random.uniform(0, max_start)

    # Stream-copy: no re-encoding — the final composite handles the single encode.
    # -ss before -i = fast input seeking (snaps to previous keyframe).
    # -c:v copy = copy bitstream directly, near-instant.
    cmd = [
        "ffmpeg",
        "-ss", f"{start_time:.3f}",
        "-t", f"{clip_duration:.3f}",
        "-i", source_path,
        "-c:v", "copy",
        "-an",  # No audio from parkour
        "-avoid_negative_ts", "make_zero",
        "-y",
        output_path,
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"FFmpeg video cut failed: {result.stderr}")

    if not os.path.isfile(output_path):
        raise RuntimeError(f"Video clip was not created: {output_path}")

    return output_path


def cut_clip_for_audio(
    audio_duration: float,
    output_dir: str | None = None,
) -> str:
    """High-level: cut a random clip from the parkour video for the given audio duration.

    Args:
        audio_duration: Duration of the TTS audio in seconds.
        output_dir: Directory to save the clip.

    Returns:
        Path to the cut video clip.
    """
    config = get_config()
    video_cfg = config.get("video", {})

    source = video_cfg.get("parkour_source", "assets/minecraft_parkour.mp4")
    output_dir = output_dir or str(video_cfg.get("output_dir", "output"))
    os.makedirs(output_dir, exist_ok=True)

    output_path = os.path.join(output_dir, "clip.mp4")

    return cut_video_clip(
        source_path=source,
        output_path=output_path,
        target_duration=audio_duration,
        padding=0.5,
    )

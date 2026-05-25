"""Edge TTS wrapper — speech generation with word-level timestamps.

Primary: WordBoundary events from Edge TTS for accurate per-word timing.
Fallback: faster-whisper forced alignment on the generated audio.
Last resort: proportional character-count estimation within sentences.
"""

import asyncio
import json
import os
import re
import subprocess
from typing import List, Optional

import edge_tts

from app.config import get_config
from app.models import VoiceInfo


async def list_voices() -> List[VoiceInfo]:
    """List all available Edge TTS voices."""
    voices = await edge_tts.list_voices()
    result = []
    for v in voices:
        result.append(
            VoiceInfo(
                name=v["ShortName"],
                locale=v["Locale"],
                gender=v["Gender"],
                friendly_name=v.get("FriendlyName", v["ShortName"]),
            )
        )
    result.sort(key=lambda x: (x.locale, x.name))
    return result


def _split_sentence_into_word_timings(
    sentence_text: str,
    sentence_start_ms: float,
    sentence_duration_ms: float,
) -> list[dict]:
    """Split a sentence into words with estimated per-word timing (last resort).

    Timing is distributed proportionally by character count, which
    correlates reasonably with spoken duration.
    """
    raw_words = sentence_text.strip().split()
    if not raw_words:
        return []

    total_chars = sum(len(w) for w in raw_words)
    if total_chars == 0:
        return []

    words = []
    current_offset_ms = sentence_start_ms

    for w in raw_words:
        word_weight = len(w) / total_chars
        word_duration_ms = sentence_duration_ms * word_weight

        words.append(
            {
                "word": w,
                "start_ms": round(current_offset_ms, 2),
                "end_ms": round(current_offset_ms + word_duration_ms, 2),
            }
        )
        current_offset_ms += word_duration_ms

    return words


def _align_with_whisper(audio_path: str, text: str) -> Optional[list[dict]]:
    """Use faster-whisper to get accurate word-level timestamps from the TTS audio.

    Returns None if whisper is not available or fails.
    """
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return None

    try:
        # Use tiny model — TTS audio is clean, even tiny nails word boundaries
        model = WhisperModel("tiny", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(audio_path, word_timestamps=True)

        words = []
        for segment in segments:
            if segment.words:
                for w in segment.words:
                    # Clean the word: remove leading spaces (whisper pads with spaces)
                    word_text = w.word.strip()
                    if word_text:
                        words.append(
                            {
                                "word": word_text,
                                "start_ms": round(w.start * 1000, 2),
                                "end_ms": round(w.end * 1000, 2),
                            }
                        )

        if not words:
            return None

        # Merge whisper words to match the original text's word boundaries
        # (whisper sometimes splits or merges words differently)
        merged = _merge_whisper_words_to_text(words, text)
        return merged if merged else words

    except Exception:
        return None


def _merge_whisper_words_to_text(
    whisper_words: list[dict],
    original_text: str,
) -> Optional[list[dict]]:
    """Align whisper words to original text word boundaries.

    Whisper may split "don't" into ["don", "'t"] or merge "a lot" into ["alot"].
    We use a simple greedy alignment to match the original text's word count.
    """
    original_words = original_text.strip().split()
    if not whisper_words or not original_words:
        return None

    # If word counts match, use whisper timings directly with original text
    if len(whisper_words) == len(original_words):
        result = []
        for i, ow in enumerate(original_words):
            result.append(
                {
                    "word": ow,
                    "start_ms": whisper_words[i]["start_ms"],
                    "end_ms": whisper_words[i]["end_ms"],
                }
            )
        return result

    # If counts differ, try to align by distributing proportionally
    # This is a simple approach: use whisper segment timings distributed by char count
    return None  # Fall back to raw whisper words


async def generate_audio(
    text: str,
    voice: str,
    output_audio: str,
    pitch: str = "+0Hz",
    rate: str = "+0%",
) -> list[dict]:
    """Generate TTS audio and return word-level timestamps.

    Priority:
    1. WordBoundary events from Edge TTS (most accurate, free)
    2. faster-whisper forced alignment on generated audio (accurate, free)
    3. Proportional character-count estimation within sentences (fallback)

    Returns:
        List of dicts: [{"word": "...", "start_ms": float, "end_ms": float}, ...]
    """
    communicate = edge_tts.Communicate(
        text=text,
        voice=voice,
        pitch=pitch,
        rate=rate,
    )

    # Collect word and sentence boundaries
    word_boundaries: list[dict] = []
    sentences: list[dict] = []

    with open(output_audio, "wb") as f:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                offset_ticks = chunk.get("offset", 0)
                duration_ticks = chunk.get("duration", 0)
                start_ms = offset_ticks / 10000.0
                duration_ms = duration_ticks / 10000.0
                word_text = chunk.get("text", "").strip()
                if word_text:
                    word_boundaries.append(
                        {
                            "word": word_text,
                            "start_ms": round(start_ms, 2),
                            "end_ms": round(start_ms + duration_ms, 2),
                        }
                    )
            elif chunk["type"] == "SentenceBoundary":
                offset_ticks = chunk.get("offset", 0)
                duration_ticks = chunk.get("duration", 0)
                start_ms = offset_ticks / 10000.0
                duration_ms = duration_ticks / 10000.0
                sentences.append(
                    {
                        "text": chunk.get("text", ""),
                        "start_ms": start_ms,
                        "duration_ms": duration_ms,
                    }
                )

    # ── Priority 1: Native WordBoundary events ──
    if word_boundaries:
        return word_boundaries

    # ── Priority 2: faster-whisper alignment ──
    whisper_words = _align_with_whisper(output_audio, text)
    if whisper_words:
        return whisper_words

    # ── Priority 3: Proportional estimation from sentence boundaries ──
    all_words: list[dict] = []
    for sent in sentences:
        words = _split_sentence_into_word_timings(
            sentence_text=sent["text"],
            sentence_start_ms=sent["start_ms"],
            sentence_duration_ms=sent["duration_ms"],
        )
        all_words.extend(words)

    return all_words


async def generate_tts(
    text: str,
    voice: str | None = None,
    pitch: str | None = None,
    rate: str | None = None,
    output_dir: str | None = None,
) -> tuple[str, list[dict]]:
    """High-level TTS: generate audio + word timestamps.

    Returns:
        Tuple of (audio_path, word_timestamps_list).
    """
    config = get_config()
    tts_cfg = config.get("tts", {})

    resolved_voice: str = voice or tts_cfg.get("default_voice", "en-US-AriaNeural")
    resolved_pitch: str = pitch or tts_cfg.get("pitch", "+0Hz")
    resolved_rate: str = rate or tts_cfg.get("rate", "+0%")

    resolved_output_dir: str = output_dir or str(
        config.get("video", {}).get("output_dir", "output")
    )
    os.makedirs(resolved_output_dir, exist_ok=True)

    audio_path = os.path.join(resolved_output_dir, "tts_audio.mp3")

    words = await generate_audio(
        text=text,
        voice=resolved_voice,
        output_audio=audio_path,
        pitch=resolved_pitch,
        rate=resolved_rate,
    )

    # ── Trim silence for tighter pacing ──────────────────────
    silence_cfg = tts_cfg.get("trim_silence", {})
    if silence_cfg.get("enabled", True):
        try:
            # Save original path for duration comparison
            original_path = audio_path
            trimmed_path = audio_path.replace(".mp3", "_trimmed.mp3")
            _trim_silence(
                input_path=audio_path,
                output_path=trimmed_path,
                min_silence_ms=silence_cfg.get("min_silence_ms", 300),
                silence_threshold_db=silence_cfg.get("threshold_db", -35),
            )
            # Replace original with trimmed
            os.replace(trimmed_path, audio_path)

            # Re-align word timestamps for the trimmed audio
            # (silence removal shifts timing — captions will drift without this)
            import logging
            _log = logging.getLogger(__name__)
            _log.info("Re-aligning word timestamps after silence trimming...")
            realigned = _align_with_whisper(audio_path, text)
            if realigned:
                words = realigned
                _log.info(f"Re-aligned {len(words)} words to trimmed audio")
            else:
                # Fallback: scale timestamps proportionally
                original_dur = get_audio_duration(original_path)
                trimmed_dur = get_audio_duration(audio_path)
                if original_dur and original_dur > 0:
                    scale = trimmed_dur / original_dur
                    for w in words:
                        w["start_ms"] = round(w["start_ms"] * scale, 2)
                        w["end_ms"] = round(w["end_ms"] * scale, 2)
                    _log.info(f"Scaled {len(words)} word timestamps by {scale:.3f}")
        except Exception as e:
            # Silently continue — silence trimming is non-critical
            import logging
            logging.getLogger(__name__).warning(f"Silence trimming failed (non-critical): {e}")

    # Save word timestamps alongside audio
    words_path = os.path.join(resolved_output_dir, "tts_words.json")
    with open(words_path, "w", encoding="utf-8") as f:
        json.dump(words, f, indent=2)

    return audio_path, words


def _trim_silence(
    input_path: str,
    output_path: str,
    min_silence_ms: int = 300,
    silence_threshold_db: int = -35,
) -> None:
    """Remove excessive silence from TTS audio using FFmpeg silenceremove.

    Args:
        input_path: Path to the original audio file.
        output_path: Where to save the trimmed audio.
        min_silence_ms: Minimum silence duration to remove (milliseconds).
        silence_threshold_db: Silence detection threshold in dB.
    """
    # Convert ms to seconds for FFmpeg
    duration_sec = min_silence_ms / 1000.0

    cmd = [
        "ffmpeg",
        "-i", input_path,
        "-af",
        f"silenceremove=stop_periods=-1:stop_duration={duration_sec}:stop_threshold={silence_threshold_db}dB",
        "-c:a", "libmp3lame",
        "-q:a", "2",
        "-y",
        output_path,
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        raise RuntimeError(
            f"FFmpeg silence trimming failed (exit {result.returncode}):\n"
            f"{result.stderr[-300:]}"
        )

    if not os.path.isfile(output_path):
        raise RuntimeError("FFmpeg silence trimming: output file not created.")


def get_audio_duration(audio_path: str) -> float:
    """Get audio duration in seconds using FFprobe."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        audio_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"FFprobe failed: {result.stderr}")
    return float(result.stdout.strip())

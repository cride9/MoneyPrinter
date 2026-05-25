"""ASS subtitle generator with brainrot and karaoke caption styles.

Brainrot mode (TikTok/Shorts ADHD style):
  - Instant pop — no fade-in, words appear exactly on time
  - Scale bounce animation (110% → 100% in ~60ms)
  - Strict 1–2 words per burst, non-overlapping
  - Big bold text with heavy outline, stable Y position

Karaoke mode (classic):
  - Fade-in per phrase, \\kf word-by-word highlighting
  - Past words dim, current word bright
"""

import math
import os
from typing import List

from app.config import get_config

# ASS color format is &HAABBGGRR (alpha, blue, green, red) — yes, reversed.
# &H00FFFFFF = opaque white, &H00000000 = opaque black


def _ms_to_ass_time(ms: float) -> str:
    """Convert milliseconds to ASS time format (H:MM:SS.cc)."""
    total_seconds = ms / 1000.0
    hours = int(total_seconds // 3600)
    minutes = int((total_seconds % 3600) // 60)
    seconds = int(total_seconds % 60)
    centiseconds = int(round((total_seconds - int(total_seconds)) * 100))
    # Clamp centiseconds to 0–99 to avoid ASS parse errors
    if centiseconds >= 100:
        seconds += 1
        centiseconds -= 100
    return f"{hours}:{minutes:02d}:{seconds:02d}.{centiseconds:02d}"


def _ms_to_cs(ms: float) -> int:
    r"""Convert milliseconds to centiseconds (for karaoke \kf tags)."""
    return max(1, int(round(ms / 10.0)))


def _build_ass_header(
    width: int,
    height: int,
    font_name: str,
    font_size: int,
    active_color: str,
    past_color: str,
    outline_color: str,
    outline_width: float,
    shadow_depth: int,
    margin_bottom: int,
) -> str:
    """Build the ASS file header with styles."""
    return f"""[Script Info]
Title: MoneyPrinter Subtitles
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: None

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Active,{font_name},{font_size},{active_color},{past_color},{outline_color},&H00000000,1,0,0,0,100,100,0,0,1,{outline_width:.1f},{shadow_depth},2,20,20,{margin_bottom},1
Style: Past,{font_name},{font_size},{past_color},{past_color},{outline_color},&H00000000,1,0,0,0,100,100,0,0,1,{outline_width:.1f},{shadow_depth},2,20,20,{margin_bottom},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _group_words_brainrot(
    words: list[dict],
    max_words: int = 2,
    min_gap_ms: float = 50.0,
) -> list[list[dict]]:
    """Group words into tight non-overlapping bursts for brainrot style.

    Each burst is exactly 1–2 words. Words with very small gaps between them
    (fast speech) are kept together; natural pauses split groups.

    No phrase overlap — each burst has a clean, isolated time window.
    """
    if not words:
        return []

    bursts: list[list[dict]] = []
    current: list[dict] = []

    for i, w in enumerate(words):
        current.append(w)

        is_last = i == len(words) - 1
        reached_max = len(current) >= max_words

        if is_last:
            bursts.append(list(current))
            current = []
        elif reached_max:
            bursts.append(list(current))
            current = []
        else:
            # Check gap to next word — if there's a noticeable pause, split
            next_gap = words[i + 1]["start_ms"] - w["end_ms"]
            if next_gap > 200:  # 200ms pause = split
                bursts.append(list(current))
                current = []

    if current:
        bursts.append(current)

    return bursts


def _group_words_karaoke(
    words: list[dict],
    max_words_per_line: int = 3,
    max_gap_ms: float = 400.0,
) -> list[list[dict]]:
    """Group word timestamps into display phrases (karaoke style).

    Splits on natural pauses (gaps > max_gap_ms) and max line length.
    """
    if not words:
        return []

    phrases: list[list[dict]] = []
    current_phrase: list[dict] = []

    for i, w in enumerate(words):
        current_phrase.append(w)

        is_last = i == len(words) - 1
        too_many_words = len(current_phrase) >= max_words_per_line

        next_gap = 0.0
        if not is_last:
            next_gap = words[i + 1]["start_ms"] - w["end_ms"]

        is_pause = next_gap > max_gap_ms

        if too_many_words or is_pause or is_last:
            phrases.append(current_phrase)
            current_phrase = []

    if current_phrase:
        phrases.append(current_phrase)

    return phrases


def _build_brainrot_line(phrase: list[dict], pop_duration_ms: int) -> str:
    """Build an ASS dialogue line for brainrot style.

    Features:
    - Instant pop with scale bounce animation
    - Word-by-word \\kf karaoke highlighting (white → yellow)
      using Active style: SecondaryColour=White, PrimaryColour=Yellow
    """
    pop_cs = max(1, pop_duration_ms // 10) if pop_duration_ms > 0 else 0

    parts: list[str] = []

    # Pop animation header
    if pop_cs > 0:
        parts.append(
            f"{{\\t(0,{pop_cs},\\fscx112\\fscy112)}}"
            f"{{\\t({pop_cs},{pop_cs * 2},\\fscx100\\fscy100)}}"
        )

    # Word-by-word karaoke: each word fills from white to yellow over its duration
    for w in phrase:
        word_dur_ms = w["end_ms"] - w["start_ms"]
        word_dur_cs = max(1, int(round(word_dur_ms / 10.0)))
        parts.append(f"{{\\kf{word_dur_cs}}}{w['word']}")

    return " ".join(parts)


def _build_karaoke_line(phrase: list[dict], fade_in_ms: int) -> str:
    """Build an ASS dialogue line for karaoke style.

    {\\fad(fade,0)} for entry animation, then \\kf tags for word-by-word fill.
    """
    line_parts = [f"{{\\fad({fade_in_ms},0)}}"]
    for w in phrase:
        word_dur_cs = _ms_to_cs(w["end_ms"] - w["start_ms"])
        line_parts.append(f"{{\\kf{word_dur_cs}}}{w['word']}")

    return " ".join(line_parts)


def generate_ass_subtitles(
    words: list[dict],
    output_path: str,
    fade_in_ms: int = 150,
) -> str:
    """Generate an ASS subtitle file.

    Supports two styles via config (subtitles.style):
      - "brainrot": Instant pop, scale bounce, strict 1–2 words, no overlap.
      - "karaoke":  Classic fade-in with \\kf word-by-word highlighting.

    Args:
        words: List of {"word": str, "start_ms": float, "end_ms": float}.
        output_path: Where to save the .ass file.
        fade_in_ms: Fade-in duration (only used in karaoke mode).

    Returns:
        Path to the generated .ass file.
    """
    config = get_config()
    sub_cfg = config.get("subtitles", {})
    video_cfg = config.get("video", {})

    style = sub_cfg.get("style", "brainrot")
    width = video_cfg.get("resolution_width", 1080)
    height = video_cfg.get("resolution_height", 1920)
    font_name = sub_cfg.get("font_name", "Arial Black")
    font_size = sub_cfg.get("font_size", 100)
    active_color = sub_cfg.get("active_color", "&H00FFFFFF")
    past_color = sub_cfg.get("past_color", "&H00AAAAAA")
    outline_color = sub_cfg.get("outline_color", "&H00000000")
    outline_width = sub_cfg.get("outline_width", 5.5)
    shadow_depth = sub_cfg.get("shadow_depth", 2)
    max_words_per_line = sub_cfg.get("max_words_per_line", 2)
    position_bottom_pct = sub_cfg.get("position_bottom_pct", 25)
    pop_duration_ms = sub_cfg.get("pop_duration_ms", 60)

    # Calculate bottom margin from percentage (stable Y position)
    margin_bottom = int(height * position_bottom_pct / 100)

    if not words:
        raise ValueError("No word timestamps provided — cannot generate subtitles.")

    # Build ASS header
    ass = _build_ass_header(
        width=width,
        height=height,
        font_name=font_name,
        font_size=font_size,
        active_color=active_color,
        past_color=past_color,
        outline_color=outline_color,
        outline_width=outline_width,
        shadow_depth=shadow_depth,
        margin_bottom=margin_bottom,
    )

    if style == "brainrot":
        # ── Brainrot mode: instant pop, 1–2 words, no overlap ──
        bursts = _group_words_brainrot(words, max_words=max_words_per_line)

        for burst in bursts:
            burst_start_ms = burst[0]["start_ms"]
            burst_end_ms = burst[-1]["end_ms"]

            # No pre-render — word appears exactly when spoken
            start_ass = _ms_to_ass_time(burst_start_ms)
            end_ass = _ms_to_ass_time(burst_end_ms)

            line_text = _build_brainrot_line(burst, pop_duration_ms)

            ass += (
                f"Dialogue: 0,{start_ass},{end_ass},"
                f"Active,,20,20,{margin_bottom},,{line_text}\n"
            )
    else:
        # ── Karaoke mode: fade-in with word highlighting ──
        phrases = _group_words_karaoke(words, max_words_per_line=max_words_per_line)

        for phrase in phrases:
            phrase_start_ms = phrase[0]["start_ms"]
            phrase_end_ms = phrase[-1]["end_ms"]

            # Phrase appears slightly before first word (fade-in head start)
            display_start_ms = max(0, phrase_start_ms - fade_in_ms)

            line_text = _build_karaoke_line(phrase, fade_in_ms)

            start_ass = _ms_to_ass_time(display_start_ms)
            end_ass = _ms_to_ass_time(phrase_end_ms)

            ass += (
                f"Dialogue: 0,{start_ass},{end_ass},"
                f"Active,,20,20,{margin_bottom},,{line_text}\n"
            )

    os.makedirs(os.path.dirname(output_path) if os.path.dirname(output_path) else ".", exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(ass)

    return output_path

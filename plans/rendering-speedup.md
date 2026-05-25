# Rendering Pipeline Speedup Plan

## Goal
Reduce the "time before rendering starts" by optimizing the three highest-impact bottlenecks in the sequential pipeline.

---

## Optimization 1: Stream-Copy Video Cut

**File:** [`app/modules/video.py`](app/modules/video.py)
**Lines:** `34–117` (`cut_video_clip`)

### Current Behavior
`cut_video_clip()` re-encodes the parkour source video using `libx264 -preset ultrafast` (or `h264_nvenc -preset p1`). This clip is then **re-encoded again** in the final FFmpeg composite step — double encoding waste.

### Proposed Change
Replace re-encoding with `-c:v copy` (stream copy). FFmpeg simply copies the bitstream — near-instant, no quality loss.

```python
# BEFORE (lines 80-108)
if encoder == "h264_nvenc":
    encoder_args = ["-c:v", "h264_nvenc", "-preset", "p1", ...]
else:
    encoder_args = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "22"]

cmd = [
    "ffmpeg",
    "-ss", f"{start_time:.3f}",
    "-t", f"{clip_duration:.3f}",
    "-i", source_path,
    *encoder_args,
    "-an",
    "-y",
    output_path,
]

# AFTER
cmd = [
    "ffmpeg",
    "-ss", f"{start_time:.3f}",
    "-t", f"{clip_duration:.3f}",
    "-i", source_path,
    "-c:v", "copy",
    "-an",
    "-avoid_negative_ts", "make_zero",
    "-y",
    output_path,
]
```

### Trade-off
- `-c:v copy` cuts at keyframes, not frame-precise. The start time snaps to the nearest keyframe before the target. Since the background is continuous parkour gameplay, being off by a GOP (~2-10s) is invisible — especially with 0.5s padding already in place.
- The final composite step remains the **single** encoding pass, so quality is unchanged.

### Expected Gain
Cut step goes from **2–10s → <0.5s** (disk I/O only).

### Additional cleanup
- The `encoder` config lookup in `cut_video_clip()` (lines 76-96) can be removed entirely since stream copy needs no encoder args.
- `padding` parameter becomes less critical; could be reduced or removed since we're not doing frame-precise cuts.

---

## Optimization 2: Parallelize Video Cut + Subtitle Generation

**File:** [`app/modules/renderer.py`](app/modules/renderer.py)
**Lines:** `73–105` (`render_video`) and `218–250` (`render_from_reddit`)

### Current Behavior
Steps 2 (video cut) and 3 (subtitles) run sequentially after TTS completes. They are independent — both only consume TTS output, not each other's results.

### Proposed Change
Run both concurrently using `asyncio.gather()` with `asyncio.to_thread()` since both functions are synchronous (blocking subprocess/file I/O).

```python
# ── render_video() lines 73-105 ──
# BEFORE
clip_path = cut_clip_for_audio(audio_duration=audio_duration, output_dir=output_dir)
subs_path = os.path.join(output_dir, "subs.ass")
generate_ass_subtitles(words=words, output_path=subs_path)

# AFTER
subs_path = os.path.join(output_dir, "subs.ass")

clip_path, _ = await asyncio.gather(
    asyncio.to_thread(cut_clip_for_audio, audio_duration, output_dir),
    asyncio.to_thread(generate_ass_subtitles, words, subs_path),
)
```

Same pattern applied in `render_from_reddit()` (lines 218-250).

### Expected Gain
Total wall-clock for Steps 2+3 goes from **sum(video_cut, subtitles) → max(video_cut, subtitles)**. With stream-copy making the cut near-instant, this primarily saves the subtitle generation time (which is already <1s). But combined with Optimization 1, both steps become near-instant and run concurrently.

---

## Optimization 3: In-Memory Config Cache

**File:** [`app/config.py`](app/config.py)
**Lines:** `1–33`

### Current Behavior
`get_config()` calls `load_config()` on every invocation, which reads + parses `config.yaml` from disk. This function is called ~10-15 times per render (once per module: tts, video, subtitles, renderer, rewrite, text_normalizer, etc.).

### Proposed Change
Add module-level cache with a short TTL (5 seconds). `save_config()` updates the cache immediately. Manual config edits are picked up after TTL expiry.

```python
import time

_config_cache: Dict[str, Any] | None = None
_config_cache_time: float = 0.0
_CONFIG_CACHE_TTL: float = 5.0  # seconds


def get_config() -> Dict[str, Any]:
    """Get current config (cached in memory for 5s)."""
    global _config_cache, _config_cache_time
    now = time.time()
    if _config_cache is not None and (now - _config_cache_time) < _CONFIG_CACHE_TTL:
        return _config_cache
    _config_cache = load_config()
    _config_cache_time = now
    return _config_cache


def save_config(config: Dict[str, Any], path: Path | None = None) -> None:
    """Save configuration to YAML file and update cache."""
    global _config_cache, _config_cache_time
    path = path or CONFIG_PATH
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(config, f, default_flow_style=False, allow_unicode=True)
    _config_cache = dict(config)
    _config_cache_time = time.time()


def invalidate_config_cache() -> None:
    """Force next get_config() to reload from disk."""
    global _config_cache, _config_cache_time
    _config_cache = None
    _config_cache_time = 0.0
```

### Expected Gain
Eliminates ~10-15 redundant YAML parse + disk reads per render. Each parse is ~1-5ms, so total savings is modest (~10-50ms) but reduces I/O pressure and makes the pipeline feel snappier, especially when modules call `get_config()` in tight loops.

---

## Files Changed Summary

| File | Change | Risk |
|------|--------|------|
| [`app/modules/video.py`](app/modules/video.py) | Replace re-encode with `-c:v copy` in `cut_video_clip()` | **Low** — fallback to re-encode if stream-copy fails |
| [`app/modules/renderer.py`](app/modules/renderer.py) | Add `asyncio.gather()` for Steps 2+3 in both `render_video()` and `render_from_reddit()` | **Low** — same functions, just concurrent |
| [`app/config.py`](app/config.py) | Add `_config_cache`, TTL, and `invalidate_config_cache()` | **Low** — cache is transparent, TTL ensures freshness |

---

## Expected Overall Speedup

| Pipeline Phase | Before | After |
|---------------|--------|-------|
| AI Rewrite | 5-30s | unchanged |
| TTS + Silence Trim | 5-20s | unchanged |
| Video Cut | 2-10s | **<0.5s** |
| Subtitles | <1s | <1s (parallel with cut) |
| FFmpeg Composite | 5-20s | unchanged (but only encode pass) |
| **Total (after TTS)** | **8-31s** | **~5-20s** |

The "time before rendering starts" (steps between clicking render and seeing progress) is dominated by the AI rewrite + TTS phases. The post-TTS pipeline is where the biggest proportional gains happen — roughly **30-50% reduction** in the video processing phase.

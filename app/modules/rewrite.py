"""AI rewrite engine — adapts Reddit posts for TTS-friendly narration.

Repurposes the existing OpenAI-compatible API client from story.py.
Takes a Reddit post (title + body) and rewrites it to:
  - Shorten unnecessary details
  - Improve pacing for spoken narration
  - Maximize retention with hooks
  - Increase emotional tension
  - Create curiosity gaps
  - Sound natural in TTS (avoid giant paragraphs, split into chunks)

Preserves: core story, emotional conflict, main payoff.
"""

import asyncio
import hashlib
from typing import Optional

from openai import AsyncOpenAI

from app.config import get_config


# Default rewrite prompt template
DEFAULT_REWRITE_PROMPT = """You are a viral content script writer for TikTok/YouTube Shorts.

Rewrite the following Reddit post into a narration script that will be read by a text-to-speech voice for a short-form video.

RULES:
- ALWAYS include the original title as the first line of your script — it's the hook
- Start with a strong hook that creates a curiosity gap (first 3 seconds are critical)
- Keep the core story, emotional conflict, and main payoff intact
- Shorten unnecessary details, side tangents, and repetitive parts
- Improve pacing for spoken narration — vary sentence length for rhythm
- Write as a continuous flowing monologue with MINIMAL paragraph breaks
- Use at most ONE blank line between sections — avoid large gaps
- Use natural spoken language — no Reddit-isms like "EDIT:", "TL;DR", "throwaway account"
- Increase emotional tension where possible without fabricating events
- End with the payoff/resolution clearly stated
- Target length: 150-300 words for ~60 second videos
- DO NOT add commentary, analysis, or "what do you think" questions
- Just write the story as it should be narrated in one tight, fast-paced block

REDDIT POST:
Title: {title}
Body:
{body}

REWRITTEN SCRIPT:"""


async def rewrite_post(
    title: str,
    body: str,
    custom_prompt: Optional[str] = None,
) -> str:
    """Rewrite a Reddit post for TTS narration.

    Args:
        title: Post title.
        body: Post body/selftext.
        custom_prompt: Override the rewrite prompt template.

    Returns:
        Rewritten script text optimized for TTS narration.

    Raises:
        RuntimeError: If AI API call fails.
    """
    config = get_config()
    ai_cfg = config.get("ai", {})
    rewrite_cfg = config.get("rewrite", {})

    client = AsyncOpenAI(
        base_url=ai_cfg.get("base_url", "https://api.deepseek.com/v1"),
        api_key=ai_cfg.get("api_key", ""),
    )

    if custom_prompt:
        prompt = custom_prompt
    else:
        template = rewrite_cfg.get("prompt_template", DEFAULT_REWRITE_PROMPT)
        prompt = template.format(title=title, body=body)

    max_tokens = rewrite_cfg.get("max_tokens", ai_cfg.get("max_tokens", 10000))
    temperature = rewrite_cfg.get("temperature", ai_cfg.get("temperature", 1.0))

    try:
        response = await asyncio.wait_for(
            client.chat.completions.create(
                model=ai_cfg.get("model", "deepseek-chat"),
                messages=[{"role": "user", "content": prompt}],
                max_tokens=max_tokens,
                temperature=temperature,
            ),
            timeout=120.0,
        )

        choice = response.choices[0]
        msg = choice.message
        text = msg.content

        if not text:
            finish_reason = getattr(choice, "finish_reason", "unknown")
            raise ValueError(
                f"AI rewrite returned empty response (finish_reason={finish_reason})."
            )

        return text.strip()

    except asyncio.TimeoutError:
        raise RuntimeError("AI rewrite timed out after 120 seconds.")
    except ValueError:
        raise
    except Exception as e:
        raise RuntimeError(f"AI rewrite failed: {str(e)}")


def hash_rewrite(text: str) -> str:
    """Create a hash of rewritten text for duplicate detection.

    Args:
        text: The rewritten script text.

    Returns:
        16-character hex hash.
    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

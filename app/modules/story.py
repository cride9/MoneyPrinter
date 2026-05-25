"""AI story generation via OpenAI-compatible API."""

import asyncio
import json
from typing import Optional

from openai import AsyncOpenAI

from app.config import get_config


async def generate_story(
    genre: str = "scary",
    word_count: int = 60,
    custom_prompt: Optional[str] = None,
) -> str:
    """Generate a short viral-worthy story using an OpenAI-compatible API.

    Args:
        genre: Story genre (scary, motivational, funny, etc.).
        word_count: Target word count.
        custom_prompt: Override the prompt template entirely.

    Returns:
        Generated story text.
    """
    config = get_config()
    ai_cfg = config.get("ai", {})
    story_cfg = config.get("story", {})

    client = AsyncOpenAI(
        base_url=ai_cfg.get("base_url", "http://localhost:11434/v1"),
        api_key=ai_cfg.get("api_key", "not-needed"),
    )

    if custom_prompt:
        prompt = custom_prompt
    else:
        template = story_cfg.get(
            "prompt_template",
            "Write a short, viral-worthy story in exactly {word_count} words. Genre: {genre}.",
        )
        prompt = template.format(genre=genre, word_count=word_count)

    # Scale max_tokens to target word count (~1.5 tokens per English word + buffer)
    scaled_max_tokens = max(ai_cfg.get("max_tokens", 250), int(word_count * 2.5))

    try:
        response = await asyncio.wait_for(
            client.chat.completions.create(
                model=ai_cfg.get("model", "deepseek-chat"),
                messages=[{"role": "user", "content": prompt}],
                max_tokens=scaled_max_tokens,
                temperature=ai_cfg.get("temperature", 1.0),
            ),
            timeout=90.0,
        )

        # Extract content — handle None/empty
        choice = response.choices[0]
        msg = choice.message
        text = msg.content

        # Some APIs return content as None when the model refuses or finishes
        if not text:
            # Try to get more info about why it was empty
            finish_reason = getattr(choice, "finish_reason", "unknown")
            refusal = getattr(msg, "refusal", None)

            detail = f"finish_reason={finish_reason}"
            if refusal:
                detail += f", refusal={refusal}"

            # Dump the full response structure for debugging (sanitized)
            try:
                raw = response.model_dump() if hasattr(response, "model_dump") else str(response)
                # Truncate to avoid massive logs
                detail += f"\nRaw response (truncated): {str(raw)[:500]}"
            except Exception:
                pass

            raise ValueError(
                f"AI returned empty response ({detail}).\n"
                f"Try a shorter word count or check your API endpoint."
            )

        return text.strip()

    except asyncio.TimeoutError:
        raise RuntimeError(
            "AI story generation timed out after 90 seconds. "
            "Check your API endpoint and network connection."
        )
    except ValueError:
        raise  # Re-raise our own ValueError with details
    except Exception as e:
        raise RuntimeError(f"AI story generation failed: {str(e)}")

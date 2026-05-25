"""Local AI integration — Ollama wrapper for free-tier users.

Uses Ollama's OpenAI-compatible endpoint so we can share the same openai SDK.
Free users get Llama/Mistral running locally at $0 cost.
"""

import os
from openai import AsyncOpenAI

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2")

# Singleton client (lazy init)
_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(
            base_url=OLLAMA_BASE_URL,
            api_key="ollama",  # Ollama doesn't require a real key
        )
    return _client


async def generate_story_local(genre: str, word_count: int) -> str:
    """Generate a story using local Ollama model.

    Args:
        genre: Story genre (scary, motivational, etc.)
        word_count: Target word count.

    Returns:
        Generated story text.
    """
    client = _get_client()
    prompt = (
        f"Write a short, viral-worthy {genre} story in about {word_count} words. "
        f"Start with a strong hook. Make it engaging and emotional. "
        f"Just write the story, no introductions or commentary."
    )

    response = await client.chat.completions.create(
        model=OLLAMA_MODEL,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=min(word_count * 3, 2000),
        temperature=0.9,
    )

    return response.choices[0].message.content or ""


async def rewrite_post_local(title: str, body: str) -> str:
    """Rewrite a Reddit post for TTS narration using local Ollama.

    Uses a simplified prompt suitable for smaller local models.

    Args:
        title: Original Reddit post title.
        body: Original Reddit post body.

    Returns:
        Rewritten narration script.
    """
    client = _get_client()
    prompt = (
        "Rewrite this Reddit post into a short narration script for a text-to-speech video. "
        "Rules:\n"
        "- Start with a strong hook\n"
        "- Keep the core story and emotional conflict\n"
        "- Shorten unnecessary details\n"
        "- Use natural spoken language\n"
        "- Target 150-300 words\n"
        "- Just write the story, no commentary\n\n"
        f"Title: {title}\n\nBody:\n{body}\n\nRewritten script:"
    )

    response = await client.chat.completions.create(
        model=OLLAMA_MODEL,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=2000,
        temperature=0.9,
    )

    return response.choices[0].message.content or ""

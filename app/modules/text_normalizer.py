"""Text normalizer — expands abbreviations for proper TTS pronunciation.

Handles common Reddit/internet abbreviations like WTF → "What the Fuck",
BTW → "by the way", etc. Configurable via config.yaml text_normalizer section.
"""

import re
from typing import Dict

from app.config import get_config


def _load_replacements() -> Dict[str, str]:
    """Load abbreviation → expansion mappings from config."""
    config = get_config()
    tn_cfg = config.get("text_normalizer", {})
    replacements = tn_cfg.get("replacements", {})
    # Ensure all keys are uppercase for case-insensitive matching
    return {k.upper(): v for k, v in replacements.items()}


def normalize_text(text: str) -> str:
    """Expand known abbreviations in text for proper TTS pronunciation.

    Uses word-boundary-aware replacement so "WTF" in "WTF??" works
    but "butwtf" (part of a word) doesn't get replaced.

    Args:
        text: Raw text potentially containing abbreviations.

    Returns:
        Text with all configured abbreviations expanded.
    """
    replacements = _load_replacements()
    if not replacements:
        return text

    # Build a regex that matches any abbreviation as a whole word
    # Sort by length descending so longer matches take priority (IMHO before IMO)
    pattern_parts = sorted(replacements.keys(), key=len, reverse=True)
    escaped = [re.escape(abbr) for abbr in pattern_parts]
    pattern = r'\b(' + '|'.join(escaped) + r')\b'

    def _replace(match: re.Match) -> str:
        word = match.group(0)
        # Try case-insensitive lookup
        upper = word.upper()
        if upper in replacements:
            replacement = replacements[upper]
            # Preserve capitalization style
            if word.isupper():
                return replacement.upper()
            elif word[0].isupper() and len(word) > 1 and word[1:].islower():
                # Title case: first letter capital
                return replacement[0].upper() + replacement[1:]
            return replacement
        return word

    return re.sub(pattern, _replace, text, flags=re.IGNORECASE)


# ── Quick test ──────────────────────────────────────────────────
if __name__ == "__main__":
    test = "WTF did you do? BTW IMO that's crazy. OP is the AH here TBH."
    print(f"Before: {test}")
    print(f"After:  {normalize_text(test)}")

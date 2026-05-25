"""Virality scoring — heuristic 1–100 score based on emotional engagement signals.

Scans title + body for keyword patterns indicating high-retention content.
Configurable keyword categories and weights in config.yaml.
"""

import re
import math
from typing import Dict, List, Tuple

from app.config import get_config

# ── Default keyword patterns per category ────────────────────────
DEFAULT_PATTERNS: Dict[str, List[str]] = {
    "betrayal": [
        r"\bcheated\b", r"\bbetrayed\b", r"\bbackstabbed\b",
        r"\blied to\b", r"\bunfaithful\b", r"\baffair\b",
        r"\bcheating\b", r"\btwo-faced\b", r"\bdouble life\b",
        r"\bsecret family\b", r"\bother woman\b", r"\bother man\b",
    ],
    "cheating": [
        r"\bcheat(?:ed|ing|s)?\b", r"\binfidelity\b", r"\bunfaithful\b",
        r"\bcaught (?:him|her|them)\b", r"\bfound out\b",
        r"\bsnoop(?:ed|ing)?\b.*\bphone\b", r"\btexts?\b.*\bdiscovered\b",
        r"\bdating app\b", r"\btinder\b", r"\bhinge\b", r"\bbumble\b",
    ],
    "revenge": [
        r"\brevenge\b", r"\bgot back at\b", r"\bkarma\b",
        r"\bpayback\b", r"\bpetty\b", r"\bgot even\b",
        r"\btaught (?:him|her|them) a lesson\b", r"\bdeserved it\b",
        r"\bjustice\b", r"\bcomeuppance\b",
    ],
    "money_conflict": [
        r"\bmoney\b", r"\binheritance\b", r"\bdebt\b",
        r"\bthousands?\b", r"\bstole\b", r"\bstolen\b",
        r"\bwage\b", r"\bsalary\b", r"\bexpensive\b",
        r"\bfinancial\b", r"\bbank account\b", r"\bsavings\b",
        r"\bwill\b.*\bmoney\b", r"\bcrypto\b", r"\blottery\b",
    ],
    "family_drama": [
        r"\bmom\b", r"\bdad\b", r"\bsister\b", r"\bbrother\b",
        r"\bin-law\b", r"\bparents?\b", r"\bkicked out\b",
        r"\bdisowned\b", r"\bfamily\b", r"\brelatives?\b",
        r"\bcousin\b", r"\baunt\b", r"\buncle\b",
        r"\bstep[- ]?(?:mom|dad|mother|father|sister|brother)\b",
        r"\bMIL\b", r"\bFIL\b", r"\bSIL\b", r"\bBIL\b",
    ],
    "emotional_intensity": [
        r"\bscream(?:ing|ed)?\b", r"\bcry(?:ing|ied)?\b",
        r"\bfurious\b", r"\bdevastated\b", r"\bshaking\b",
        r"\bheartbroken\b", r"\bhysterical\b", r"\bsobbing\b",
        r"\benraged?\b", r"\blivid\b", r"\bpanic\b",
        r"\banxiety\b", r"\bdepressed\b", r"\btherapy\b",
    ],
    "shocking_reveal": [
        r"\bturns? out\b", r"\bfound out\b", r"\bdiscovered\b",
        r"\bsecret\b", r"\bconfessed\b", r"\badmitted\b",
        r"\bhidden\b", r"\bnever knew\b", r"\bplot twist\b",
        r"\bupdate\b.*\bcrazy\b", r"\byou won.?t believe\b",
        r"\bcalled me\b", r"\btold me\b", r"\brevealed\b",
    ],
    "moral_dilemma": [
        r"\bwrong\b", r"\bright thing\b", r"\bguilty\b",
        r"\bshould I\b", r"\bWIBTA\b", r"\bAITA\b",
        r"\bam I (?:the|an)\b", r"\bam I wrong\b",
        r"\bdo I\b.*\bright\b", r"\bwhat should I\b",
        r"\bnot sure if\b", r"\bconflicted\b", r"\btorn\b",
        r"\boverreact(?:ing|ed)?\b", r"\bexaggerating\b",
    ],
}

DEFAULT_WEIGHTS: Dict[str, int] = {
    "betrayal": 15,
    "cheating": 15,
    "revenge": 12,
    "money_conflict": 10,
    "family_drama": 12,
    "emotional_intensity": 10,
    "shocking_reveal": 13,
    "moral_dilemma": 13,
}


def _compile_patterns(category: str, patterns: List[str]) -> List[re.Pattern]:
    """Compile regex patterns for a category, case-insensitive."""
    compiled = []
    for pat in patterns:
        try:
            compiled.append(re.compile(pat, re.IGNORECASE))
        except re.error:
            pass
    return compiled


def score_post(title: str, body: str, upvotes: int = 0,
               comment_count: int = 0) -> Tuple[int, Dict[str, int]]:
    """Calculate virality score for a Reddit post.

    Args:
        title: Post title.
        body: Post body/selftext.
        upvotes: Number of upvotes (for engagement bonus).
        comment_count: Number of comments (for engagement bonus).

    Returns:
        Tuple of (score 1–100, category_breakdown dict).
    """
    config = get_config()
    virality_cfg = config.get("virality", {})

    weights = virality_cfg.get("keyword_weights", DEFAULT_WEIGHTS)
    patterns_cfg = virality_cfg.get("keyword_patterns", DEFAULT_PATTERNS)

    # Combine title + body for scanning (title matches are worth more)
    full_text = f"{title} {title} {body}"  # Title counted 3x (it's the hook)

    category_scores: Dict[str, int] = {}

    for category, weight in weights.items():
        patterns = patterns_cfg.get(category, DEFAULT_PATTERNS.get(category, []))
        compiled = _compile_patterns(category, patterns)

        matches = 0
        matched_keywords = set()
        for pattern in compiled:
            found = pattern.findall(full_text)
            for match in found:
                match_lower = match.lower() if isinstance(match, str) else str(match).lower()
                if match_lower not in matched_keywords:
                    matched_keywords.add(match_lower)
                    matches += 1

        # Score: weight × log(matches + 1) to avoid linear scaling
        if matches > 0:
            category_scores[category] = int(weight * math.log2(matches + 1))
        else:
            category_scores[category] = 0

    raw_score = sum(category_scores.values())

    # ── Engagement bonus ─────────────────────────────────────────
    # Upvotes and comments indicate proven engagement
    upvote_bonus = min(10, int(math.log2(max(1, upvotes)) * 1.5))
    comment_bonus = min(8, int(math.log2(max(1, comment_count)) * 1.2))

    raw_score += upvote_bonus + comment_bonus

    # ── Length penalty/bonus ─────────────────────────────────────
    # Too short = low info, too long = rambling
    body_len = len(body)
    if body_len < 300:
        length_mod = -5
    elif body_len < 600:
        length_mod = 0
    elif body_len < 2000:
        length_mod = 3  # Sweet spot: enough detail
    elif body_len < 5000:
        length_mod = 0
    else:
        length_mod = -3

    raw_score += length_mod

    # ── Normalize to 1–100 ───────────────────────────────────────
    final_score = max(1, min(100, raw_score))

    return final_score, category_scores


def batch_score(posts: list) -> list:
    """Score a list of RedditPost objects and sort by score descending.

    Each post gets a 'virality_score' and 'virality_breakdown' attribute
    added to its dict representation.

    Args:
        posts: List of RedditPost objects (must have to_dict() method).

    Returns:
        List of dicts with virality_score and virality_breakdown added,
        sorted by virality_score descending.
    """
    scored = []
    for post in posts:
        d = post.to_dict()
        score, breakdown = score_post(
            title=d["title"],
            body=d["body"],
            upvotes=d.get("upvotes", 0),
            comment_count=d.get("comment_count", 0),
        )
        d["virality_score"] = score
        d["virality_breakdown"] = breakdown
        scored.append(d)

    scored.sort(key=lambda x: x["virality_score"], reverse=True)
    return scored


# ── Quick test ──────────────────────────────────────────────────
if __name__ == "__main__":
    test_title = "AITA for exposing my wife's affair at our wedding anniversary?"
    test_body = """
    I (34M) found out my wife has been cheating on me with my best friend.
    I discovered the texts on her phone and I was absolutely devastated.
    At our anniversary party, I revealed everything in front of both families.
    My mom started crying, my dad was furious. Now everyone says I went too far
    and should have handled it privately. AITA?
    """
    score, breakdown = score_post(test_title, test_body, upvotes=3400, comment_count=890)
    print(f"Score: {score}/100")
    print(f"Breakdown: {breakdown}")

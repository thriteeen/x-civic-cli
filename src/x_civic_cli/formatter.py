"""X (Twitter) weighted character counting, validation, and thread splitting utilities."""

import re
import unicodedata
from typing import List

DEFAULT_MAX_WEIGHT = 280
URL_WEIGHT = 23

_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)


def _iter_graphemes(text: str) -> List[str]:
    """Split text into user-perceived grapheme clusters (handling ZWJ, variation selectors, combining marks)."""
    if not text:
        return []
    clusters: List[str] = []
    current = text[0]
    for ch in text[1:]:
        cat = unicodedata.category(ch)
        prev_last = current[-1]
        # Join combining marks, variation selectors (FE00-FE0F), ZWJ (200D), or anything after ZWJ
        if (
            cat in ("Mn", "Mc", "Me")
            or ch in ("\u200d", "\ufe0e", "\ufe0f")
            or prev_last == "\u200d"
            or (0x1F3FB <= ord(ch) <= 0x1F3FF)  # skin tone modifiers
        ):
            current += ch
        else:
            clusters.append(current)
            current = ch
    clusters.append(current)
    return clusters


def _is_cjk_or_wide(ch: str) -> bool:
    """Return True for CJK characters, fullwidth forms, and wide symbols."""
    code = ord(ch)
    return (
        0x1100 <= code <= 0x11FF
        or 0x2E80 <= code <= 0x9FFF
        or 0xAC00 <= code <= 0xD7AF
        or 0xF900 <= code <= 0xFAFF
        or 0xFE30 <= code <= 0xFE6F
        or 0xFF00 <= code <= 0xFF60
        or 0xFFE0 <= code <= 0xFFE6
        or 0x20000 <= code <= 0x2FA1F
    )


def _is_emoji_cluster(cluster: str) -> bool:
    """Return True if a grapheme cluster represents an emoji."""
    if "\u200d" in cluster or "\ufe0f" in cluster:
        return True
    for ch in cluster:
        code = ord(ch)
        if (
            0x1F300 <= code <= 0x1FAFF
            or 0x2600 <= code <= 0x27BF
            or 0x2300 <= code <= 0x23FF
        ):
            return True
    return False


def _cluster_weight(cluster: str) -> int:
    """Compute X weighted length for a single grapheme cluster."""
    if _is_emoji_cluster(cluster):
        return 2
    if len(cluster) == 1 and _is_cjk_or_wide(cluster):
        return 2
    if any(_is_cjk_or_wide(c) for c in cluster):
        return 2
    return 1


def weighted_length(text: str) -> int:
    """Calculate X (Twitter) weighted character length (URLs=23, CJK/Emoji=2, ASCII=1)."""
    if not text:
        return 0
    total = 0
    pos = 0
    for match in _URL_RE.finditer(text):
        start, end = match.span()
        if start > pos:
            for cluster in _iter_graphemes(text[pos:start]):
                total += _cluster_weight(cluster)
        total += URL_WEIGHT
        pos = end
    if pos < len(text):
        for cluster in _iter_graphemes(text[pos:]):
            total += _cluster_weight(cluster)
    return total


def validate_text(text: str, max_weight: int = DEFAULT_MAX_WEIGHT) -> str:
    """Strip text and validate against X weighted length; return stripped text or raise ValueError."""
    cleaned = text.strip()
    if not cleaned:
        raise ValueError("Tweet text cannot be empty.")
    weight = weighted_length(cleaned)
    if weight > max_weight:
        raise ValueError(
            f"Tweet weighted length exceeds {max_weight} ({weight})."
        )
    return cleaned


def _tokenize_preserving_urls_and_graphemes(text: str) -> List[str]:
    """Tokenize text into whitespace-separated tokens while keeping URLs and grapheme clusters intact."""
    tokens: List[str] = []
    for raw_part in text.split():
        tokens.append(raw_part)
    return tokens


def _split_oversized_token(token: str, limit: int) -> List[str]:
    """Split a non-URL oversized token along grapheme cluster boundaries."""
    if _URL_RE.fullmatch(token):
        raise ValueError(f"URL cannot fit within chunk limit ({limit}): {token}")
    clusters = _iter_graphemes(token)
    parts: List[str] = []
    buf = ""
    for cl in clusters:
        candidate = buf + cl
        if weighted_length(candidate) <= limit:
            buf = candidate
        else:
            if buf:
                parts.append(buf)
            if _cluster_weight(cl) > limit:
                raise ValueError("Chunk limit too small for a single character.")
            buf = cl
    if buf:
        parts.append(buf)
    return parts


def split_text_to_thread(text: str, max_chars: int = DEFAULT_MAX_WEIGHT) -> List[str]:
    """Split long text into dynamically numbered thread posts without breaking URLs or graphemes."""
    cleaned = " ".join(text.strip().split())
    if not cleaned:
        raise ValueError("Input text cannot be empty.")
    if weighted_length(cleaned) <= max_chars:
        return [cleaned]

    tokens = _tokenize_preserving_urls_and_graphemes(cleaned)

    # Iteratively converge on exact numbering suffix length " (i/N)"
    estimated_total = max(2, (weighted_length(cleaned) // max(1, max_chars - 8)) + 1)
    for _ in range(5):
        suffix_reserve = len(f" ({estimated_total}/{estimated_total})")
        chunk_limit = max_chars - suffix_reserve
        if chunk_limit <= 20:
            raise ValueError("max_chars is too small for thread numbering.")

        chunks: List[str] = []
        current: List[str] = []

        for token in tokens:
            token_weight = weighted_length(token)
            if token_weight > chunk_limit:
                if current:
                    chunks.append(" ".join(current))
                    current = []
                chunks.extend(_split_oversized_token(token, chunk_limit))
                continue

            candidate = " ".join(current + [token]) if current else token
            if weighted_length(candidate) <= chunk_limit:
                current.append(token)
            else:
                chunks.append(" ".join(current))
                current = [token]

        if current:
            chunks.append(" ".join(current))

        actual_total = len(chunks)
        if len(f" ({actual_total}/{actual_total})") <= suffix_reserve:
            return [f"{chunk} ({idx}/{actual_total})" for idx, chunk in enumerate(chunks, start=1)]
        estimated_total = actual_total

    total = len(chunks)
    return [f"{chunk} ({idx}/{total})" for idx, chunk in enumerate(chunks, start=1)]

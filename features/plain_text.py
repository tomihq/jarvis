"""Plain-text helpers for speech and stored titles.

LLMs often emit Markdown (``**bold**``, bullets, links). Piper reads those
markers literally ("asterisk asterisk …"), so strip decoration before TTS
and before persisting task / reminder text.
"""

from __future__ import annotations

import re
import unicodedata

# Emphasis wrappers: **bold**, *italic*, __bold__, _italic_
_EMPHASIS_RE = re.compile(
    r"(\*\*|__|\*|_)(.+?)\1",
    re.DOTALL,
)
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_FENCE_RE = re.compile(r"```[\s\S]*?```")
_HEADING_RE = re.compile(r"^#{1,6}\s+", re.MULTILINE)
_BULLET_RE = re.compile(r"^[ \t]*[-*+]\s+", re.MULTILINE)
# Leftover emphasis markers (unbalanced or nested leftovers)
_STRAY_EMPHASIS_RE = re.compile(r"\*\*|__|(?<!\w)\*+(?!\w)|(?<!\w)_+(?!\w)")
_WS_RE = re.compile(r"[ \t]{2,}")


def strip_markdown(text: str) -> str:
    """Remove common Markdown so the result is speakable / storeable plain text."""
    if not text:
        return ""

    out = str(text)
    out = _FENCE_RE.sub(" ", out)
    out = _INLINE_CODE_RE.sub(r"\1", out)
    out = _LINK_RE.sub(r"\1", out)
    # Unwrap emphasis repeatedly (nested **a *b* c**)
    for _ in range(4):
        prev = out
        out = _EMPHASIS_RE.sub(r"\2", out)
        if out == prev:
            break
    out = _HEADING_RE.sub("", out)
    out = _BULLET_RE.sub("", out)
    out = _STRAY_EMPHASIS_RE.sub("", out)
    out = _WS_RE.sub(" ", out)
    return out.strip()


def strip_symbols_for_speech(text: str) -> str:
    """Drop emoji / decorative symbols that Piper would mis-speak."""
    if not text:
        return ""
    cleaned: list[str] = []
    for char in text:
        category = unicodedata.category(char)
        if category in ("So", "Sk", "Cf"):
            continue
        cleaned.append(char)
    return "".join(cleaned).strip()


def plain_for_speech(text: str) -> str:
    """Full TTS sanitize: Markdown then decorative unicode."""
    return strip_symbols_for_speech(strip_markdown(text))


def plain_title(text: str) -> str:
    """Normalize a task / reminder title for storage (no Markdown)."""
    return strip_markdown(text).strip()

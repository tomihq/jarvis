"""Map delivered PCM frames back to the words that could have been heard."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AudioSpan:
    frame_start: int
    frame_end: int
    text: str


def audible_frame_count(
    delivered: int,
    *,
    latency_frames: int,
    safety_frames: int,
) -> int:
    """Frames that left the speaker, not merely the callback. Err short."""
    heard = delivered - max(0, latency_frames) - max(0, safety_frames)
    if heard < 0:
        return 0
    return heard


def _word_boundary(text: str, cut: int) -> str:
    if cut <= 0:
        return ""
    if cut >= len(text):
        return text
    prefix = text[:cut]
    if cut < len(text) and not text[cut].isspace() and prefix and not prefix[-1].isspace():
        space = prefix.rfind(" ")
        if space <= 0:
            return ""
        return prefix[:space].rstrip()
    return prefix.rstrip()


def spoken_text(spans: list[AudioSpan], audible_frames: int) -> str:
    """Complete chunks fully inside the audible window, plus a short partial.

    A cut before the first chunk is empty. A cut on a chunk boundary keeps
    that chunk and nothing after it.
    """
    if audible_frames <= 0 or not spans:
        return ""
    parts: list[str] = []
    for span in spans:
        if span.frame_end <= audible_frames:
            if span.text:
                parts.append(span.text)
            continue
        if span.frame_start >= audible_frames:
            break
        width = max(1, span.frame_end - span.frame_start)
        heard = audible_frames - span.frame_start
        ratio = heard / width
        cut = int(len(span.text) * ratio)
        partial = _word_boundary(span.text, cut)
        if partial:
            parts.append(partial)
        break
    return " ".join(part.strip() for part in parts if part.strip()).strip()

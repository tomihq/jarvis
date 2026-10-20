"""Fetch a single http(s) page and return a truncated readable excerpt."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

MAX_BYTES = 120_000
MAX_EXCERPT_CHARS = 8_000
TIMEOUT_SEC = 12.0
USER_AGENT = "jarvis-assistant/1.0 (+local research)"

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._chunks: list[str] = []
        self._skip_depth = 0
        self.title: str = ""
        self._in_title = False

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript", "svg"}:
            self._skip_depth += 1
            return
        if t == "title":
            self._in_title = True
        if t in {"p", "br", "div", "li", "tr", "h1", "h2", "h3", "h4"}:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript", "svg"} and self._skip_depth:
            self._skip_depth -= 1
            return
        if t == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        text = data.strip()
        if not text:
            return
        if self._in_title and not self.title:
            self.title = text
        self._chunks.append(text + " ")

    def text(self) -> str:
        raw = "".join(self._chunks)
        return _WS_RE.sub(" ", raw).strip()


def _strip_fallback(raw: str) -> str:
    no_tags = _TAG_RE.sub(" ", raw)
    return _WS_RE.sub(" ", html.unescape(no_tags)).strip()


def web_fetch(url: str) -> dict:
    """
    Fetch one web page and return a plain-text excerpt for grounding.

    Only http and https URLs. Large pages are truncated. Use after
    web_search when you need more than a snippet.

    Args:
        url: Absolute http(s) URL to fetch.
    """
    if not url or not str(url).strip():
        return {"ok": False, "error": "url is required"}

    target = str(url).strip()
    parsed = urlparse(target)
    if parsed.scheme not in {"http", "https"}:
        return {
            "ok": False,
            "error": "only http and https URLs are allowed",
            "url": target,
        }
    if not parsed.netloc:
        return {"ok": False, "error": "url must include a host", "url": target}

    request = Request(
        target,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.8",
        },
        method="GET",
    )

    try:
        with urlopen(request, timeout=TIMEOUT_SEC) as response:
            final_url = response.geturl() or target
            content_type = (response.headers.get("Content-Type") or "").lower()
            raw = response.read(MAX_BYTES + 1)
    except HTTPError as exc:
        return {
            "ok": False,
            "error": f"HTTP {exc.code}",
            "url": target,
        }
    except URLError as exc:
        return {
            "ok": False,
            "error": f"fetch failed: {exc.reason}",
            "url": target,
        }
    except TimeoutError:
        return {"ok": False, "error": "fetch timed out", "url": target}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "url": target}

    truncated = len(raw) > MAX_BYTES
    if truncated:
        raw = raw[:MAX_BYTES]

    try:
        decoded = raw.decode("utf-8", errors="replace")
    except Exception:
        decoded = raw.decode("latin-1", errors="replace")

    title = ""
    excerpt = ""
    if "html" in content_type or "<html" in decoded[:500].lower():
        parser = _TextExtractor()
        try:
            parser.feed(decoded)
            parser.close()
            title = parser.title.strip()
            excerpt = parser.text()
        except Exception:
            excerpt = _strip_fallback(decoded)
    else:
        excerpt = _WS_RE.sub(" ", decoded).strip()

    if not excerpt:
        excerpt = _strip_fallback(decoded)

    if len(excerpt) > MAX_EXCERPT_CHARS:
        excerpt = excerpt[:MAX_EXCERPT_CHARS].rstrip() + "…"
        truncated = True

    return {
        "ok": True,
        "url": final_url,
        "requested_url": target,
        "title": title,
        "text_excerpt": excerpt,
        "truncated": truncated,
        "citation_hint": (
            "Ground claims in this excerpt. In speech you may name the "
            "page title. Do not invent facts beyond the text."
        ),
    }

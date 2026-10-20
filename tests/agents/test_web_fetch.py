"""web_fetch host policy: scheme allowlist, truncate, readable excerpt."""

from __future__ import annotations

from tools import web_fetch as wf


class _FakeResponse:
    def __init__(self, body: bytes, *, url: str, content_type: str):
        self._body = body
        self._url = url
        self.headers = {"Content-Type": content_type}

    def geturl(self):
        return self._url

    def read(self, n: int = -1):
        if n < 0:
            return self._body
        return self._body[:n]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_web_fetch_rejects_non_http():
    out = wf.web_fetch("file:///etc/passwd")
    assert out["ok"] is False
    assert "http" in out["error"].lower()


def test_web_fetch_requires_url():
    out = wf.web_fetch("")
    assert out["ok"] is False


def test_web_fetch_html_excerpt(monkeypatch):
    html = (
        "<html><head><title>Example Page</title>"
        "<script>evil()</script></head>"
        "<body><p>Hello research world.</p></body></html>"
    ).encode("utf-8")

    def fake_urlopen(request, timeout=12.0):
        return _FakeResponse(
            html,
            url="https://example.com/page",
            content_type="text/html; charset=utf-8",
        )

    monkeypatch.setattr(wf, "urlopen", fake_urlopen)
    out = wf.web_fetch("https://example.com/page")
    assert out["ok"] is True
    assert out["title"] == "Example Page"
    assert "Hello research world" in out["text_excerpt"]
    assert "evil" not in out["text_excerpt"]
    assert "citation_hint" in out


def test_web_fetch_truncates(monkeypatch):
    big = ("x" * (wf.MAX_BYTES + 5000)).encode("utf-8")

    def fake_urlopen(request, timeout=12.0):
        return _FakeResponse(
            big,
            url="https://example.com/big",
            content_type="text/plain",
        )

    monkeypatch.setattr(wf, "urlopen", fake_urlopen)
    out = wf.web_fetch("https://example.com/big")
    assert out["ok"] is True
    assert out["truncated"] is True
    assert len(out["text_excerpt"]) <= wf.MAX_EXCERPT_CHARS + 1

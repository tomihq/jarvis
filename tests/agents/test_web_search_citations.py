"""web_search returns citable shape (mocked DDGS)."""

from tools import web_search as ws


def test_web_search_citations_shape(monkeypatch):
    monkeypatch.setattr(
        ws,
        "DDGS",
        lambda: type(
            "D",
            (),
            {
                "text": lambda self, q, max_results=5: [
                    {
                        "title": "Example",
                        "href": "https://example.com",
                        "body": "A snippet about Example.",
                    }
                ]
            },
        )(),
    )
    out = ws.web_search("Example")
    assert out["query"] == "Example"
    assert len(out["results"]) == 1
    assert out["citations"][0]["title"] == "Example"
    assert out["citations"][0]["url"] == "https://example.com"
    assert "citation_hint" in out

from ddgs import DDGS


MAX_RESULTS = 5


def web_search(query: str) -> dict:
    """
    Search the web for current or unknown information.

    Returns citable results. When answering from search, ground claims in
    these snippets (mention the source title in speech when useful).

    Args:
        query: The search query. It should be concise and specific.
    """

    if not query or not query.strip():
        raise ValueError("Search query cannot be empty.")

    query = query.strip()

    results = DDGS().text(
        query,
        max_results=MAX_RESULTS,
    )

    items = []
    citations = []

    for i, result in enumerate(results, start=1):
        title = result.get("title", "") or ""
        url = result.get("href", "") or ""
        snippet = result.get("body", "") or ""
        items.append({
            "title": title,
            "url": url,
            "snippet": snippet,
        })
        citations.append({
            "n": i,
            "title": title,
            "url": url,
            "snippet": snippet,
        })

    return {
        "query": query,
        "results": items,
        "citations": citations,
        "citation_hint": (
            "Answer only from these snippets. In speech, you may say "
            "the source title (e.g. according to <title>). Do not invent facts."
        ),
    }
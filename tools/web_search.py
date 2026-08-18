from ddgs import DDGS


MAX_RESULTS = 5


def web_search(query: str) -> dict:
    """
    Search the web for current or unknown information.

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

    for result in results:
        items.append({
            "title": result.get("title", ""),
            "url": result.get("href", ""),
            "snippet": result.get("body", ""),
        })

    return {
        "query": query,
        "results": items,
    }
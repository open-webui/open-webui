from __future__ import annotations

import requests
from open_webui.retrieval.web.main import SearchResult, get_filtered_results


def search_contextdev(
    api_key: str | None,
    query: str,
    count: int,
    filter_list: list[str] | None = None,
) -> list[SearchResult]:
    """Search using Context.dev's Web Search API and return SearchResult objects.

    Works both keyless (up to 10 results) and with an optional API key
    (lifting rate limits and supporting up to 100 results).

    Args:
        api_key (str | None): Optional Context.dev API key.
        query (str): The query to search for.
        count (int): The maximum number of results to return.
        filter_list (list[str] | None): Domains to allow or block.

    Returns:
        A list of SearchResult objects.
    """
    url = 'https://api.context.dev/v1/search'
    key = (api_key or '').strip()
    headers = {
        'Accept': 'application/json',
        'Content-Type': 'application/json',
    }
    if key:
        headers['Authorization'] = f'Bearer {key}'

    limit = max(1, min(count, 100 if key else 10))
    payload = {
        'query': query.strip()[:500],
        'limit': limit,
    }

    response = requests.post(url, headers=headers, json=payload, timeout=15)
    response.raise_for_status()

    results = response.json().get('results', [])
    if filter_list:
        results = get_filtered_results(results, filter_list)

    return [
        SearchResult(
            link=result.get('url', ''),
            title=result.get('title'),
            snippet=_build_snippet(result),
        )
        for result in results[:count]
    ]


def _build_snippet(result: dict) -> str:
    """Return description or joined highlights for a Context.dev search result."""
    description = result.get('description')
    if description:
        return str(description)
    highlights = result.get('highlights') or []
    return '\n\n'.join(str(part) for part in highlights if part)

from __future__ import annotations

import logging

import requests
from open_webui.env import SREZAI_API_BASE_URL
from open_webui.retrieval.web.main import SearchResult, get_filtered_results

log = logging.getLogger(__name__)


def search_srezai(
    api_key: str,
    query: str,
    count: int,
    filter_list: list[str] | None = None,
) -> list[SearchResult]:
    """Search with срезAI and return the results as a list of SearchResult objects.

    срезAI (srezai.ru) is a Russian-first web search API for AI agents:
    POST /api/v1/search with Bearer auth, results carry source URLs.

    Args:
        api_key (str): срезAI API key (srz_live_...)
        query (str): The query to search for
        count (int): The maximum number of results to return
        filter_list (list[str] | None): Domain allow/block list

    Returns:
        A list of SearchResult objects.
    """
    url = f'{SREZAI_API_BASE_URL}/api/v1/search'
    headers = {
        'Content-Type': 'application/json',
        'Authorization': f'Bearer {api_key}',
    }
    data = {'query': query, 'num': count}
    response = requests.post(url, headers=headers, json=data, timeout=30)
    response.raise_for_status()

    json_response = response.json()

    results = json_response.get('results', [])
    if filter_list:
        results = get_filtered_results(results, filter_list)

    return [
        SearchResult(
            link=result['url'],
            title=result.get('title', ''),
            # The API returns the cleaned page text in `content`; `snippet` is
            # accepted as a fallback in case a shorter form is returned.
            snippet=result.get('content') or result.get('snippet'),
        )
        for result in results
        if result.get('url')
    ]

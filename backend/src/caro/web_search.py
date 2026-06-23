"""
Web search — a real search capability for the agent.

Two providers, picked automatically:
  * Tavily  — used when ``TAVILY_API_KEY`` is set. Agent-oriented results plus a
    synthesized answer, fetched over HTTP (no extra dependency).
  * DuckDuckGo — zero-config fallback via the ``ddgs`` library, so search works
    out of the box with no API key.

Both return the same normalized shape::

    {"provider": "tavily" | "duckduckgo",
     "answer": str | None,
     "results": [{"title": str, "url": str, "snippet": str}, ...]}
"""

from __future__ import annotations

import asyncio
from typing import Any

import structlog

from caro.config import Settings, get_settings

logger = structlog.get_logger(__name__)

_TAVILY_URL = "https://api.tavily.com/search"


async def web_search(
    query: str,
    *,
    max_results: int = 5,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Run a web search via the best available provider."""
    settings = settings or get_settings()
    max_results = max(1, min(max_results, 10))

    if settings.tavily_api_key:
        try:
            return await _tavily(query, max_results, settings.tavily_api_key)
        except Exception:
            logger.warning("web_search.tavily_failed_falling_back", query=query[:80])

    return await _duckduckgo(query, max_results)


async def _tavily(query: str, max_results: int, api_key: str) -> dict[str, Any]:
    import httpx

    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            _TAVILY_URL,
            json={
                "api_key": api_key,
                "query": query,
                "max_results": max_results,
                "search_depth": "basic",
                "include_answer": True,
            },
        )
        resp.raise_for_status()
        data = resp.json()

    results = [
        {
            "title": str(r.get("title", "")),
            "url": str(r.get("url", "")),
            "snippet": str(r.get("content", "")),
        }
        for r in data.get("results", [])
    ]
    return {"provider": "tavily", "answer": data.get("answer"), "results": results}


async def _duckduckgo(query: str, max_results: int) -> dict[str, Any]:
    # ddgs is synchronous; run it off the event loop.
    def _run() -> list[dict[str, Any]]:
        from ddgs import DDGS

        with DDGS() as ddgs:
            return list(ddgs.text(query, max_results=max_results))

    raw = await asyncio.to_thread(_run)
    results = [
        {
            "title": str(r.get("title", "")),
            "url": str(r.get("href", "") or r.get("url", "")),
            "snippet": str(r.get("body", "")),
        }
        for r in raw
    ]
    return {"provider": "duckduckgo", "answer": None, "results": results}

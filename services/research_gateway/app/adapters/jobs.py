"""Published job listings from the hiring systems companies use.

Greenhouse, Lever and Ashby each document a public, unauthenticated endpoint for
the listings a company has chosen to publish. Only those three hosts can be
reached from here: the caller supplies a board name, never a URL.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from pydantic import HttpUrl

from services.research_gateway.app.adapters.webpage import WebPageAdapter
from services.research_gateway.app.errors import GatewayAdapterError
from services.research_gateway.app.normalization import normalize_whitespace
from services.research_gateway.app.schemas import (
    FetchRequest,
    JobBoardProvider,
    JobListing,
    JobsRequest,
)

_ENDPOINTS: dict[JobBoardProvider, str] = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{board}/jobs",
    "lever": "https://api.lever.co/v0/postings/{board}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{board}",
}
_PUBLIC_BOARDS: dict[JobBoardProvider, str] = {
    "greenhouse": "https://job-boards.greenhouse.io/{board}",
    "lever": "https://jobs.lever.co/{board}",
    "ashby": "https://jobs.ashbyhq.com/{board}",
}


def public_board_url(provider: JobBoardProvider, board: str) -> str:
    return _PUBLIC_BOARDS[provider].format(board=board)


def _when(value: object) -> datetime | None:
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value / 1000, UTC)
        if isinstance(value, str) and value:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except (ValueError, OverflowError, OSError):
        pass
    return None


def _text(value: object) -> str:
    if isinstance(value, dict):
        value = value.get("name")
    return normalize_whitespace(str(value or ""))[:300]


def _listing(provider: JobBoardProvider, item: dict[str, object]) -> JobListing | None:
    if provider == "greenhouse":
        # `updated_at` moves whenever a listing is edited, so it is not used: it
        # would make every old role look newly opened.
        title, location = item.get("title"), item.get("location")
        url, published = item.get("absolute_url"), item.get("first_published")
    elif provider == "lever":
        categories = item.get("categories")
        title = item.get("text")
        location = categories.get("location") if isinstance(categories, dict) else None
        url, published = item.get("hostedUrl"), item.get("createdAt")
    else:
        if item.get("isListed") is False:
            return None
        title, location = item.get("title"), item.get("location")
        url, published = item.get("jobUrl"), item.get("publishedAt")
    if not _text(title) or not isinstance(url, str) or not url.startswith("https://"):
        return None
    return JobListing(
        title=_text(title),
        location=_text(location),
        url=HttpUrl(url),
        published_at=_when(published),
    )


class JobBoardAdapter:
    def __init__(self, webpage: WebPageAdapter) -> None:
        self.webpage = webpage

    async def fetch(self, request: JobsRequest) -> list[JobListing]:
        document = await self.webpage.fetch(
            FetchRequest(
                workspace_id=request.workspace_id,
                research_run_id=request.research_run_id,
                url=HttpUrl(_ENDPOINTS[request.provider].format(board=request.board)),
                # Two of the three include full descriptions, which run to megabytes.
                max_bytes=5_000_000,
            ),
            byte_limit=5_000_000,
            documented_api=True,
        )
        try:
            payload = json.loads(document.text)
        except ValueError as exc:
            raise GatewayAdapterError(
                "JOB_BOARD_UNREADABLE", "Job board returned an unreadable response"
            ) from exc
        items = payload.get("jobs") if isinstance(payload, dict) else payload
        if not isinstance(items, list):
            raise GatewayAdapterError(
                "JOB_BOARD_UNREADABLE", "Job board returned an unexpected response"
            )
        return [
            listing
            for item in items
            if isinstance(item, dict) and (listing := _listing(request.provider, item))
        ][:1000]

"""Feeds and job boards: found on the company's own page, dated by their publisher."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from pydantic import HttpUrl, ValidationError

from services.research_gateway.app.adapters.jobs import JobBoardAdapter
from services.research_gateway.app.adapters.rss import RSSAdapter, _entry_date
from services.research_gateway.app.adapters.webpage import _HTMLTextExtractor, _job_boards
from services.research_gateway.app.errors import GatewayAdapterError
from services.research_gateway.app.schemas import (
    FetchRequest,
    JobsRequest,
    RSSRequest,
    SourceDocumentInput,
)

CONTEXT = {"workspace_id": "w", "research_run_id": "r"}


class _Page:
    def __init__(self, text: str) -> None:
        self.text, self.requested = text, ""

    async def fetch(self, request: FetchRequest, *, byte_limit: int | None = None) -> SourceDocumentInput:
        self.requested = str(request.url)
        return SourceDocumentInput(
            platform="web", source_type="webpage", backend="test", url=request.url,
            canonical_url=request.url, title="t", content_type="application/json", text=self.text,
        )


def test_boards_are_read_from_the_page() -> None:
    html = """<a href="https://jobs.ashbyhq.com/acme/123">Role</a>
      <script src="https://boards.greenhouse.io/embed/job_board/js?for=acmeinc"></script>
      <a href="https://jobs.lever.co/acme-co">Jobs</a>"""
    assert _job_boards(html) == [
        {"provider": "ashby", "board": "acme"},
        {"provider": "greenhouse", "board": "acmeinc"},
        {"provider": "lever", "board": "acme-co"},
    ]
    assert _job_boards("<p>We use Greenhouse and Lever to hire.</p>") == []


def test_feeds_are_read_from_link_tags_only() -> None:
    parser = _HTMLTextExtractor()
    parser.feed('<link rel="alternate" type="application/rss+xml" href="/rss.xml"><link rel="stylesheet" href="/a.css"><a href="/feed">feed</a>')
    assert parser.feeds == ["/rss.xml"]


@pytest.mark.parametrize(
    "value",
    ["Tue, 22 Dec 2026 10:00:00 GMT", "2026-12-22T10:00:00Z", "2026-12-22T11:00:00+01:00"],
)
def test_rss_and_atom_dates_are_both_understood(value: str) -> None:
    """Atom dates were dropped, so half of all feeds looked undated."""
    assert _entry_date(SimpleNamespace(published=value)) == datetime(2026, 12, 22, 10, tzinfo=UTC)


def test_an_unreadable_date_is_no_date() -> None:
    assert _entry_date(SimpleNamespace(published="last week")) is None
    assert _entry_date(SimpleNamespace()) is None


@pytest.mark.asyncio
async def test_a_headline_without_a_summary_is_kept() -> None:
    feed = """<rss version="2.0"><channel><title>Acme</title><item><title>Acme acquires Beta</title>
      <link>https://acme.com/news/beta</link><pubDate>Tue, 22 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>"""
    adapter = RSSAdapter()
    adapter.webpage = _Page(feed)  # type: ignore[assignment]
    [entry] = await adapter.fetch(RSSRequest(url=HttpUrl("https://acme.com/rss.xml"), **CONTEXT))
    assert (entry.title, entry.text) == ("Acme acquires Beta", "Acme acquires Beta")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider,payload,host",
    [
        ("greenhouse", {"jobs": [{"title": "AE", "location": {"name": "Paris"}, "absolute_url": "https://x.io/1",
                                  "first_published": "2026-12-01T00:00:00Z", "updated_at": "2026-12-23T00:00:00Z"}]},
         "https://boards-api.greenhouse.io/"),
        ("lever", [{"text": "AE", "categories": {"location": "Paris"}, "hostedUrl": "https://x.io/1",
                    "createdAt": 1796083200000}], "https://api.lever.co/"),
        ("ashby", {"jobs": [{"title": "AE", "location": "Paris", "jobUrl": "https://x.io/1",
                             "publishedAt": "2026-12-01T00:00:00Z", "isListed": True},
                            {"title": "Secret", "jobUrl": "https://x.io/2", "isListed": False}]},
         "https://api.ashbyhq.com/"),
    ],
)
async def test_each_board_yields_the_date_a_role_opened(provider: str, payload: object, host: str) -> None:
    page = _Page(json.dumps(payload))
    [job] = await JobBoardAdapter(page).fetch(  # type: ignore[arg-type]
        JobsRequest(provider=provider, board="acme", **CONTEXT)  # type: ignore[arg-type]
    )
    assert page.requested.startswith(host)
    assert (job.title, job.location) == ("AE", "Paris")
    # Greenhouse's updated_at would make an old, edited role look new.
    assert job.published_at == datetime(2026, 12, 1, tzinfo=UTC)


@pytest.mark.asyncio
async def test_a_broken_board_is_an_error_not_an_empty_one() -> None:
    for text in ("<html>", '{"error": 1}'):
        with pytest.raises(GatewayAdapterError):
            await JobBoardAdapter(_Page(text)).fetch(  # type: ignore[arg-type]
                JobsRequest(provider="ashby", board="acme", **CONTEXT)
            )


@pytest.mark.parametrize("board", ["../v1/other", "a/b", "a?x=1", "", "evil.com/x", "a b"])
def test_a_board_name_cannot_change_the_address(board: str) -> None:
    with pytest.raises(ValidationError):
        JobsRequest(provider="ashby", board=board, **CONTEXT)

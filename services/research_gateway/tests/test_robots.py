"""A site's robots.txt decides what GoPilot reads."""

from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest
from pydantic import HttpUrl

from services.research_gateway.app.adapters import webpage
from services.research_gateway.app.errors import GatewayAdapterError
from services.research_gateway.app.schemas import FetchRequest
from services.research_gateway.app.security.robots import allowed, parse
from services.research_gateway.app.security.url_policy import ResolvedTarget

AGENT = "GoPilotResearch"
REAL_CLIENT = httpx.AsyncClient


@pytest.mark.parametrize(
    "text,path,expected",
    [
        ("User-agent: *\nDisallow: /", "/careers", False),
        ("User-agent: *\nDisallow:", "/careers", True),
        ("", "/careers", True),
        # The longest rule wins, whichever comes first.
        ("User-agent: *\nDisallow: /\nAllow: /blog", "/blog/post", True),
        ("User-agent: *\nAllow: /\nDisallow: /private", "/private/x", False),
        ("User-agent: *\nDisallow: /a\nAllow: /a", "/a", True),
        ("User-agent: *\nDisallow: /*.pdf$", "/files/a.pdf", False),
        ("User-agent: *\nDisallow: /*.pdf$", "/files/a.pdf.html", True),
        ("User-agent: *\nDisallow: /*?q=", "/search?q=x", False),
        # A group that names us replaces the general one.
        ("User-agent: *\nDisallow: /\n\nUser-agent: gopilotresearch\nAllow: /", "/x", True),
        ("User-agent: *\nAllow: /\n\nUser-agent: Bing\nUser-agent: GoPilotResearch\nDisallow: /x", "/x", False),
        ("User-agent: OtherBot\nDisallow: /", "/x", True),
        ("# note\nUSER-AGENT : * # all\ndisallow : /x # y", "/x", False),
    ],
)
def test_rules_follow_the_standard(text: str, path: str, expected: bool) -> None:
    assert allowed(parse(text, AGENT), f"https://acme.com{path}") is expected


def test_a_hostile_pattern_cannot_stall_the_gateway() -> None:
    """The first version used a regular expression, and this froze it."""
    rules = parse("User-agent: *\nDisallow: /" + "*a" * 5000 + "*b$", AGENT)
    assert allowed(rules, "https://acme.com/" + "a" * 4000) is True


Handler = Callable[[httpx.Request], httpx.Response]


async def _fetch(monkeypatch: pytest.MonkeyPatch, handler: Handler, path: str, **options: bool):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(
        webpage.httpx, "AsyncClient",
        lambda **kwargs: REAL_CLIENT(transport=httpx.MockTransport(handler), **kwargs),
    )
    monkeypatch.setattr(
        webpage, "resolve_public_url",
        lambda url: ResolvedTarget(url=url, hostname=httpx.URL(url).host, port=443, scheme="https", addresses=("93.184.216.34",)),
    )
    request = FetchRequest(workspace_id="w", research_run_id="r", url=HttpUrl(f"https://acme.com{path}"))
    return await webpage.WebPageAdapter().fetch(request, **options)


def _site(robots: httpx.Response, seen: list[str]) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path == "/robots.txt":
            return robots
        return httpx.Response(200, headers={"content-type": "text/html"}, text="<p>Hello there</p>")
    return handler


@pytest.mark.asyncio
async def test_a_disallowed_page_is_never_requested(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    robots = httpx.Response(200, text="User-agent: *\nDisallow: /careers")
    with pytest.raises(GatewayAdapterError) as caught:
        await _fetch(monkeypatch, _site(robots, seen), "/careers")
    assert caught.value.code == "ROBOTS_DISALLOWED"
    assert seen == ["/robots.txt"]
    assert "Hello" in (await _fetch(monkeypatch, _site(robots, seen), "/about")).text


@pytest.mark.asyncio
async def test_no_robots_file_means_no_restriction_but_a_failing_one_means_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert (await _fetch(monkeypatch, _site(httpx.Response(404), []), "/about")).text
    with pytest.raises(GatewayAdapterError):
        await _fetch(monkeypatch, _site(httpx.Response(503), []), "/about")


@pytest.mark.asyncio
async def test_a_documented_api_is_not_a_crawled_page(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    robots = httpx.Response(200, text="User-agent: *\nDisallow: /")
    assert (await _fetch(monkeypatch, _site(robots, seen), "/v1/jobs", documented_api=True)).text
    assert seen == ["/v1/jobs"]

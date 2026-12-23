from __future__ import annotations

import re
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx
from pydantic import HttpUrl

from services.research_gateway.app.config import settings
from services.research_gateway.app.errors import GatewayAdapterError
from services.research_gateway.app.normalization import canonicalize_url, normalize_whitespace
from services.research_gateway.app.schemas import AdapterHealth, FetchRequest, SourceDocumentInput
from services.research_gateway.app.security import robots
from services.research_gateway.app.security.content import classify_untrusted_content
from services.research_gateway.app.security.url_policy import (
    ResolvedTarget,
    UnsafeUrlError,
    resolve_public_url,
)


ALLOWED_CONTENT_TYPES = {
    "text/html",
    "text/plain",
    "application/xhtml+xml",
    "application/xml",
    "text/xml",
    "application/rss+xml",
    "application/atom+xml",
    "application/json",
}


_FEED_TYPES = {"application/rss+xml", "application/atom+xml"}
_JOB_BOARDS = (
    ("greenhouse", re.compile(
        r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/"
        r"(?:embed/job_board(?:/js)?\?for=)?([A-Za-z0-9][A-Za-z0-9_-]*)"
    )),
    ("lever", re.compile(r"jobs(?:\.eu)?\.lever\.co/([A-Za-z0-9][A-Za-z0-9_-]*)")),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9][A-Za-z0-9._-]*)")),
)


def _job_boards(html: str) -> list[dict[str, str]]:
    """Hiring boards this page points at. Read from the page, never guessed."""
    found = {
        (provider, board)
        for provider, pattern in _JOB_BOARDS
        for board in pattern.findall(html)
        if board not in {"embed", "v1"}
    }
    return [{"provider": provider, "board": board} for provider, board in sorted(found)][:5]


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._ignored_depth = 0
        self._title_depth = 0
        self.text: list[str] = []
        self.title: list[str] = []
        self.metadata: dict[str, str] = {}
        self.feeds: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        if lower in {"script", "style", "noscript", "svg", "template"}:
            self._ignored_depth += 1
        if lower == "title":
            self._title_depth += 1
        if lower == "link":
            link = {key.lower(): value or "" for key, value in attrs}
            if link.get("type", "").lower() in _FEED_TYPES and link.get("href"):
                self.feeds.append(link["href"])
        if lower == "meta":
            values = {key.lower(): value or "" for key, value in attrs}
            key = values.get("property") or values.get("name")
            value = values.get("content")
            if key and value and key.lower() in {
                "author",
                "article:published_time",
                "og:title",
                "description",
                "og:description",
                "content-language",
            }:
                self.metadata[key.lower()] = value

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in {"script", "style", "noscript", "svg", "template"}:
            self._ignored_depth = max(0, self._ignored_depth - 1)
        if lower == "title":
            self._title_depth = max(0, self._title_depth - 1)

    def handle_data(self, data: str) -> None:
        if self._ignored_depth:
            return
        if self._title_depth:
            self.title.append(data)
        self.text.append(data)


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except ValueError:
        return None


def _pinned_request(client: httpx.AsyncClient, target: ResolvedTarget) -> httpx.Request:
    """Build a request bound to an address that already passed policy.

    The URL's hostname is replaced by a validated literal address, while `Host` and
    the TLS SNI/certificate hostname stay the original name. This closes the
    DNS-rebinding window: without it, httpx would resolve the name a second time at
    connect and could reach an address the policy never saw. TLS verification is
    unaffected because `sni_hostname` drives certificate matching.
    """

    return client.build_request(
        "GET",
        target.pinned_url(target.addresses[0]),
        headers={"Host": target.host_header},
        extensions={"sni_hostname": target.hostname},
    )


class WebPageAdapter:
    name = "web"

    def __init__(self) -> None:
        self._robots = robots.RobotsCache()

    async def _robots_rules(
        self, client: httpx.AsyncClient, origin: str
    ) -> robots.Rules:
        cached = self._robots.get(origin)
        if cached is not None:
            return cached
        rules: robots.Rules = []
        url = f"{origin}/robots.txt"
        for _ in range(settings.max_redirects + 1):
            try:
                request = _pinned_request(client, resolve_public_url(url))
            except UnsafeUrlError:
                break
            async with client.stream(
                request.method, request.url, headers=request.headers,
                extensions=request.extensions,
            ) as response:
                location = response.headers.get("location")
                if response.status_code in {301, 302, 303, 307, 308} and location:
                    url = urljoin(url, location)
                    continue
                if response.status_code >= 500:
                    # The standard: if a site cannot say, assume it says no.
                    rules = [(False, "/")]
                elif response.status_code < 300:
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) >= robots.MAX_BYTES:
                            break
                    text = bytes(body[: robots.MAX_BYTES]).decode("utf-8", "replace")
                    rules = robots.parse(text, settings.user_agent.split("/", 1)[0])
            break  # any other status means the site publishes no rules
        self._robots.put(origin, rules)
        return rules

    async def health(self) -> AdapterHealth:
        return AdapterHealth(
            adapter=self.name,
            status="available",
            backend="safe-httpx",
            detail="HTTP(S) fetch with DNS, redirect, type, size, and timeout policy",
        )

    async def fetch(
        self,
        request: FetchRequest,
        *,
        byte_limit: int | None = None,
        documented_api: bool = False,
    ) -> SourceDocumentInput:
        """The keyword options are for adapters here; gateway callers cannot set them.

        `documented_api` marks an endpoint its operator publishes for programs to
        call. robots.txt is about crawling pages, so it does not apply there.
        """
        url = str(request.url)
        max_bytes = min(request.max_bytes, byte_limit or settings.default_max_bytes)
        headers = {
            "User-Agent": settings.user_agent,
            "Accept": "text/html,text/plain,application/xhtml+xml,application/xml,"
            "application/rss+xml,application/atom+xml,application/json;q=0.8",
        }
        timeout = httpx.Timeout(
            settings.fetch_timeout_seconds,
            connect=min(10.0, settings.fetch_timeout_seconds),
        )
        redirect_count = 0
        try:
            async with httpx.AsyncClient(
                timeout=timeout,
                follow_redirects=False,
                headers=headers,
            ) as client:
                for _ in range(settings.max_redirects + 1):
                    try:
                        target = resolve_public_url(url)
                    except UnsafeUrlError as exc:
                        raise GatewayAdapterError(
                            "URL_POLICY_BLOCKED", str(exc)
                        ) from exc
                    site = urlsplit(url)
                    if not documented_api and not robots.allowed(
                        await self._robots_rules(client, f"{site.scheme}://{site.netloc}"),
                        url,
                    ):
                        raise GatewayAdapterError(
                            "ROBOTS_DISALLOWED",
                            "The site's robots.txt asks tools not to read this page",
                        )
                    pinned = _pinned_request(client, target)
                    async with client.stream(
                        pinned.method,
                        pinned.url,
                        headers=pinned.headers,
                        extensions=pinned.extensions,
                    ) as response:
                        if response.status_code in {301, 302, 303, 307, 308}:
                            location = response.headers.get("location")
                            if not location:
                                raise GatewayAdapterError(
                                    "SOURCE_UNAVAILABLE", "Redirect had no destination"
                                )
                            url = urljoin(url, location)
                            redirect_count += 1
                            continue
                        if response.status_code == 429:
                            raise GatewayAdapterError(
                                "RATE_LIMITED",
                                "Source rate limit reached",
                                retryable=True,
                            )
                        if response.status_code >= 500:
                            raise GatewayAdapterError(
                                "SOURCE_UNAVAILABLE",
                                "Source temporarily unavailable",
                                retryable=True,
                            )
                        # A missing page and a refused page mean different things.
                        # Most company sites simply have no /careers or /customers
                        # page; reporting that as a research failure would be both
                        # alarming and wrong. Being forbidden is a real obstacle.
                        if response.status_code in {404, 410}:
                            raise GatewayAdapterError(
                                "SOURCE_NOT_FOUND",
                                f"No such page (HTTP {response.status_code})",
                            )
                        if response.status_code in {401, 403}:
                            raise GatewayAdapterError(
                                "SOURCE_FORBIDDEN",
                                f"Access refused (HTTP {response.status_code})",
                            )
                        if response.status_code >= 400:
                            raise GatewayAdapterError(
                                "SOURCE_UNAVAILABLE",
                                f"Source returned HTTP {response.status_code}",
                            )
                        content_type = (
                            response.headers.get("content-type", "")
                            .split(";", 1)[0]
                            .strip()
                            .lower()
                        )
                        if content_type not in ALLOWED_CONTENT_TYPES:
                            raise GatewayAdapterError(
                                "UNSUPPORTED_CONTENT_TYPE",
                                f"Unsupported content type: {content_type or 'unknown'}",
                            )
                        # Truncate at the limit rather than discarding the response.
                        # Large marketing homepages are common, and the leading bytes
                        # carry the title and hero copy that identity verification
                        # needs. Never buffering more than max_bytes keeps the
                        # resource bound intact.
                        body = bytearray()
                        truncated = False
                        async for chunk in response.aiter_bytes():
                            remaining = max_bytes - len(body)
                            if len(chunk) >= remaining:
                                body.extend(chunk[:remaining])
                                truncated = True
                                break
                            body.extend(chunk)
                        # The logical URL, not the pinned IP literal we connected to.
                        final_url = url
                        break
                else:
                    raise GatewayAdapterError(
                        "SOURCE_UNAVAILABLE", "Redirect limit exceeded"
                    )
        except httpx.TimeoutException as exc:
            raise GatewayAdapterError(
                "FETCH_TIMEOUT", "Source retrieval timed out", retryable=True
            ) from exc
        except httpx.NetworkError as exc:
            raise GatewayAdapterError(
                "SOURCE_UNAVAILABLE", "Source network request failed", retryable=True
            ) from exc

        encoding = response.encoding or "utf-8"
        decoded = bytes(body).decode(encoding, errors="replace")
        metadata: dict[str, object] = {
            "http_status": response.status_code,
            "content_length": len(body),
            "redirect_count": redirect_count,
            "truncated": truncated,
        }
        title = final_url
        author = None
        published_at = None
        language = None
        if content_type in {"text/html", "application/xhtml+xml"}:
            parser = _HTMLTextExtractor()
            parser.feed(decoded)
            text = normalize_whitespace(" ".join(parser.text))
            title = normalize_whitespace(
                parser.metadata.get("og:title") or " ".join(parser.title)
            ) or final_url
            author = parser.metadata.get("author")
            published_at = _parse_datetime(parser.metadata.get("article:published_time"))
            language = parser.metadata.get("content-language")
            metadata.update(parser.metadata)
            metadata["feeds"] = [urljoin(final_url, href) for href in parser.feeds[:5]]
            metadata["job_boards"] = _job_boards(decoded)
        else:
            text = normalize_whitespace(decoded)
        if not text:
            raise GatewayAdapterError("SOURCE_UNAVAILABLE", "Source contained no readable text")
        metadata["content_security"] = classify_untrusted_content(text)
        return SourceDocumentInput(
            platform="web",
            source_type="webpage",
            backend="safe-httpx",
            url=HttpUrl(final_url),
            canonical_url=HttpUrl(canonicalize_url(final_url)),
            title=title[:500],
            author=author,
            published_at=published_at,
            language=language,
            content_type=content_type,
            text=text,
            metadata=metadata,
        )

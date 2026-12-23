"""An event must be real, dated, recent, and about this company.

The headlines below are real ones, collected from public company blogs. Most of
what companies publish is not news about them, so the refusals matter more than
the matches.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from apps.api.app.services.company_events import (
    EVENT_WEIGHT,
    JobPosting,
    classify_headline,
    hiring_events,
    is_current,
)

NOW = datetime(2026, 12, 24, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    "company,domain,headline,kind",
    [
        ("MongoDB", "mongodb.com", "MongoDB Acquires Firebolt to Bring Lightning-Fast Real-Time Analytics Into Its Intelligent Data Platform", "ACQUISITION"),
        ("Supabase", "supabase.com", "Supabase is acquiring Turso", "ACQUISITION"),
        ("Clay", "clay.com", "Clay Workflows is now generally available", "NEW_PRODUCT"),
        ("Supabase", "supabase.com", "Realtime Replay is now generally available", "NEW_PRODUCT"),
        ("Cloudflare", "cloudflare.com", "Introducing global rate limiting", "NEW_PRODUCT"),
        ("Neon", "neon.tech", "We're lowering egress prices", "PRICING_CHANGE"),
        ("PlanetScale", "planetscale.com", "PlanetScale is now available on Azure", "NEW_PRODUCT"),
        ("Acme", "acme.com", "Acme raises $40M Series B to expand in Europe", "FUNDING"),
        ("Acme", "acme.com", "We raised our Series A", "FUNDING"),
        ("Acme", "acme.com", "Acme appoints Dana Lee as Chief Revenue Officer", "LEADERSHIP_CHANGE"),
        ("Acme", "acme.com", "We're opening an office in Singapore", "NEW_MARKET"),
        ("Acme", "acme.com", "Acme is now SOC 2 Type II certified", "COMPLIANCE"),
    ],
)
def test_events_are_recognised(company: str, domain: str, headline: str, kind: str) -> None:
    assert classify_headline(headline, company=company, domain=domain) == kind
    assert kind in EVENT_WEIGHT


@pytest.mark.parametrize(
    "company,domain,headline",
    [
        ("Webflow", "webflow.com", "How to display Trustpilot reviews on Webflow product pages"),
        ("Zapier", "zapier.com", "ClickUp vs. Asana: Which project management software should you use? [2027]"),
        ("Chargebee", "chargebee.com", "Subscription Pricing Strategies: 2026 Models & Guide"),
        ("Clay", "clay.com", "Announcing the winners of Clay's 2026 Data Partner Awards"),
        ("Intercom", "intercom.com", "Announcing the 2026 AI Sentiment Report: How end users feel about AI Agents"),
        ("Deel", "deel.com", "Best Laptops for Sales Reps in 2027"),
        ("Plausible", "plausible.io", "Google Analytics pricing: Free GA4 and paid GA360 explained"),
        ("Datadog", "datadoghq.com", "Datadog at NeurIPS 2026"),
    ],
)
def test_ordinary_posts_are_not_events(company: str, domain: str, headline: str) -> None:
    assert classify_headline(headline, company=company, domain=domain) is None


@pytest.mark.parametrize(
    "headline",
    [
        "OpenAI raises $10B at a new valuation",
        "Stripe acquires Bridge",
        "Google Cloud appoints Jane Roe as Chief Executive Officer",
        "Shopify is now available in Japan",
    ],
)
def test_someone_elses_news_on_this_companys_blog_is_not_its_own(headline: str) -> None:
    assert classify_headline(headline, company="Acme", domain="acme.com") is None


def _job(title: str, days_ago: int | None, place: str = "Remote") -> JobPosting:
    published = None if days_ago is None else NOW - timedelta(days=days_ago)
    return JobPosting(title, place, "https://jobs.example/1", published)


def _hiring(jobs: list[JobPosting]) -> list:
    return hiring_events(jobs, company="Acme", board_url="https://jobs.example", now=NOW)


def test_several_recent_roles_in_one_function_are_one_event() -> None:
    [event] = _hiring(
        [_job("Account Executive", 3), _job("Sales Development Representative", 9), _job("Chef", 1)]
    )
    assert event.kind == "SALES_HIRING"
    assert event.statement == "Acme posted 2 sales roles in the last 30 days."
    assert event.happened_at == NOW - timedelta(days=3)
    assert "Account Executive (2026-12-21)" in event.passage and "Chef" not in event.passage


def test_one_ordinary_opening_is_not_news_but_a_new_leader_is() -> None:
    assert _hiring([_job("Account Executive", 3)]) == []
    [event] = _hiring([_job("VP Sales", 3)])
    assert event.statement.endswith("including VP Sales.")


def test_old_undated_and_repeated_listings_do_not_count() -> None:
    assert _hiring([_job("Account Executive", 90), _job("Sales Manager", 200)]) == []
    assert _hiring([_job("Account Executive", None), _job("Sales Manager", None)]) == []
    # The same role in three cities is one opening.
    assert _hiring([_job("Account Executive", 2, city) for city in ("Rome", "Oslo", "Bonn")]) == []


def test_current_means_recent_and_not_in_the_future() -> None:
    assert is_current(NOW - timedelta(days=119), NOW)
    assert not is_current(NOW - timedelta(days=121), NOW)
    assert not is_current(NOW + timedelta(days=30), NOW)

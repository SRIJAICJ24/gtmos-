"""GTM Radar reports what was published, when, and where. Nothing more."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from apps.api.app.main import app
from apps.api.app.repositories.fixture import FixtureRepository
from apps.api.app.services.briefing import build_briefing

NOW = datetime.now(UTC)


@pytest.fixture
def briefs() -> dict:
    return {item.account.name: item for item in FixtureRepository().briefs.values()}


def test_every_event_has_a_date_in_range_and_a_source(briefs: dict) -> None:
    briefing = build_briefing(briefs.values(), now=NOW, days=30)
    assert [item.account_name for item in briefing.events] == [
        "Brightwave Analytics", "NovaLedger", "SignalForge AI",
    ]
    for event in briefing.events:
        assert briefing.since <= event.happened_at <= NOW
        assert str(event.source_url).startswith("https://") and event.passage


def test_a_recent_event_alone_is_not_a_reason_to_contact(briefs: dict) -> None:
    """Brightwave is hiring, but its fit is unknown: news, not a recommendation."""
    picks = [item.account_name for item in build_briefing(briefs.values(), now=NOW, days=30).contact_now]
    assert picks == ["NovaLedger", "SignalForge AI"]


def test_an_old_reason_stops_being_a_reason(briefs: dict) -> None:
    briefing = build_briefing(briefs.values(), now=NOW, days=7)
    assert briefing.contact_now == []
    assert "Nothing to send." in briefing.markdown


def test_undated_and_unsourced_signals_never_reach_the_timeline(briefs: dict) -> None:
    [signal] = briefs["NovaLedger"].current_signals
    signal.event_date = None
    briefs["SignalForge AI"].current_signals[0].source_id = "gone"
    names = {item.account_name for item in build_briefing(briefs.values(), now=NOW, days=120).events}
    assert names == {"Brightwave Analytics", "CloudKite"}


def test_ruled_out_companies_are_left_out_and_a_handled_draft_is_not_repeated(briefs: dict) -> None:
    briefs["NovaLedger"].brief_state = "DO_NOT_TARGET"
    briefs["SignalForge AI"].campaign.status = "approved"
    briefing = build_briefing(briefs.values(), now=NOW, days=30)
    assert "NovaLedger" not in briefing.markdown
    assert briefing.contact_now == []


def test_page_text_cannot_inject_markup_into_the_briefing(briefs: dict) -> None:
    briefs["NovaLedger"].current_signals[0].description = "[Click](https://evil.example) <img src=x>\n# Urgent"
    text = build_briefing(briefs.values(), now=NOW, days=30).markdown
    assert not re.search(r"(?<!\\)\]\(https://evil", text), "a link was formed from page text"
    assert not re.search(r"(?<!\\)<img", text) and "\n# Urgent" not in text


def test_the_endpoint_checks_its_range() -> None:
    client = TestClient(app)
    headers = {"X-Demo-User": "demo-user"}
    assert client.get("/api/v1/briefing?days=30", headers=headers).json()["watched"] >= 6
    assert client.get("/api/v1/briefing?days=0", headers=headers).status_code == 422
    assert client.get("/api/v1/briefing?days=999", headers=headers).status_code == 422


def test_future_dates_are_not_news(briefs: dict) -> None:
    briefs["NovaLedger"].current_signals[0].event_date = NOW + timedelta(days=30)
    assert "NovaLedger" not in {
        item.account_name for item in build_briefing(briefs.values(), now=NOW, days=30).events
    }

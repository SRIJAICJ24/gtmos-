"""An off-site job board counts only when the company's own page points to it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from apps.api.app.db.models import AccountRow, EvidenceFactRow, SourceDocumentRow
from apps.api.app.services.live_research import (
    _assess_account_evidence,
    _linked_job_board,
    _signals_from_facts,
)

WORKSPACE = uuid4()
NOW = datetime.now(UTC)
BOARD = "https://jobs.ashbyhq.com/acme"


def _page(path: str, boards: list[dict[str, str]]) -> SourceDocumentRow:
    url = f"https://acme.com/{path}"
    return SourceDocumentRow(id=uuid4(), url=url, canonical_url=url, title="Acme",
                             provenance={}, source_metadata={"job_boards": boards})


ACME = {"provider": "ashby", "board": "acme"}
OTHER = {"provider": "lever", "board": "customer"}


def test_the_careers_page_establishes_the_board() -> None:
    assert _linked_job_board([_page("", []), _page("careers", [ACME])]) == (
        "ashby", "acme", "https://acme.com/careers",
    )


def test_two_boards_are_a_guess_so_neither_is_used() -> None:
    assert _linked_job_board([_page("careers", [ACME, OTHER])]) is None


def test_a_board_linked_from_a_customer_story_is_not_this_companys() -> None:
    assert _linked_job_board([_page("customers", [OTHER])]) is None
    assert _linked_job_board([_page("careers", [ACME]), _page("blog", [OTHER])]) is not None


def _hiring(verified_via: str | None, days_ago: int = 3) -> tuple[SourceDocumentRow, EvidenceFactRow]:
    when = NOW - timedelta(days=days_ago)
    source = SourceDocumentRow(
        id=uuid4(), workspace_id=WORKSPACE, url=BOARD, canonical_url=BOARD,
        title="Acme job board", published_at=when,
        provenance={"source_role": "FIRST_PARTY", **({"verified_via": verified_via} if verified_via else {})},
        source_metadata={"event_type": "SALES_HIRING"},
    )
    passage = "Sales roles posted recently: Partnerships Manager (2026-12-20); SDR (2026-12-18)"
    fact = EvidenceFactRow(
        id=uuid4(), workspace_id=WORKSPACE, source_id=source.id, subject="Acme job board",
        predicate="states", object=passage, claim="Acme posted 2 sales roles in the last 30 days.",
        passage=passage, confidence="0.9", status="supported", observed_at=when,
    )
    return source, fact


def _judge(source: SourceDocumentRow, fact: EvidenceFactRow):  # type: ignore[no-untyped-def]
    account = AccountRow(
        id=uuid4(), workspace_id=WORKSPACE, name="Acme", domain="acme.com",
        attributes={"domain_validation": "VALIDATED", "domain_confidence": 0.99},
    )
    _, attached, by_fact, rejected = _assess_account_evidence(account, [fact], {source.id: source})
    signals = _signals_from_facts(
        attached, {source.id: source}, company_name="Acme", domain="acme.com",
        attachment_by_fact_id=by_fact,
    )
    return signals, rejected


def test_a_linked_board_becomes_a_dated_signal() -> None:
    source, fact = _hiring("https://acme.com/careers")
    signals, rejected = _judge(source, fact)
    assert not rejected
    assert [(kind, date) for kind, _, date in signals] == [("SALES_HIRING", source.published_at)]


def test_the_same_board_without_that_link_is_refused() -> None:
    """Same name, right industry, plausible roles, and no proof it is theirs."""
    signals, rejected = _judge(*_hiring(None))
    assert signals == [] and len(rejected) == 1


def test_a_link_from_someone_elses_site_proves_nothing() -> None:
    signals, rejected = _judge(*_hiring("https://unrelated.io/careers"))
    assert signals == [] and len(rejected) == 1


def test_a_stale_event_is_not_a_signal() -> None:
    signals, _ = _judge(*_hiring("https://acme.com/careers", days_ago=200))
    assert signals == []

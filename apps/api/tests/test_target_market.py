"""A company is judged against what the user typed, not a market fixed in code."""

from __future__ import annotations

import pytest

from apps.api.app.services.geography import mentions, spelled_out, target_places
from apps.api.app.services.live_research import _target_geography_terms
from apps.api.app.services.target_market import (
    TargetFit,
    assess_target_fit,
    target_size_range,
)


def _fit(target: str, page: str, *, places: str = "", staff: tuple[int, int] | None = None,
         validated: bool = True) -> TargetFit:
    return assess_target_fit(
        target_market=target,
        page_text=page,
        location_text=places,
        geography_terms=_target_geography_terms(target),
        employee_range=staff,
        domain_validated=validated,
    )


def test_a_us_company_can_qualify_for_a_us_market() -> None:
    """It never could: an India connection was a fixed requirement."""
    fit = _fit(
        "Software companies in the United States",
        "The API platform for developers.",
        places="New York, NY  Remote (US)",
    )
    assert fit.status == "QUALIFIED"
    assert "New York" in " ".join(fit.reasons)


def test_the_original_market_still_works() -> None:
    fit = _fit("Founder-led B2B SaaS companies in India", "A SaaS platform built in Bengaluru.")
    assert fit.status == "QUALIFIED"


def test_a_market_with_no_place_needs_no_place() -> None:
    fit = _fit("Developer tool startups", "Open-source SDK for developers.")
    assert fit.status == "QUALIFIED" and fit.geography is None
    assert "region" not in " ".join(fit.reasons)


def test_markets_outside_software() -> None:
    target = "Dental clinics in Canada"
    assert _fit(target, "Our dental clinic in Toronto welcomes families.").status == "QUALIFIED"
    other = _fit(target, "Toronto's favourite pizza.")
    assert other.industry is None and other.status != "QUALIFIED"


def test_unknown_is_neither_a_pass_nor_a_miss() -> None:
    fit = _fit("Software companies in Germany", "A software platform.")
    assert fit.geography is None
    assert fit.status == "QUALIFIED_WITH_UNCERTAINTY"
    assert any("remains unknown" in reason for reason in fit.reasons)


def test_unpublished_headcount_does_not_block_a_company() -> None:
    target = "SaaS companies with 10-50 employees"
    unknown = _fit(target, "A SaaS platform.")
    assert unknown.status == "QUALIFIED" and unknown.size is None
    assert "Company size remains unknown." in unknown.reasons
    assert _fit(target, "A SaaS platform.", staff=(30, 30)).size is True
    too_big = _fit(target, "A SaaS platform.", staff=(4000, 4000))
    assert too_big.size is False and too_big.status == "QUALIFIED_WITH_UNCERTAINTY"


def test_an_unconfirmed_website_never_qualifies() -> None:
    assert _fit("Software companies", "Software.", validated=False).status != "QUALIFIED"


@pytest.mark.parametrize(
    "target,evidence,place",
    [
        ("SaaS teams in the US", "offices in new york", "united states"),
        ("UK fintechs", "based in london", "united kingdom"),
        ("Startups in Germany", "made in berlin", "germany"),
        ("Agencies across Southeast Asia", "our jakarta team", "southeast asia"),
        ("Retailers in South Africa", "cape town warehouse", "south africa"),
        ("European scale-ups", "founded in lisbon", "europe"),
    ],
)
def test_places_are_understood_the_way_people_type_them(
    target: str, evidence: str, place: str
) -> None:
    places = target_places(target)
    assert list(places) == [place]
    assert any(mentions(evidence, term) for term in places[place])


def test_words_that_only_look_like_places() -> None:
    assert target_places("Tools that help us sell to founders") == {}
    assert not mentions("offices in indianapolis", "india")
    assert spelled_out("Remote, US; London, UK") == "Remote, United States; London, United Kingdom"


@pytest.mark.parametrize(
    "text,expected",
    [
        ("teams of 10-50 employees", (10, 50)),
        ("10–50 people", (10, 50)),
        ("under 200 employees", (1, 200)),
        ("1,000 to 5,000 staff", (1000, 5000)),
        ("500+ employees", (500, 10_000_000)),
        ("SaaS companies", None),
    ],
)
def test_size_ranges(text: str, expected: tuple[int, int] | None) -> None:
    assert target_size_range(text) == expected

"""Judge a company against the market the user described, and only that market.

Qualification used to be fixed in code: a company had to mention India, match a
handful of SaaS phrases and fall between 50 and 500 staff, whatever the user had
typed. Nobody selling anywhere else could ever be told a company was ready.

Each criterion now comes from the user's own words. One they did not mention is
not a criterion. One they did mention, but which the company's pages do not
settle, stays unknown: it is neither a pass nor a miss.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from apps.api.app.services.geography import mentions
from apps.api.app.services.intelligence_quality import (
    CriterionEvaluation,
    CriterionRequirement,
    CriterionState,
    decide_qualification,
)

_SOFTWARE_TARGET = re.compile(
    r"\b(?:saas|software|tech|technology|startups?|scale-?ups?|apps?|platforms?|developer tools?)\b",
    re.IGNORECASE,
)
_SOFTWARE_EVIDENCE = re.compile(
    r"\b(?:saas|software|platform|apis?|sdk|developers?|open[- ]source|dashboards?|"
    r"integrations?|workflows?|web app|mobile app|cloud)\b",
    re.IGNORECASE,
)
_PEOPLE = r"(?:employees|people|staff|person|team members|headcount)"
_RANGE = re.compile(rf"(\d[\d,]*)\s*(?:-|–|—|to)\s*(\d[\d,]*)\s*{_PEOPLE}?", re.IGNORECASE)
_AT_MOST = re.compile(rf"(?:under|below|fewer than|less than|up to)\s+(\d[\d,]*)\s*{_PEOPLE}", re.IGNORECASE)
_AT_LEAST = re.compile(
    rf"(?:over|above|more than|at least)\s+(\d[\d,]*)\s*{_PEOPLE}|(\d[\d,]*)\s*\+\s*{_PEOPLE}",
    re.IGNORECASE,
)

# Words that describe how a market is phrased rather than what it is.
_GENERIC = frozenset(
    """a an and the of for with that who which in to at on by from or our their we
    company companies business businesses team teams firm firms organisation
    organisations organization organizations brand brands founder founders led
    small medium mid size sized market large big early stage growing growth
    enterprise enterprises smb smbs b2b b2c d2c employees people staff person
    headcount based located across worldwide global selling sell sells need needs
    wanting want using use owned run""".split()
)


@dataclass(frozen=True)
class TargetFit:
    status: str
    reasons: list[str]
    industry: bool | None
    geography: bool | None
    size: bool | None


def _number(text: str) -> int:
    return int(text.replace(",", ""))


def target_size_range(target_market: str) -> tuple[int, int] | None:
    if match := _RANGE.search(target_market):
        low, high = _number(match.group(1)), _number(match.group(2))
        return (low, high) if low < high else None
    if match := _AT_MOST.search(target_market):
        return 1, _number(match.group(1))
    if match := _AT_LEAST.search(target_market):
        return _number(match.group(1) or match.group(2)), 10_000_000
    return None


def target_industry_words(
    target_market: str, geography_terms: tuple[str, ...]
) -> frozenset[str]:
    places = {word for term in geography_terms for word in re.findall(r"[a-z]+", term)}
    return frozenset(
        word
        for word in re.findall(r"[a-z][a-z-]{2,}", target_market.lower())
        if word not in _GENERIC
        and word not in places
        and not _SOFTWARE_TARGET.fullmatch(word)
    )


def _mentions_word(text: str, word: str) -> bool:
    stem = word[:-1] if word.endswith("s") and len(word) > 4 else word
    return re.search(rf"\b{re.escape(stem)}(?:s|es)?\b", text) is not None


def assess_target_fit(
    *,
    target_market: str,
    page_text: str,
    location_text: str,
    geography_terms: tuple[str, ...],
    employee_range: tuple[int, int] | None,
    domain_validated: bool,
) -> TargetFit:
    """`location_text` may add places a company hires in, which `page_text` omits."""
    text = page_text.lower()
    industry_words = target_industry_words(target_market, geography_terms)
    wants_software = _SOFTWARE_TARGET.search(target_market) is not None
    industry: bool | None = None
    industry_reason = ""
    if industry_words or wants_software:
        found = sorted(word for word in industry_words if _mentions_word(text, word))
        if found:
            industry = True
            industry_reason = f"Its website mentions {', '.join(found[:3])}, as your target market does."
        elif wants_software and _SOFTWARE_EVIDENCE.search(text):
            industry = True
            industry_reason = "Its website describes a software product."
        else:
            industry_reason = "Whether it is in your target industry remains unknown."

    geography: bool | None = None
    geography_reason = ""
    if geography_terms:
        places = f"{text} {location_text.lower()}"
        matched = next((term for term in geography_terms if mentions(places, term)), None)
        if matched:
            geography = True
            geography_reason = f"Its pages or job listings mention {matched.title()}, in your target region."
        else:
            geography_reason = "Any connection to your target region remains unknown."

    wanted = target_size_range(target_market)
    size: bool | None = None
    if wanted and employee_range:
        size = employee_range[1] >= wanted[0] and employee_range[0] <= wanted[1]

    evaluations = [
        CriterionEvaluation(
            "official_domain",
            CriterionRequirement.HARD,
            CriterionState.TRUE if domain_validated else CriterionState.UNKNOWN,
            reason=(
                "The official website was read and confirmed."
                if domain_validated
                else "The official website remains unverified."
            ),
        )
    ]
    for name, state, reason in (
        ("target_industry", industry, industry_reason),
        ("target_region", geography, geography_reason),
    ):
        if reason:
            evaluations.append(
                CriterionEvaluation(
                    name,
                    CriterionRequirement.HARD,
                    CriterionState.TRUE if state else CriterionState.UNKNOWN,
                    reason=reason,
                )
            )
    decision = decide_qualification(evaluations)
    status = decision.status
    reasons = list(decision.reasons)
    if wanted:
        if size is None:
            # Few companies publish headcount. Say so, but do not hold it against them.
            reasons.append("Company size remains unknown.")
        elif size:
            reasons.append("Its published team size is within your target range.")
        else:
            reasons.append("Its published team size is outside your target range.")
            if status == "QUALIFIED":
                status = "QUALIFIED_WITH_UNCERTAINTY"
    return TargetFit(status, reasons, industry, geography, size)

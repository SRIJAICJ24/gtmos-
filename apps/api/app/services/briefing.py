"""GTM Radar: what changed at the companies you watch, and what to do about it.

Built only from events that already passed the evidence and identity checks in
each company's brief, so it can add no claim of its own. A quiet week is reported
as a quiet week.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import datetime, timedelta

from apps.api.app.domain.models import (
    AccountOpportunityBrief,
    RadarBriefing,
    RadarEvent,
    RadarPick,
)

MAX_EVENTS = 100
_UNRESEARCHED = "CANONICALIZED_UNVERIFIED"


def _event_label(kind: str) -> str:
    return kind.replace("_", " ").lower()


def build_briefing(
    briefs: Iterable[AccountOpportunityBrief], *, now: datetime, days: int
) -> RadarBriefing:
    since = now - timedelta(days=days)
    events: list[RadarEvent] = []
    picks: list[RadarPick] = []
    identity: list[str] = []
    waiting: list[str] = []
    watched = quiet = 0
    for brief in briefs:
        account = brief.account
        if account.domain_validation == _UNRESEARCHED:
            waiting.append(account.name)
            continue
        watched += 1
        if brief.brief_state == "DO_NOT_TARGET":
            continue
        if brief.brief_state == "IDENTITY_REVIEW_REQUIRED":
            identity.append(account.name)
        sources = {item.id: item for item in brief.sources}
        recent: list[RadarEvent] = []
        for signal in brief.current_signals:
            # No date, no place on a timeline.
            if signal.event_date is None or not since <= signal.event_date <= now + timedelta(days=1):
                continue
            source = sources.get(signal.source_id or "")
            if source is None:
                continue
            recent.append(
                RadarEvent(
                    account_id=account.id,
                    account_name=account.name,
                    kind=signal.signal_type,
                    statement=signal.description,
                    happened_at=signal.event_date,
                    source_url=source.canonical_url,
                    passage=signal.supporting_passage or signal.description,
                )
            )
        recent.sort(key=lambda item: item.happened_at, reverse=True)
        events.extend(recent)
        if not recent:
            quiet += 1
        elif brief.brief_state == "FOUNDER_READY" and brief.campaign.status == "draft":
            picks.append(
                RadarPick(
                    account_id=account.id,
                    account_name=account.name,
                    domain=account.domain,
                    priority=account.scores.priority,
                    because=recent[0],
                )
            )
    events.sort(key=lambda item: item.happened_at, reverse=True)
    picks.sort(key=lambda item: item.priority, reverse=True)
    briefing = RadarBriefing(
        generated_at=now,
        since=since,
        days=days,
        watched=watched,
        quiet=quiet,
        contact_now=picks,
        events=events[:MAX_EVENTS],
        more_events=max(0, len(events) - MAX_EVENTS),
        needs_identity_review=identity,
        not_researched=waiting,
        markdown="",
    )
    return briefing.model_copy(update={"markdown": to_markdown(briefing)})


def _plain(text: str) -> str:
    """Page text goes into chat apps and documents; keep it from acting as markup."""
    return re.sub(r"([\\`*_\[\]<>#|])", r"\\\1", " ".join(text.split()))


def _line(event: RadarEvent, name: bool = True) -> str:
    who = f"**{_plain(event.account_name)}**: " if name else ""
    return (
        f"{who}{_plain(event.statement)} "
        f"({event.happened_at:%d %b %Y}, [source]({event.source_url}))"
    )


def to_markdown(briefing: RadarBriefing) -> str:
    lines = [
        f"# GTM briefing, {briefing.generated_at:%d %b %Y}",
        "",
        f"{briefing.watched} companies watched, last {briefing.days} days.",
        "",
        "## Contact now",
        "",
    ]
    if briefing.contact_now:
        lines += [
            f"{rank}. {_line(pick.because)}"
            for rank, pick in enumerate(briefing.contact_now, 1)
        ]
    else:
        lines.append("Nobody has both a confirmed fit and a recent event. Nothing to send.")
    lines += ["", "## What happened", ""]
    lines += [f"- {_line(event)}" for event in briefing.events] or [
        "No dated events in this period."
    ]
    if briefing.needs_identity_review:
        names = ", ".join(map(_plain, briefing.needs_identity_review))
        lines += ["", "## Needs you", "", f"- Confirm the right company: {names}"]
    lines += ["", f"{briefing.quiet} quiet. Every line links to where it was published."]
    return "\n".join(lines) + "\n"

"""Turn dated public posts and job listings into events worth acting on.

Most of what a company publishes is not news about the company. Measured on 566
real posts from 22 software companies, the bulk were how-to guides, comparisons
and customer stories. Treating those as buying signals is how a sales tool ends
up congratulating someone on a listicle, so the rules here prefer missing an
event to inventing one:

- the headline itself must state the event, not merely mention a related word;
- the company must be the one doing it ("Acme acquires Beta", not a post on
  Acme's blog about somebody else's acquisition);
- the event must carry its own date. An undated event is not reported at all.

Everything here is a pure function over text, so it can be checked against real
headlines without a network or a database.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

# How long an event stays a reason to get in touch.
CURRENT_DAYS = 120
HIRING_WINDOW_DAYS = 30
MAX_HIRING_EVENTS = 3

_NOT_NEWS = re.compile(
    r"""\bhow\ (?:to|we|i|do|does|can|the|a)\b | \bhow\ [A-Z]\w+
      | \bwhat(?:'s|’s|\ is|\ are|\ we)\b | \bwhy\b | \bwhen\ to\b | \bvs\.?\b | \bversus\b
      | \bguide\b | \btips?\b | \bbest\b | \btop\ \d | ^\d+\ | \balternatives?\b
      | \btutorial\b | \bexamples?\b | \btemplates?\b | \bchecklist\b | \bexplained\b
      | \bwebinar\b | \bpodcast\b | \bepisode\b | \blessons?\b | \btakeaways?\b
      | \bpredictions?\b | \btrends?\b | \brecap\b | \bcase\ stud(?:y|ies)\b
      | \bwinners?\b | \bawards?\b | \breport\b | ^comment\ on\b
      | \bbehind\ the\ scenes\b | \bdiaries\b | ^day\ \d | \?""",
    re.IGNORECASE | re.VERBOSE,
)

_TITLE_ROLE = (
    r"(?:chief\s+\w+(?:\s+\w+)?\s+officer|c[efmortips]o|president|general\s+manager|"
    r"(?:senior\s+|executive\s+)?vice\s+president|[se]?vp|head\s+of|country\s+manager)"
)
_REGION = (
    r"(?:europe|emea|apac|asia|africa|india|japan|australia|canada|brazil|latin\s+america|"
    r"latam|germany|france|spain|singapore|middle\s+east|dubai|uae|saudi\s+arabia|"
    r"the\s+(?:us|uk|united\s+states|united\s+kingdom|netherlands)|london|berlin|paris|"
    r"tokyo|sydney|toronto|dublin|new\s+york|san\s+francisco|bengaluru|bangalore)"
)
_MONEY = r"[$€£₹]\s?\d[\d.,]*\s?(?:m|b|k|bn|mn|million|billion|crore)?\b"

# (type, headline pattern, whether a named actor must be this company)
_EVENTS: tuple[tuple[str, re.Pattern[str], bool], ...] = tuple(
    (name, re.compile(pattern, re.IGNORECASE), actor)
    for name, pattern, actor in (
        ("FUNDING", rf"\b(?:rais(?:es?|ed|ing)|clos(?:es?|ed)|secur(?:es?|ed))\b.*(?:{_MONEY}|\bseries\s+[a-h]\b|\bseed\b|\bfunding\b)", True),
        ("FUNDING", r"\b(?:our|announc\w+(?:\s+\w+){0,3})\s+(?:\$\S+\s+)?series\s+[a-h]\b", True),
        ("ACQUISITION", r"\b(?:acquires?|acquired|acquiring|to\s+acquire|(?:is|are)\s+joining|joins)\b(?!.*\bas\b)", True),
        ("LEADERSHIP_CHANGE", rf"\b(?:appoint(?:s|ed)?|names?|named|welcom(?:es?|ing)|hires?|joins?|joining|promot(?:es?|ed))\b.*\b{_TITLE_ROLE}\b", True),
        ("NEW_MARKET", rf"\b(?:expand(?:s|ed|ing)?|expansion|launch(?:es|ed|ing)?|opens?|opening|arriv(?:es?|ing)|now\s+available|coming|lands?)\b(?:\s+\S+){{0,6}}?\s+(?:in|to|into|across)\s+{_REGION}\b", True),
        ("NEW_MARKET", rf"\b(?:opens?|opening|opened|new)\b.*\b(?:office|hq|headquarters|hub|data\s+cent(?:er|re)|region)\b.*\b{_REGION}\b", True),
        ("COMPLIANCE", r"\b(?:soc\s?2|hipaa|iso\s?\d{5}|fedramp|pci\s?dss)\b.*\b(?:compli\w+|certif\w+|attest\w+|authori[sz]\w+|achiev\w+)\b", True),
        ("COMPLIANCE", r"\b(?:now|achiev\w+|certified|earns?|receives?)\b.*\b(?:soc\s?2|hipaa|iso\s?\d{5}|fedramp|pci\s?dss)\b", True),
        ("PRICING_CHANGE", r"\b(?:new|updat\w+|chang\w+|simpl\w+|lower\w*|increas\w+)\b(?:\s+\S+){0,3}?\s+(?:to\s+(?:our\s+)?)?(?:pricing|price|prices|plans)\b", True),
        ("NEW_PRODUCT", r"^(?:introducing|announcing|meet|launching|now\s+(?:live|available|in\s+(?:public\s+|open\s+)?beta)|say\s+hello\s+to)\b", False),
        # Release-stage wording is how a company labels its own product, so a bare
        # product name ("Realtime Replay is now generally available") is enough.
        ("NEW_PRODUCT", r"\b(?:general\s+availability|generally\s+available|(?:public|private|open)\s+(?:beta|alpha|preview))\b", False),
        ("NEW_PRODUCT", r"\b(?:is|are)\s+(?:now\s+)?(?:available|live|here|open)\b", True),
        ("NEW_PRODUCT", r"\b(?:launches|launched|unveils|releases)\b", True),
    )
)

_FUNCTIONS: tuple[tuple[str, str, str], ...] = (
    # Order matters: "Customer Success Manager, Sales" is customer success.
    ("CUSTOMER_SUCCESS_HIRING", "customer success", r"customer\s+success|client\s+success|implementation|onboarding|technical\s+account\s+manager"),
    ("SUPPORT_HIRING", "customer support", r"customer\s+(?:support|service|experience|care)|support\s+(?:engineer|specialist|agent|manager|representative|associate)|technical\s+support"),
    ("SECURITY_HIRING", "security", r"security|infosec|grc|compliance"),
    ("SALES_HIRING", "sales", r"account\s+(?:executive|manager|director)|\bsales\b|\b[sbxa]dr\b|business\s+development|\bgtm\b|go-to-market|revenue|partnerships?|solutions?\s+(?:engineer|consultant|architect)"),
    ("MARKETING_HIRING", "marketing", r"marketing|demand\s+gen|\bbrand\b|\bseo\b|\bcontent\b|communications"),
    ("DATA_AI_HIRING", "data and AI", r"machine\s+learning|\bml\b|\bai\b|data\s+(?:scien|engineer|analy|platform)|research\s+(?:scientist|engineer)"),
    ("FINANCE_HIRING", "finance", r"financ|accountant|accounting|controller|fp&a|payroll|\btax\b|treasury"),
    ("PEOPLE_HIRING", "people and recruiting", r"recruit|talent|people\s+(?:partner|ops|operations)|human\s+resources|\bhr\b"),
    ("ENGINEERING_HIRING", "engineering", r"engineer|developer|\bsre\b|devops|architect"),
)
_FUNCTION_RULES = tuple(
    (kind, label, re.compile(pattern, re.IGNORECASE)) for kind, label, pattern in _FUNCTIONS
)
_LEADER = re.compile(rf"^\s*(?:{_TITLE_ROLE}|director)\b", re.IGNORECASE)


@dataclass(frozen=True)
class CompanyEvent:
    kind: str
    statement: str
    passage: str
    happened_at: datetime
    url: str


@dataclass(frozen=True)
class JobPosting:
    title: str
    location: str
    url: str
    published_at: datetime | None


def is_current(moment: datetime, now: datetime, days: int = CURRENT_DAYS) -> bool:
    # A post dated tomorrow is a time zone; one dated next month is a mistake.
    return now - timedelta(days=days) <= moment <= now + timedelta(days=1)


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _done_by(company: str, domain: str, headline: str, action_starts: int) -> bool:
    """Whether the words before the action name this company, or nobody."""
    subject = headline[:action_starts]
    if re.search(r"\b(?:we|we're|we've|our)\b", subject, re.IGNORECASE):
        return True
    names = {_key(company), _key(domain.split(".")[0])}
    # "Acme Cloud Platform is now available": the subject starts with the company.
    if any(name and _key(subject).startswith(name) for name in names):
        return True
    # A lone product name ("Compute Agent is now available") is the company's own
    # on its own blog. Two or more unknown proper nouns are usually someone else.
    return not subject.strip() or not re.search(r"[A-Z]", subject)


def classify_headline(headline: str, *, company: str, domain: str) -> str | None:
    """The event a headline states this company did, or None."""
    text = re.sub(r"\s+", " ", headline).strip()
    if not 8 <= len(text) <= 200 or _NOT_NEWS.search(text):
        return None
    for kind, pattern, needs_actor in _EVENTS:
        match = pattern.search(text)
        if match and (not needs_actor or _done_by(company, domain, text, match.start())):
            return kind
    return None


def _join(items: list[str]) -> str:
    return "; ".join(items)


def hiring_events(
    jobs: Iterable[JobPosting], *, company: str, board_url: str, now: datetime
) -> list[CompanyEvent]:
    """Group what a company started hiring for recently.

    One open role says little. Several in one function, or a new leader for it,
    says where the company is putting money.
    """
    groups: dict[tuple[str, str], list[tuple[datetime, JobPosting]]] = defaultdict(list)
    for job in jobs:
        published = job.published_at
        if published is None or not is_current(published, now, HIRING_WINDOW_DAYS):
            continue
        for kind, label, pattern in _FUNCTION_RULES:
            if pattern.search(job.title):
                groups[(kind, label)].append((published, job))
                break
    events: list[CompanyEvent] = []
    for (kind, label), found in groups.items():
        # The same role listed in six cities is one opening, not six.
        unique: dict[str, tuple[datetime, JobPosting]] = {}
        for published, job in sorted(found, key=lambda item: item[0], reverse=True):
            unique.setdefault(_key(job.title), (published, job))
        roles = list(unique.values())
        leaders = [job for _, job in roles if _LEADER.search(job.title)]
        if len(roles) < 2 and not leaders:
            continue
        newest = roles[0][0]
        listing = _join(
            [f"{job.title} ({published:%Y-%m-%d})" for published, job in roles[:8]]
        )
        count = f"{len(roles)} {label} role{'s' if len(roles) != 1 else ''}"
        lead = f", including {leaders[0].title}" if leaders else ""
        events.append(
            CompanyEvent(
                kind=kind,
                statement=f"{company} posted {count} in the last {HIRING_WINDOW_DAYS} days{lead}.",
                passage=f"{label.capitalize()} roles posted recently: {listing}",
                happened_at=newest,
                url=board_url,
            )
        )
    weight = {event.kind: len(event.passage) for event in events}
    events.sort(key=lambda event: (weight[event.kind], event.happened_at), reverse=True)
    return events[:MAX_HIRING_EVENTS]


# How strongly each kind of event suggests a buying moment. Judgement, not
# measurement: no public data ties these events to replies or deals.
EVENT_WEIGHT: dict[str, float] = {
    "FUNDING": 1.0,
    "ACQUISITION": 0.95,
    "LEADERSHIP_CHANGE": 0.95,
    "NEW_MARKET": 0.95,
    "SALES_HIRING": 0.9,
    "CUSTOMER_SUCCESS_HIRING": 0.9,
    "SUPPORT_HIRING": 0.9,
    "SECURITY_HIRING": 0.85,
    "MARKETING_HIRING": 0.85,
    "DATA_AI_HIRING": 0.8,
    "FINANCE_HIRING": 0.8,
    "PEOPLE_HIRING": 0.8,
    "ENGINEERING_HIRING": 0.75,
    "COMPLIANCE": 0.8,
    "PRICING_CHANGE": 0.7,
    "NEW_PRODUCT": 0.7,
}

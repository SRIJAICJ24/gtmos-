"""Places: which region a user means, and what on a page counts as evidence of it."""

from __future__ import annotations

import re

# Region -> names and major cities that evidence it. Matched as whole words.
REGIONS: dict[str, tuple[str, ...]] = {
    "india": ("india", "indian", "bengaluru", "bangalore", "hyderabad", "pune", "mumbai", "delhi", "chennai", "noida", "gurugram", "gurgaon", "kolkata", "ahmedabad"),
    "united states": ("united states", "u.s.", "usa", "san francisco", "new york", "boston", "austin", "seattle", "chicago", "denver", "los angeles", "atlanta", "california", "texas"),
    "united kingdom": ("united kingdom", "britain", "british", "england", "scotland", "london", "manchester", "edinburgh"),
    "canada": ("canada", "canadian", "toronto", "vancouver", "montreal"),
    "australia": ("australia", "australian", "sydney", "melbourne", "brisbane"),
    "new zealand": ("new zealand", "auckland", "wellington"),
    "germany": ("germany", "german", "berlin", "munich", "hamburg", "frankfurt"),
    "france": ("france", "french", "paris", "lyon"),
    "spain": ("spain", "madrid", "barcelona"),
    "italy": ("italy", "milan", "rome"),
    "netherlands": ("netherlands", "dutch", "amsterdam", "rotterdam"),
    "ireland": ("ireland", "irish", "dublin"),
    "sweden": ("sweden", "swedish", "stockholm"),
    "denmark": ("denmark", "danish", "copenhagen"),
    "norway": ("norway", "norwegian", "oslo"),
    "finland": ("finland", "finnish", "helsinki"),
    "poland": ("poland", "warsaw", "krakow"),
    "portugal": ("portugal", "lisbon"),
    "switzerland": ("switzerland", "swiss", "zurich", "geneva"),
    "austria": ("austria", "vienna"),
    "belgium": ("belgium", "brussels"),
    "israel": ("israel", "israeli", "tel aviv"),
    "united arab emirates": ("united arab emirates", "uae", "dubai", "abu dhabi"),
    "saudi arabia": ("saudi arabia", "riyadh", "jeddah"),
    "turkey": ("türkiye", "istanbul", "ankara"),
    "egypt": ("egypt", "cairo"),
    "nigeria": ("nigeria", "nigerian", "lagos", "abuja"),
    "kenya": ("kenya", "nairobi"),
    "south africa": ("south africa", "johannesburg", "cape town"),
    "singapore": ("singapore",),
    "japan": ("japan", "japanese", "tokyo", "osaka"),
    "south korea": ("south korea", "korean", "seoul"),
    "china": ("china", "shanghai", "beijing", "shenzhen"),
    "hong kong": ("hong kong",),
    "taiwan": ("taiwan", "taipei"),
    "indonesia": ("indonesia", "jakarta"),
    "malaysia": ("malaysia", "kuala lumpur"),
    "philippines": ("philippines", "manila"),
    "vietnam": ("vietnam", "hanoi", "ho chi minh"),
    "thailand": ("thailand", "bangkok"),
    "pakistan": ("pakistan", "karachi", "lahore"),
    "bangladesh": ("bangladesh", "dhaka"),
    "sri lanka": ("sri lanka", "colombo"),
    "brazil": ("brazil", "são paulo", "sao paulo", "rio de janeiro"),
    "mexico": ("mexico", "mexico city", "guadalajara"),
    "argentina": ("argentina", "buenos aires"),
    "colombia": ("colombia", "bogotá", "bogota"),
    "chile": ("chile", "santiago"),
}

_EUROPE = ("united kingdom", "germany", "france", "spain", "italy", "netherlands", "ireland", "sweden", "denmark", "norway", "finland", "poland", "portugal", "switzerland", "austria", "belgium")
_GULF = ("united arab emirates", "saudi arabia")
_ASIA = ("india", "singapore", "japan", "south korea", "china", "hong kong", "taiwan", "indonesia", "malaysia", "philippines", "vietnam", "thailand", "pakistan", "bangladesh", "sri lanka")
_AFRICA = ("nigeria", "kenya", "south africa", "egypt")
_LATAM = ("brazil", "mexico", "argentina", "colombia", "chile")

# Wider area -> (its own names, the regions inside it).
AREAS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "europe": (("europe", "european"), _EUROPE),
    "nordics": (("nordics", "nordic", "scandinavia"), ("sweden", "denmark", "norway", "finland")),
    "dach": (("dach",), ("germany", "austria", "switzerland")),
    "emea": (("emea",), _EUROPE + _GULF + _AFRICA + ("israel", "turkey")),
    "middle east": (("middle east", "gulf", "gcc", "mena"), _GULF + ("israel", "egypt", "turkey")),
    "africa": (("africa", "african"), _AFRICA),
    "apac": (("apac", "asia-pacific", "asia pacific"), _ASIA + ("australia", "new zealand")),
    "asia": (("asia", "asian"), _ASIA),
    "southeast asia": (("southeast asia", "south-east asia"), ("singapore", "indonesia", "malaysia", "philippines", "vietnam", "thailand")),
    "north america": (("north america",), ("united states", "canada")),
    "latin america": (("latin america", "latam", "south america"), _LATAM),
}

# Typed often, but unsafe to search pages for: "us" is also a pronoun.
_TYPED = {
    "united states": re.compile(r"\b(?:US|U\.S\.A?|USA|us-based|america|american)(?!\w)"),
    "united kingdom": re.compile(r"\b(?:UK|U\.K|uk-based)(?!\w)"),
}


def mentions(text: str, term: str) -> bool:
    """Whole words only: "india" must not match "Indianapolis"."""
    return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text) is not None


def target_places(target_market: str) -> dict[str, tuple[str, ...]]:
    """Each place the user named, with the words that would evidence it."""
    lowered = target_market.lower()
    found: dict[str, tuple[str, ...]] = {}
    for area, (names, members) in AREAS.items():
        if any(mentions(lowered, name) for name in names):
            found[area] = names + tuple(term for item in members for term in REGIONS[item])
    for region, terms in REGIONS.items():
        typed = _TYPED.get(region)
        # "south africa" contains "africa", but only the narrower place was meant.
        if any(mentions(lowered, term) for term in (region, *terms)) or (
            typed and typed.search(target_market)
        ):
            found[region] = terms
    if "south africa" in found and not mentions(lowered.replace("south africa", ""), "africa"):
        found.pop("africa", None)
    if "southeast asia" in found or "asia pacific" in lowered or "asia-pacific" in lowered:
        found.pop("asia", None)
    return found


def spelled_out(locations: str) -> str:
    """Job listings write "Remote, US". Expand codes that prose must not use."""
    text = re.sub(r"\bU\.?S\.?A?\b(?=\W|$)", "United States", locations)
    return re.sub(r"\bU\.?K\.?\b(?=\W|$)", "United Kingdom", text)

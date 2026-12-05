"""Deterministic news handling: de-duplication keys and keyword topic tagging.

Topic tags are a transparent keyword heuristic for filtering/sorting. They are NOT an assessment of
market impact; that is the News Intelligence Analyst's job (Phase 3), with sources cited.
"""

import hashlib
import re

TOPICS: dict[str, tuple[str, ...]] = {
    "gold": ("gold", "bullion", "xau", "precious metal"),
    "fed": ("federal reserve", "fed ", "fomc", "powell", "rate cut", "rate hike", "interest rate"),
    "inflation": ("inflation", "cpi", "pce", "consumer price"),
    "labour": ("payroll", "nfp", "jobs report", "unemployment", "jobless"),
    "dollar": ("dollar", "greenback", "dxy", "usd"),
    "yields": ("treasury", "yield", "bond"),
    "geopolitics": ("war", "sanction", "missile", "conflict", "tariff", "ceasefire", "invasion", "election"),
    "central_banks": (
        "ecb",
        "boe",
        "bank of japan",
        "boj",
        "central bank",
        "pboc",
        "snb",
        "rba",
        "rbnz",
        "bank of canada",
        "reserve bank",
    ),
    "crypto": ("bitcoin", "btc", "ether", "ethereum", "crypto", "solana", "xrp", "ripple", "stablecoin"),
    "fx": (
        "euro",
        "sterling",
        "pound",
        "yen",
        "swiss franc",
        "loonie",
        "aussie",
        "kiwi",
        "forex",
        "currency",
    ),
}
# Which topics matter most to each kind of market (headlines with them are shown to its analysts first).
MARKET_TOPICS = {"metal": ("gold",), "crypto": ("crypto",), "fx": ("fx", "central_banks", "dollar")}
_WORD = re.compile(r"[^a-z0-9 ]+")


def normalise_title(title: str) -> str:
    return " ".join(_WORD.sub(" ", title.lower()).split())


def content_hash(title: str) -> str:
    """Duplicate key: the normalised headline. Syndicated copies of one story use different URLs and
    sources but the same headline, so URL-based keys would count one story several times."""
    return hashlib.sha256(normalise_title(title).encode()).hexdigest()


def topics(title: str, summary: str) -> tuple[list[str], int]:
    text = f" {title} {summary} ".lower()
    found = [t for t, words in TOPICS.items() if any(w in text for w in words)]
    score = len(found) + (2 if "gold" in found else 0)
    return found, score

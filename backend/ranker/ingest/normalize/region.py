"""Remote-eligibility rules (NORM-03, D-06/D-08).

Pure rules only; the LLM fallback for ``unknown`` lives in the enrichment task (plan 02-12).
Phrases are matched as whole words with literal alternations (no nested quantifiers), and
descriptions are scanned over the first 3,000 and last 1,000 characters only.
"""

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict

from ranker.config_loader import load_config
from ranker.ingest.normalize.location import indian_city_names

RemoteEligibility = Literal[
    "worldwide", "india", "apac", "us_only", "eu_only", "other_region", "unknown"
]
RegionSource = Literal["hint", "title", "description", "location", "none"]

_HEAD_CHARS = 3000
_TAIL_CHARS = 1000
# Too ambiguous in lower case or in an all-caps title ("JOIN US").
_TITLE_CODES = {"US": "us", "EU": "eu", "AMER": "other", "Americas": "other"}
_TITLE_CODE = re.compile(rf"(?<!\w)(?:{'|'.join(_TITLE_CODES)})(?![\w+])")
_OPEN_TO_INDIA = {"worldwide", "india", "apac"}
_ALL_ASIA = re.compile(r"\b(?:apac|asia)\b", re.IGNORECASE)


class TokenPhrases(BaseModel):
    model_config = ConfigDict(frozen=True)
    phrases: list[str]
    hint_only: list[str] = []


class RegionsConfig(BaseModel):
    model_config = ConfigDict(frozen=True)
    tokens: dict[str, TokenPhrases]


class RegionResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    remote_eligibility: RemoteEligibility
    remote_regions: list[str]
    source: RegionSource


@dataclass(frozen=True)
class _Matchers:
    cfg: RegionsConfig
    description: dict[str, re.Pattern[str]]
    hint: dict[str, re.Pattern[str]]


_cache: _Matchers | None = None


def _compile(phrases: list[str]) -> re.Pattern[str]:
    ordered = sorted({p.lower() for p in phrases}, key=len, reverse=True)
    body = "|".join(re.escape(p) for p in ordered)
    return re.compile(r"(?<!\w)(?:" + body + r")(?![\w+])")


def _matchers() -> _Matchers:
    global _cache
    cfg = load_config("regions.yaml", RegionsConfig)
    if _cache is not None and _cache.cfg is cfg:
        return _cache
    description: dict[str, re.Pattern[str]] = {}
    hint: dict[str, re.Pattern[str]] = {}
    for name, spec in cfg.tokens.items():
        base = list(spec.phrases)
        if name == "india":
            base += indian_city_names()
        description[name] = _compile(base)
        hint[name] = _compile(base + spec.hint_only)
    _cache = _Matchers(cfg, description, hint)
    return _cache


def _tokens(text: str, patterns: dict[str, re.Pattern[str]]) -> set[str]:
    lowered = text.lower()
    return {token for token, pattern in patterns.items() if pattern.search(lowered)}


def named_regions(title: str, location: str | None) -> tuple[set[str], RegionSource]:
    """Region tokens that a remote job's title names, else those of its location.

    One Asian country is not all of Asia, so here it counts as ``other``, not as ``apac``.
    """
    m = _matchers()
    title = title[:300]
    in_title = _tokens(title, m.description)
    if not title.isupper():
        in_title |= {_TITLE_CODES[code] for code in _TITLE_CODE.findall(title)}
    in_location = _tokens((location or "")[:300], m.hint)
    choices: tuple[tuple[set[str], str, RegionSource], ...] = (
        (in_title, title, "title"),
        (in_location, location or "", "location"),
    )
    for tokens, text, source in choices:
        if "apac" in tokens and not _ALL_ASIA.search(text):
            tokens = (tokens - {"apac"}) | {"other"}
        if tokens:
            return tokens, source
    return set(), "none"


def _description_window(description: str) -> str:
    if len(description) <= _HEAD_CHARS + _TAIL_CHARS:
        return description
    return description[:_HEAD_CHARS] + "\n" + description[-_TAIL_CHARS:]


def _eligibility(tokens: set[str]) -> RemoteEligibility:
    if "worldwide" in tokens:
        return "worldwide"
    if "india" in tokens:
        return "india"
    if "apac" in tokens:
        return "apac"
    if tokens == {"us"}:
        return "us_only"
    if tokens == {"eu"}:
        return "eu_only"
    if tokens:
        return "other_region"
    return "unknown"


def _result(tokens: set[str], source: RegionSource) -> RegionResult:
    return RegionResult(
        remote_eligibility=_eligibility(tokens),
        remote_regions=sorted(tokens),
        source=source,
    )


def detect_remote_eligibility(
    *,
    region_hint: str | None,
    description: str | None,
    country_code: str | None,
    remote_type: str,
    title: str = "",
    location_text: str | None = None,
    hint_only: bool = False,
) -> RegionResult:
    """Order: region hint, then (non-remote with a known country) the location, then the
    title and location text of a remote job, then the description window, else unknown.
    A description often names every office of the company, so what the job's own fields say is
    more reliable and is checked first. The description still wins when it names the same
    regions and more, without opening the job to India ("North America and Europe").

    With ``hint_only`` the description is not searched, and a hint that names no known region
    is still a limit ("UTC-3 to UTC+3")."""
    m = _matchers()
    if region_hint:
        tokens = _tokens(region_hint, m.hint)
        if tokens:
            return _result(tokens, "hint")
    if remote_type != "remote" and country_code:
        return _result({"india"} if country_code == "IN" else {"other"}, "location")
    own, source = set[str](), "none"
    if remote_type == "remote":
        own, source = named_regions(title, location_text)
    if hint_only and not own:
        return _result({"other"} if region_hint else set(), "hint" if region_hint else "none")
    described = set[str]()
    if description and not hint_only:
        described = _tokens(_description_window(description), m.description)
    if own and not (own <= described and not described & _OPEN_TO_INDIA):
        return _result(own, source)
    if described:
        return _result(described, "description")
    return _result(set(), "none")

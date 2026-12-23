"""Deterministic checks that the user asked for a write (T-05-05-02).

Only the latest user message is ever passed in: never tool results, notes or summaries, so
text in a job posting cannot make a write look requested. Both checks refuse when unsure.
"""

import re
from collections.abc import Sequence

from ranker.ingest.normalize.location import normalize_location
from ranker.ingest.skills import default_matcher
from ranker.search.parse import parse_rules
from ranker.services.memory import PreferenceEffect

_CLAUSE = re.compile(r"[.!?;,\n]+(?=\s|$)|\bbut\b")
_NEGATION = re.compile(r"\b(?:no|not|never|stop|without|cannot|avoid|dont|rather than)\b|n't\b")
_SAVE = re.compile(
    r"(?<!\bmy )(?<!\bthe )(?<!\ba )\b(?:save|bookmark|shortlist)\b(?!\s+(?:money|time)\b)"
    r"|\bkeep\s+(?:(?:this|that|it)\b(?!\s+(?:short|brief|simple|in mind))|job\b|#?\d"
    r"|the\s+(?:\w+\s+){0,3}?(?:one|job|role|posting)\b)"
    r"|\badd\b.{0,40}?\bto\s+(?:my\s+|the\s+)?(?:shortlist|saved|bookmarks)\b"
)
_REMEMBER = re.compile(
    r"\b(?:remember|store|record)\b"
    r"|\b(?:save|update|change)\s+(?:(?:this|that|it|my|the|any|these)\s+)?"
    r"(?:preferences?|settings?|profile)\b"
)
_WORDING: dict[str, dict[str, tuple[str, ...]]] = {
    "remote_types": {
        "remote": ("remote", "remotely", "wfh", "work from home"),
        "hybrid": ("hybrid",),
        "onsite": ("onsite", "on-site", "on site", "office", "in person"),
    },
    "employment_types": {
        "full_time": ("full time", "full-time", "fulltime", "permanent"),
        "part_time": ("part time", "part-time", "parttime"),
        "contract": ("contract", "contractual", "freelance", "freelancing"),
        "internship": ("intern", "interns", "internship", "internships"),
    },
    "seniority": {
        "intern": ("intern", "interns", "internship", "internships", "trainee"),
        "junior": ("junior", "jr", "fresher", "freshers", "entry level", "entry-level", "graduate"),
        "mid": ("mid", "mid-level", "mid level", "intermediate"),
        "senior": ("senior", "sr"),
        "lead": ("lead", "staff", "principal"),
    },
    "avoid_company_stages": {
        "early": ("early", "seed", "startup", "startups"),
        "growth": ("growth", "series"),
        "late": ("late",),
        "public": ("public", "listed"),
    },
}
# Words too common to show that the user named a particular role, industry or company.
_GENERIC = frozenset(
    "engineer engineering developer development role roles job jobs company companies "
    "software senior junior the and inc ltd".split()
)
_AMOUNT = re.compile(r"(\d+(?:\.\d+)?)\s*(lpa\b|lakhs?\b|lacs?\b|crores?\b|cr\b|l\b|k\b)?")
_UNITS = {
    **dict.fromkeys(("lpa", "lakh", "lakhs", "lac", "lacs", "l"), 1e5),
    **dict.fromkeys(("cr", "crore", "crores"), 1e7),
    "k": 1e3,
}
_MONTHLY = re.compile(r"\bmonth(?:ly)?\b|/\s*mo\b|\bpm\b")


def _plain(said: str) -> str:
    return " ".join(said.casefold().replace("\u2019", "'").split(" "))


def _asked(said: str, wanted: re.Pattern[str]) -> tuple[bool, bool]:
    """Whether ``wanted`` appears (asked for, refused), judged clause by clause."""
    asked = refused = False
    for clause in _CLAUSE.split(_plain(said)):
        found = wanted.search(clause)
        if found is None:
            continue
        if _NEGATION.search(clause[: found.start()]):
            refused = True
        else:
            asked = True
    return asked, refused


def save_intent(said: str) -> bool:
    """True when the message asks to save or bookmark something."""
    return _asked(said, _SAVE)[0]


def _has(said: str, phrase: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", said) is not None


def _salary_stated(said: str, value: int) -> bool:
    plain = said.replace(",", "")
    months = (1, 12) if _MONTHLY.search(plain) else (1,)
    for number, unit in _AMOUNT.findall(plain):
        amount = float(number)
        # A bare small number is lakhs ("at least 10"); a large one is rupees.
        scales = (_UNITS[unit],) if unit else (1, 1e5) if amount < 200 else (1,)
        if any(abs(amount * s * m - value) <= value * 0.01 for s in scales for m in months):
            return True
    return False


def stated_effects(effects: Sequence[PreferenceEffect], said: str) -> list[PreferenceEffect]:
    """The effects whose value the message itself mentions; none if told not to remember."""
    if _asked(said, _REMEMBER)[1]:
        return []
    plain = _plain(said)
    parsed = parse_rules(said)
    cities = {c.casefold() for c in parsed.filters.cities}
    skills = set(parsed.skills)

    def stated(effect: PreferenceEffect) -> bool:
        if isinstance(effect.value, int):
            return effect.value > 0 and _salary_stated(plain, effect.value)
        value = effect.value.casefold().strip()
        if not value:
            return False
        if wording := _WORDING.get(effect.field):
            return any(_has(plain, word) for word in wording.get(value, ()))
        if _has(plain, value):
            return True
        if effect.field == "cities":
            return (normalize_location(value).city or value).casefold() in cities
        if effect.field == "must_have_skills":
            named = set(default_matcher().extract_query(value))
            return bool(named) and named <= skills
        return any(
            len(word) >= 3 and word not in _GENERIC and _has(plain, word)
            for word in re.findall(r"[\w+#.-]+", value)
        )

    return [e for e in effects if stated(e)]

"""Deterministic checks that the user asked for a write (T-05-05-02).

Only the latest user message is ever passed in: never tool results, notes or summaries, so
text in a job posting cannot make a write look requested. Model arguments are accepted only
where the message itself says the same thing, with the same polarity, about the same job.
Both checks refuse when unsure: a refusal costs one follow-up message, a wrong write alters
the user's profile.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache

from ranker.agent.schemas import UpdateProfileArgs
from ranker.config_loader import load_config
from ranker.ingest.normalize.location import CitiesConfig, normalize_location
from ranker.ingest.skills import SkillEntry, SkillsConfig, default_matcher
from ranker.services.memory import PreferenceEffect, valid_value

# ---- shared ----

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
    r"|\b(?:save|update|change|add|put)\b.{0,25}?\b(?:preferences?|settings?|profile|memory)\b"
)


# Text about someone else, a posting or the past, up to where the user speaks for themselves.
_SELF = (
    r"(?:,|\b(?:and|so|but|because))\s+(?:now|please|i|i'm|im|i'd|i've|we"
    r"|save|bookmark|shortlist|keep|find|search|show)\b|\bnow\b"
)
_NOT_THE_USER = re.compile(
    r"(?:(?<!to )(?<!with )(?<!near )\b(?:my|our)\s+(?:\w+\s+)?(?:friend|roommate|flatmate"
    r"|manager|boss|brother|sister|mom|mum|mother|dad|father|wife|husband|partner|cousin"
    r"|colleague|coworker|parent|uncle|aunt|teacher|mentor|recruiter|girlfriend|boyfriend"
    r"|son|daughter)s?\b"
    r"|\b(?:he|she)\b"
    r"|\b(?:the|this|that|their)\s+(?:\w+\s+)?(?:posting|post|job|listing|description|ad"
    r"|company|recruiter|role)\s+(?:\w+\s+)?(?:says?|said|mentions?|asks?|states?|lists?"
    r"|requires?)\b"
    r"|(?<!'m )(?<!am )(?<!get )\bused to\b|\b(?:previously|formerly)\b"
    r"|\bi was\b(?!\s+(?:looking|hoping|wondering|thinking|searching|trying)\b))"
    rf"(?:[^.!?;\n]|\.(?=\S))*?(?={_SELF}|[!?;\n]|\.(?:\s|$)|$)"
)


def _plain(said: str) -> str:
    return said.casefold().replace("\u2019", "'")


def _own_words(text: str) -> str:
    """The text without what it reports about other people, postings or the user's past."""
    return _NOT_THE_USER.sub(" ", text)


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


def _find(text: str, phrase: str) -> re.Match[str] | None:
    return re.search(rf"(?<![\w+#]){re.escape(phrase)}(?![\w+#])", text)


# ---- preferences ----

_REWRITES = (
    (re.compile(r"\b(?:anything|anyone|anywhere|everything|all) but\b"), "not"),
    (re.compile(r"\bnothing but\b"), "only"),
    (re.compile(r"\b(?:other than|apart from|instead of|rather than)\b"), "not"),
    (re.compile(r"(?<=\d),(?=\d)"), ""),
    (re.compile(r"\b(?:don't|dont|do not) mind\b"), "am fine with"),
)
_SENTENCE_END = re.compile(r"((?:[!?;\n]|\.(?=\s|$))+)")
_CONTRAST = re.compile(r"\b(?:but|however|although|though)\b")
_POLITE_REQUEST = re.compile(
    r"^(?:(?:hi|hello|hey)\W+)?(?:can|could|would|will) (?:you )?(?:please )?"
    r"(?:find|search|get|show|give)\b"
)
_QUESTION = re.compile(
    r"^(?:is|are|am i|was|were|does|did|do(?! not)|what|which|who|whom|why|how|when|where"
    r"|can|could|would|will|has (?:it|the)|have you|should|any)\b"
)
_ABOUT = re.compile(
    r"^(?:please )?(?:tell|explain|describe|compare|summari[sz]e|define)\b"
    r"|\bdetails?\b|\bmore about\b"
)
# A statement of wants. A bare name or a remark about one is not a preference.
_WANT = re.compile(
    r"\b(?:want|wanna|need|prefer\w*|like|love|enjoy|looking|seeking|show|find|search"
    r"|interested|roles?|jobs?|openings?|positions?|work\w*|only|least|minimum|min|lpa"
    r"|lakhs?|lacs?|crores?|salary|i am|i'm|im|live|based|switch\w*|move|relocat\w*"
    r"|fine|ok|okay|wfh|under|below|expect\w*)\b"
)
_NEGATORS = frozenset(
    "no not never without except excluding exclude avoid avoiding hate hates dislike skip "
    "block cannot cant dont nor neither stop nothing".split()
)
_AFFIRMERS = frozenset(
    "want wants like likes love prefer prefers show find search looking need give get "
    "interested only enjoy seeking least minimum min above over".split()
)
_SUBJECTS = frozenset(("i", "i'm", "im", "my", "we"))
_TRAILING = r"^\s*(?:(?:companies|company|roles?|jobs?|industry|stuff|work)\s+)?(?:(?:is|are)\s+)?"
_DENIED_AFTER = re.compile(_TRAILING + r"(?:not\b|a no\b|out\b|off\b|no go\b|no thanks\b)")
_ALLOWED_AFTER = re.compile(_TRAILING + r"(?:fine|ok|okay|good|welcome)\b")
_NEGATIVE_FIELDS = frozenset(("exclude_industries", "disliked_companies", "avoid_company_stages"))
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
# Role words a value may add without the user having typed them.
_GENERIC = frozenset(
    "engineer engineers engineering developer developers development software role roles "
    "job jobs position positions".split()
)
# In "10-15 lakhs" the unit belongs to the lower figure; the upper one is not a floor.
_AMOUNT = re.compile(
    r"(\d+(?:\.\d+)?)(?:\s*(?:-|to)\s*\d+(?:\.\d+)?)?"
    r"\s*(lpa\b|lakhs?\b|lacs?\b|crores?\b|cr\b|l\b|k\b)?"
)
# What marks a number without a unit as pay, rather than a count, an id or years.
_PAY_CUE = re.compile(
    r"(?:\b(?:at ?least|minimum|min|above|over|salary|ctc|package|pay|paying|under|below"
    r"|less than|up ?to|max(?:imum)?|at most|rs|inr)\b|₹)\W{0,3}(?:(?:of|is)\s+)?$"
)
_RUPEES = 100_000  # a figure this large can only be rupees
_CEILING = re.compile(
    r"\b(?:under|below|less than|up ?to|max(?:imum)?|at most)\W{0,3}(?:(?:rs|inr)\.?\s*)?$"
)
_UNITS = {
    **dict.fromkeys(("lpa", "lakh", "lakhs", "lac", "lacs", "l"), 1e5),
    **dict.fromkeys(("cr", "crore", "crores"), 1e7),
    "k": 1e3,
}
_MONTHLY_AFTER = re.compile(
    r"^\s*(?:/-\s*)?(?:rs|inr|rupees)?\s*(?:(?:a|per|each|every|/)\s*month\b|/\s*mo\b|monthly\b|pm\b)"
)
_SEGMENT = re.compile(r",(?=\s)|\b(?:and|but|so)\b")
# What the user is paid today is not what they ask for.
_CURRENT_PAY = re.compile(
    r"\b(?:current(?:ly)?|present(?:ly)?|existing|previous|last)\b"
    r"|(?<!to )\b(?:earn(?:ing)?|making|drawing|get(?:ting)? paid)\b"
    r"|\bmy (?:ctc|salary|package|pay|stipend) (?:is|was)\b"
)
_AIM = re.compile(
    r"\b(?:expect\w*|want|need|looking|at ?least|min(?:imum)?|above|over|more than)\b"
)


@cache
def _city_aliases() -> dict[str, tuple[str, ...]]:
    """Every known spelling of a city, to all the spellings of that city."""
    out: dict[str, tuple[str, ...]] = {}
    for entry in load_config("cities.yaml", CitiesConfig).cities:
        names = tuple(n.casefold() for n in (entry.canonical, *entry.aliases))
        out.update(dict.fromkeys(names, names))
    return out


@cache
def _skill_aliases() -> dict[str, SkillEntry]:
    out: dict[str, SkillEntry] = {}
    for entry in load_config("skills.yaml", SkillsConfig).skills:
        for name in (entry.canonical, *entry.aliases, *entry.strong_aliases):
            out[name.casefold()] = entry
    return out


def _skill_names(value: str, clause: str, said: str) -> tuple[str, ...] | None:
    """Spellings that may stand for a known skill, or None to match the words as typed."""
    entry = _skill_aliases().get(value)
    if entry is None:
        return None
    names = tuple(n.casefold() for n in (entry.canonical, *entry.aliases, *entry.strong_aliases))
    if not entry.ambiguous:
        return names
    # "go" and "r" are ordinary words: need a distinctive spelling or skill context.
    strong = tuple(n.casefold() for n in entry.strong_aliases)
    if any(_find(clause, n) for n in strong) or entry.canonical in default_matcher().extract(said):
        return names
    return strong


def _mentions(effect_field: str, value: str, clause: str, said: str) -> list[tuple[int, int]]:
    """Where the clause says ``value``: every significant word, or a known alias of it."""
    names: tuple[str, ...] | None = None
    if wording := _WORDING.get(effect_field):
        names = wording.get(value, ())
    elif effect_field == "cities":
        names = _city_aliases().get(value)
    elif effect_field == "must_have_skills":
        names = _skill_names(value, clause, said)
    if names is not None:
        for name in names:
            if found_name := _find(clause, name):
                return [found_name.span()]
        return []
    words = [w.strip(".") or w for w in re.findall(r"[^\s/&'()\-]+", value)]
    significant = [w for w in words if w not in _GENERIC] or words
    found = [_find(clause, w) for w in significant]
    return [m.span() for m in found if m is not None] if all(found) else []


def _negated(clause: str, start: int, end: int) -> bool:
    """The nearest cue before the words, or a remark right after them, rejects them."""
    after = clause[end:].split(",")[0]
    before = clause[:start]
    if re.match(r"\s+only\b", after):  # "no onsite, remote only"
        before = before.rsplit(",", 1)[-1]
    if _DENIED_AFTER.search(after):
        return True
    if _ALLOWED_AFTER.search(after):
        return False
    negated = False
    recent: list[str] = []  # words since the last comma
    for word in re.findall(r"[\w']+|,", before):
        if word == ",":
            recent = []
            continue
        if word in _NEGATORS or word.endswith("n't"):
            negated = True
        elif word in _AFFIRMERS:
            negated = any(t in _NEGATORS or t.endswith("n't") for t in recent[-3:])
        elif word in _SUBJECTS:
            negated = False
        recent.append(word)
    return negated


def _salary_verdicts(value: int, clause: str) -> list[bool]:
    """One entry per amount in the clause equal to ``value``: is it stated as a floor?"""
    out: list[bool] = []
    for found in _AMOUNT.finditer(clause):
        amount, unit = float(found[1]), found[2]
        segment = _SEGMENT.split(clause[: found.start()])[-1]
        before = segment[-45:]
        if not unit and amount < _RUPEES and not _PAY_CUE.search(before):
            continue
        # A bare small number is lakhs ("at least 10"); a large one is rupees.
        scales = (_UNITS[unit],) if unit else (1, 1e5) if amount < 200 else (1,)
        monthly = unit != "lpa" and (
            _MONTHLY_AFTER.search(clause[found.end() :]) or re.search(r"\bmonthly\b", segment)
        )
        year = 12 if monthly else 1
        if not any(abs(amount * s * year - value) <= value * 0.01 for s in scales):
            continue
        current = _CURRENT_PAY.search(segment)
        if current and not _AIM.search(segment[current.end() :]):
            out.append(False)
            continue
        if ceiling := _CEILING.search(before):
            # "nothing under 10" is a floor; "under 10" is not.
            out.append(
                bool(re.search(r"\b(?:no|not|nothing|never)\b|n't\b", before[: ceiling.end()]))
            )
        else:
            out.append(not _negated(clause, found.start(), found.end()))
    return out


def _statements(said: str) -> list[tuple[str, bool]]:
    """(clause, its sentence states a want), leaving out questions and requests for facts."""
    text = _plain(said)
    for pattern, replacement in _REWRITES:
        text = pattern.sub(replacement, text)
    text = _own_words(text)
    parts = [*_SENTENCE_END.split(text), ""]
    out: list[tuple[str, bool]] = []
    for sentence, end in zip(parts[::2], parts[1::2], strict=False):
        sentence = sentence.strip()
        if not sentence:
            continue
        polite = _POLITE_REQUEST.search(sentence)
        if not polite and ("?" in end or _QUESTION.search(sentence) or _ABOUT.search(sentence)):
            continue
        wants = bool(_WANT.search(sentence))
        out.extend((clause, wants) for clause in _CONTRAST.split(sentence))
    return out


# "should I save it?" asks for advice; "can you save it?" is a request.
_ADVICE = re.compile(
    r"^\s*(?:did|have|has|was|were|is|are|does|which|why|how|when|where|who)\b"
    r"|\b(?:should|shall|whether|worth)\b|\bif (?:i|we|you)\b"
)
_POLITE = re.compile(r"\b(?:can|could|would|will) you\b|\bplease\b")


_RETRACTED = re.compile(
    r"\b(?:never ?mind|scratch that|(?:cancel|forget|undo) (?:it|that)|on second thoughts?)\b"
    r"|\b(?:don't|do not)(?:\s+save (?:it|that|them))?\s*(?=$|[.!?,;\n])"
)


def _save_text(said: str) -> str:
    return _own_words(_plain(said)).replace("all but", "all except")


def _save_requests(text: str) -> list[tuple[int, int]]:
    """(start of the save verb, end of its clause) for every request that still stands."""
    taken_back = max((m.start() for m in _RETRACTED.finditer(text)), default=-1)
    out: list[tuple[int, int]] = []
    start = 0
    for end in [*_CLAUSE.finditer(text), None]:
        stop = end.start() if end else len(text)
        clause, ending = text[start:stop], end[0] if end else ""
        verb = _SAVE.search(clause)
        if verb is not None:
            before = clause[: verb.start()]
            asking = "?" in ending and not _POLITE.search(clause)
            if stop > taken_back and not (
                asking or _NEGATION.search(before) or _ADVICE.search(before)
            ):
                out.append((start + verb.start(), stop))
        start = end.end() if end else stop
    return out


def save_intent(said: str) -> bool:
    """True when the message asks to save or bookmark something."""
    return bool(_save_requests(_save_text(said)))


def stated_effects(effects: Sequence[PreferenceEffect], said: str) -> list[PreferenceEffect]:
    """The effects the message itself states, with the right polarity."""
    if _asked(said, _REMEMBER)[1]:
        return []
    statements = _statements(said)

    def stated(effect: PreferenceEffect) -> bool:
        verdicts: list[bool] = []
        if isinstance(effect.value, int):
            if effect.value <= 0:
                return False
            for clause, wants in statements:
                verdicts.extend(v and wants for v in _salary_verdicts(effect.value, clause))
            return bool(verdicts) and all(verdicts)
        if not valid_value(effect.value):
            return False
        value = " ".join(_plain(effect.value).split())
        negative = effect.field in _NEGATIVE_FIELDS
        for clause, wants in statements:
            spans = _mentions(effect.field, value, clause, said)
            if not spans:
                continue
            rejected = [_negated(clause, *span) for span in spans]
            verdicts.append(all(rejected) if negative else wants and not any(rejected))
        return bool(verdicts) and all(verdicts)

    return [e for e in effects if stated(e)]


# ---- which job to save ----


@dataclass(frozen=True)
class SaveScope:
    """The jobs the message points at, and how many of them may be saved."""

    ids: frozenset[int]
    limit: int


_NOTHING = SaveScope(frozenset(), 0)
_ORDINALS = {
    word: number
    for number, word in enumerate(
        "first second third fourth fifth sixth seventh eighth ninth tenth".split(), 1
    )
}
_ORDINAL = re.compile(rf"\b(?:({'|'.join(_ORDINALS)})|(\d+)(?:st|nd|rd|th))\b")
_JOB_ID = re.compile(r"\b(?:job|id)\s*(?:id\s*)?#?\s*(\d+)\b")
_NUMBERED = re.compile(r"(?:#|\bnumber\s+)(\d+)\b")
_PLURAL = re.compile(r"\b(?:all|both|these|those|them|every)\b")
_EXCEPTION = re.compile(r"\b(?:except|excluding|without|not|other than|apart from)\b")
# The same after the save clause, where a bare "not" may belong to another request.
_LATER_EXCEPTION = re.compile(
    r"\b(?:except|excluding|other than|apart from|leave out|skip)\b"
    r"|^\W*(?:(?:and|but|just)\W+)?(?:not|without)\b"
    rf"|\b(?:not|don'?t|without)\b[^.!?;,\n]*\b(?:{'|'.join(_ORDINALS)}|\d+(?:st|nd|rd|th)|last|one)\b"
)
_LOOKUP = re.compile(r"\b(?:find|search|look for|show|get)\b")
_NEW_JOBS = re.compile(r"\b(?:find|search|look for|jobs|roles|openings|positions)\b")
_NUMBERS = {
    word: number
    for number, word in enumerate("two three four five six seven eight nine ten".split(), 2)
}
_COUNT = re.compile(rf"\b(?:first|top|best)\s+({'|'.join(_NUMBERS)}|\d{{1,2}})\b")
_ANY_OF_THESE = re.compile(r"\b(?:best|top|one|match|result)\b")
# Words that say nothing about which job is meant.
_FILLER = frozenset(
    "save bookmark shortlist keep add saved bookmarks list the a an one ones job jobs role "
    "roles posting position it this that these those them all both every of and or at in from "
    "with to for me my please also too as well now later thanks thank you can could would "
    "will best top last number id match result results".split()
)


def _words(text: str) -> set[str]:
    return {w.strip(".") for w in re.findall(r"[\w+#.]+", text)} - {""}


def save_scope(said: str, shown: Sequence[tuple[int, str]], found: Sequence[int]) -> SaveScope:
    """Resolve "save ..." to job IDs.

    ``shown`` is (id, searchable text) for the last reply that had cards, in display order.
    ``found`` is this turn's search results, best first, for "find X and save the best one".
    """
    text = _save_text(said)
    shown_ids = [i for i, _ in shown]
    cards = {i: _words(_plain(about)) for i, about in shown}
    targets: set[int] = set()
    several = False
    requests = 0
    for start, stop in _save_requests(text):
        wanted = text[start:stop]
        if _EXCEPTION.search(wanted):
            return _NOTHING
        ids = [int(i) for i in _JOB_ID.findall(wanted)]
        positions: list[int] = []
        for count in _COUNT.findall(wanted):  # "the first two"
            positions.extend(range(1, (_NUMBERS.get(count) or int(count)) + 1))
        positions.extend(
            _ORDINALS.get(word) or int(digits)
            for word, digits in _ORDINAL.findall(_COUNT.sub(" ", wanted))
        )
        for number in (int(n) for n in _NUMBERED.findall(_JOB_ID.sub(" ", wanted))):
            (positions if number <= max(len(shown), len(found)) else ids).append(number)
        lookup = _LOOKUP.search(text[:start])
        plural = bool(_PLURAL.search(wanted))
        if plural and _LATER_EXCEPTION.search(text[stop:]):
            return _NOTHING  # "save all of them, except the second one"
        # "find X and save them" means the new results; "show me these and save them" does not.
        renewed = bool(lookup and _NEW_JOBS.search(text[lookup.start() : start]))
        fresh = bool(lookup and (positions or _ANY_OF_THESE.search(wanted) or (plural and renewed)))
        pool = list(found) if fresh else shown_ids
        if not positions and re.search(r"\b(?:best|top)\b", wanted):
            positions.append(1)
        if re.search(r"\blast\b", wanted):
            positions.append(len(pool))
        words = {w for w in _words(wanted) - _FILLER - set(_ORDINALS) if not w[0].isdigit()}
        known = {w for w in words if any(w in card for card in cards.values())}
        matching = {i for i, card in cards.items() if known <= card}
        if ids:
            picked = {i for i in ids if not shown or i in cards}
        elif positions:
            picked = {pool[p - 1] for p in positions if 0 < p <= len(pool)}
        elif fresh:
            # "one" of several: ask which.
            alone = len(pool) == (2 if "both" in wanted else 1)
            everything = plural and "both" not in wanted
            picked = set(pool) if alone or everything else set[int]()
        elif words - known:
            picked = set[int]()  # names something that was not shown
        elif known:
            picked = matching if plural or len(matching) == 1 else set[int]()
        elif plural:
            picked = set[int]() if "both" in wanted and len(pool) != 2 else set(pool)
        else:
            picked = set(pool) if len(pool) == 1 else set[int]()
        if known and not fresh:
            picked &= matching
        if not picked:
            continue
        requests += 1
        targets |= picked
        several |= plural or len(set(ids)) > 1 or len(set(positions)) > 1
    if not targets:
        return _NOTHING
    return SaveScope(frozenset(targets), len(targets) if several or requests > 1 else 1)


# ---- facts about the user ----

_FACT_CUE = re.compile(
    r"\b(?:i am|i'm|im|i have|i've|i know|i do|i use|i can|i live|my|experience\w*|worked"
    r"|working|skilled|proficient|fluent|background|based|located|living)\b"
)
_WISH_CUE = re.compile(
    r"\b(?:want\w*|wanna|wish|hope|hoping|look|looking|seeking|find|search\w*|show|get|give"
    r"|interested|prefer\w*|like|love|enjoy|learn|learning|studying|try|trying|move|moving"
    r"|relocat\w*|switch\w*|become|expect\w*|open to|requir\w*|needs?|aim\w*|plan\w*"
    r"|target\w*|dream)\b"
    r"|(?<!my )(?<!current )(?<!last )\b(?:jobs?|roles?|openings?|positions?|postings?)\b"
)
_NAMES_A_JOB = re.compile(r"^\s+(?:[\w+#.]+\s+){0,2}(?:jobs?|roles?|openings?|positions?|work)\b")
_ORDER = re.compile(r"^(?:please )?(?:tell|explain|describe|compare|summari[sz]e|define)\b")
# Where a sentence turns to the user: "can you build my profile, I know Python".
_THEN_I = re.compile(
    r"(?:[:,\u2014]\s*|\s-\s*|\b(?:and|but|because|since)\s+)(?=(?:i|i'm|im|i've|my)\b)"
)
_THEN_ASKS = re.compile(
    r"\b(?:can|could|would|will|do|does|should|shall|is|are|what|which|where|when|why|how)\b"
)
_NUMBER_WORDS = {"one": 1, **_NUMBERS}
_TIME_WORKED = re.compile(
    rf"(?<![\w.])(?<!\bin )(\d{{1,2}}(?:\.\d+)?|{'|'.join(_NUMBER_WORDS)})"
    r"\s*\+?\s*(and a half\s+)?(years?|yrs?|yoe|months?)\b"
    r"(?!\s*(?:old|ago|degree|course|later|from now)\b)"
)
_NO_EXPERIENCE = re.compile(
    r"\bfresher\b|\bfresh graduate\b|\bnew grad(?:uate)?\b"
    r"|\bno (?:(?:work|prior|professional|industry) )?experience\b"
)
_BARE_NUMBER = re.compile(r"\W*(\d{1,2}(?:\.\d+)?)\W*")


def _about_self(said: str) -> list[str]:
    """The parts of a message that state something, cut where the user starts a new thought."""
    parts = [*_SENTENCE_END.split(_own_words(_plain(said))), ""]
    out: list[str] = []
    for sentence, end in zip(parts[::2], parts[1::2], strict=False):
        for part in _THEN_I.split(sentence.strip()):
            if _QUESTION.search(part) or _ORDER.search(part):
                continue
            if "?" in end:
                part = _THEN_ASKS.split(part, maxsplit=1)[0]
                if not _FACT_CUE.search(part):
                    continue
            if part.strip():
                out.append(part)
    return out


def _is_wish(part: str, start: int, end: int) -> bool:
    """Whether the words are about the job wanted. The nearest cue before them decides."""
    before = part[:start]
    fact = max((m.end() for m in _FACT_CUE.finditer(before)), default=-1)
    wish = max((m.end() for m in _WISH_CUE.finditer(before)), default=-1)
    if fact == wish == -1:
        return bool(_NAMES_A_JOB.search(part[end:]))
    return wish > fact


def _fact_mentions(effect_field: str, value: str, part: str, said: str) -> list[tuple[int, int]]:
    spans = _mentions(effect_field, value, part, said)
    entry = _skill_aliases().get(value) if effect_field == "must_have_skills" else None
    if spans or entry is None or not entry.ambiguous:
        return spans
    # "Go" and "Rust" are also words: they need "I know" or a capital letter.
    for name in (entry.canonical, *entry.aliases):
        found = _find(part, name.casefold())
        if found and (_FACT_CUE.search(part[: found.start()]) or _find(said, name.capitalize())):
            return [found.span()]
    return []


def _states_fact(effect_field: str, value: str, messages: Sequence[str]) -> bool:
    """The newest message that says it is or is not true of the user decides."""
    value = " ".join(_plain(value).split())
    for said in reversed(messages):
        stated = False
        for part in _about_self(said):
            spans = _fact_mentions(effect_field, value, part, said)
            if not spans or any(_is_wish(part, *span) for span in spans):
                continue
            if any(_negated(part, *span) for span in spans):
                return False
            stated = True
        if stated:
            return True
    return False


def _years_stated(messages: Sequence[str]) -> set[float]:
    """The amounts of experience in the newest message that has any."""
    for said in reversed(messages):
        found: set[float] = set()
        if bare := _BARE_NUMBER.fullmatch(said):
            found.add(float(bare[1]))
        for part in _about_self(said):
            if _NO_EXPERIENCE.search(part):
                found.add(0.0)
            for match in _TIME_WORKED.finditer(part):
                if _is_wish(part, *match.span()):
                    continue
                amount = float(_NUMBER_WORDS.get(match[1]) or match[1])
                amount += 0.5 if match[2] else 0
                found.add(amount / 12 if match[3].startswith("month") else amount)
        if found:
            return found
    return set()


def stated_profile(patch: UpdateProfileArgs, messages: Sequence[str]) -> UpdateProfileArgs:
    """The facts in ``patch`` that the user's own messages, oldest first, state.

    "Don't save that" also covers everything said before it.
    """
    refused = [i for i, m in enumerate(messages) if _asked(m, _REMEMBER)[1]]
    messages = messages[refused[-1] + 1 :] if refused else messages

    def kept(effect_field: str, values: Sequence[str]) -> list[str]:
        clean = [" ".join(v.split()) for v in values]
        return [v for v in clean if valid_value(v) and _states_fact(effect_field, v, messages)]

    years, level, place = patch.years_experience, patch.seniority, patch.location
    if place:
        place = normalize_location(place).city or place
    amounts = _years_stated(messages) if years is not None else set[float]()
    return UpdateProfileArgs(
        skills=kept("must_have_skills", patch.skills),
        years_experience=years
        if years is not None and any(abs(years - a) < 0.1 for a in amounts)
        else None,
        seniority=level if level and _states_fact("seniority", level, messages) else None,
        primary_roles=kept("target_roles", patch.primary_roles),
        location=next(iter(kept("cities", [place])), None) if place else None,
    )


_WANTS_PROFILE = re.compile(
    r"\b(?:build|create|make|set ?up|start|fill|complete|update|write)\b[^.!?\n]{0,40}\bprofile\b"
    r"|\b(?:no|without a?|don't have a?|do not have a?) ?(?:resume|cv)\b"
)


def wants_profile(said: str) -> bool:
    """The user asks for a profile, so a few questions are welcome."""
    return bool(_WANTS_PROFILE.search(_plain(said)))

"""Content hash and dedupe key.

``content_hash`` covers SOURCE-LEVEL fields only (deviation from SPEC 7.3 step 6, which
hashes the cleaned description): a normaliser or sanitiser upgrade must not change every
hash and re-embed the whole index. ``NORMALIZER_VERSION`` forces intentional re-runs.
"""

import hashlib

from ranker.ingest.sources.base import RawJob

_SEP = "\x1f"
# One spelling per level word. The words stay in the title part: Staff and Principal share the
# seniority value "lead", and a level such as "IV" may give no seniority value at all.
_SAME_WORD = {
    "sr": "senior", "jr": "junior", "internship": "intern",
    "i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5",
}  # fmt: skip
# Names that only punctuation tells apart.
_LANGUAGES = (("c++", " cpp "), ("c#", " csharp "), ("f#", " fsharp "))


def content_hash(raw: RawJob) -> str:
    parts = [
        raw.title,
        raw.company_name,
        raw.description_raw,
        raw.location_text or "",
        raw.salary_text or "",
        "" if raw.salary_min is None else repr(raw.salary_min),
        "" if raw.salary_max is None else repr(raw.salary_max),
    ]
    return hashlib.sha256(_SEP.join(parts).encode("utf-8")).hexdigest()


def title_key(title: str) -> str:
    lowered = title[:300].lower()
    for name, word in _LANGUAGES:
        lowered = lowered.replace(name, word)
    tokens = "".join(ch if ch.isalnum() else " " for ch in lowered).split()
    return " ".join(_SAME_WORD.get(t, t) for t in tokens)


def place_key(city: str | None, remote_type: str, remote_eligibility: str) -> str:
    """The city, else the work mode; a remote job also carries who may apply.

    "Remote - US" and "Remote - India" are different jobs to an applicant.
    """
    if city:
        return city.lower()
    return f"remote:{remote_eligibility}" if remote_type == "remote" else remote_type


def dedupe_key(company_normalized: str, title: str, seniority: str, place: str) -> str:
    """``place`` comes from :func:`place_key`. The seniority value keeps levels apart."""
    raw = "|".join([company_normalized, title_key(title), seniority, place.lower()])
    return hashlib.sha1(raw.encode("utf-8"), usedforsecurity=False).hexdigest()

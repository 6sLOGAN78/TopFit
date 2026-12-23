import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ranker.agent.audit import NEUTRAL_FALLBACK, audit_reply, decide, fallback_text, needs_repair
from ranker.agent.grounding import MARKER_RE, FilterResult, MarkerFilter

REPLY = (
    "Try [[job:3]] first. Skip [[job:999]] ok. See [docs](http://evil.com/x) and "
    'https://phish.example/a or <a href="http://x">click</a> end [[job:4'
)


def run(chunks, allowed=frozenset({3})):
    f = MarkerFilter(allowed)
    out = "".join(f.feed(c) for c in chunks)
    res = f.close()
    return out, res


def full(chunks):
    out, res = run(chunks)
    return res.text, res, out


def test_filter_split_invariance_and_safety():
    base, res, _ = full([REPLY])
    assert "[[job:3]]" in base
    for bad in ("999", "http", "<a", "[[job:4", "evil"):
        assert bad not in base
    assert "docs" in base and "click" in base
    assert res.emitted_ids == [3] and res.blocked_ids == [999]
    outs = set()
    for i in range(len(REPLY) + 1):
        t, _, streamed = full([REPLY[:i], REPLY[i:]])
        assert t.startswith(streamed)
        outs.add(t)
    assert outs == {base}
    t, _, _ = full(list(REPLY))
    assert t == base


def test_filter_streamed_text_matches_final_text():
    f = MarkerFilter(frozenset({3}))
    streamed = "".join(f.feed(c) for c in REPLY)
    res = f.close()
    assert res.text.startswith(streamed)


def test_filter_pending_cap_drops_open_marker():
    f = MarkerFilter(frozenset())
    f.feed("[[" + "x" * 38)
    final = f.close().text
    assert "[[" not in final and final == "x" * 38


def test_filter_allow_grows_mid_stream():
    f = MarkerFilter(frozenset())
    f.allow([7])
    f.feed("a [[job:7]] b")
    assert f.close().emitted_ids == [7]


def test_audit_counts_blocked_separately():
    _, res, _ = full([REPLY])
    a = audit_reply(REPLY, res, frozenset({3}), repairs_used=0)
    assert len(a.attempted_ids) == 2
    assert a.blocked_ids == [999]
    assert a.delivered_violations == 0
    assert needs_repair(a)


def test_decide_repair_then_strip():
    _, res, _ = full([REPLY])
    a0 = audit_reply(REPLY, res, frozenset({3}), 0)
    a1 = audit_reply(REPLY, res, frozenset({3}), 1)
    assert decide(a0) == "repair"
    assert decide(a1) == "strip"
    assert not needs_repair(a1)


def test_all_blocked_fallback():
    raw = "see [[job:5]]"
    f = MarkerFilter(frozenset())
    f.feed(raw)
    res = f.close()
    a = audit_reply(raw, res, frozenset(), 1)
    assert fallback_text(a) == NEUTRAL_FALLBACK


@pytest.mark.parametrize(
    "hostile",
    [
        "[<b>[job:999]]",
        "[<b></b>[job:999]]",
        "[[x](u)[job:999]]",
        "[[[job:999]](u)[job:999]]",
        "[http://a.example [<i>[job:999]]",
    ],
)
def test_stripping_cannot_assemble_an_unverified_marker(hostile: str) -> None:
    for size in (1, 3, len(hostile)):
        flt = MarkerFilter({1})
        out = "".join(flt.feed(hostile[i : i + size]) for i in range(0, len(hostile), size))
        out += flt.close().text[len(out) :]
        assert not MARKER_RE.search(out), out


LONG = "a" * 40


@pytest.mark.parametrize(
    "attack",
    [
        "<[[script>alert(1)",
        "<[[job:999]]script>",
        "<[x](y)script>",
        "h[[ttp://evil.com",
        "htt<b>ps://evil.com",
        "http[[job:999]]://evil.com",
        "[h](u)ttps://evil.com",
        "[<x>[job:999]]",
        "[[[job:999]][job:999]]",
        "[<x>[job:3]]",
        f"[{LONG}](//evil.com/x)",
        f"[{LONG}](javascript:alert(1))",
        f"[{LONG}]<b>(//evil.com)",
        f"[{LONG}](a)(//evil.com)",
        "[[job:3]](//evil.com)",
        "[ref]: //evil.com",
    ],
)
def test_filter_removal_cannot_build_new_markup(attack: str) -> None:
    whole, res, _ = full([attack])
    for bad in (r"<[a-zA-Z/!]", r"(?i)https?://", r"\](\(|:)", r"\[\[job:(?!3\]\])"):
        assert not re.search(bad, whole), (bad, whole)
    assert audit_reply(attack, res, frozenset({3}), 0).delivered_violations == 0
    assert full(list(attack))[0] == whole
    for i in range(len(attack) + 1):
        assert full([attack[:i], attack[i:]])[0] == whole


@settings(max_examples=400, deadline=None)
@given(
    st.lists(
        st.sampled_from(
            [
                *"[]()<>3hsx :/!",
                "[[",
                "]]",
                "job:",
                "999",
                "http",
                "ttp",
                "://",
                "//",
                "script",
                LONG,
            ]
        ),
        max_size=14,
    )
)
def test_filter_output_is_safe_for_any_input(parts: list[str]) -> None:
    raw = "".join(parts)
    whole, _, streamed = full([raw])
    assert not re.search(r"<[a-zA-Z/!]|(?i:https?://)|\]\(", whole), whole
    assert {int(m) for m in re.findall(r"\[\[job:(\d+)\]\]", whole)} <= {3}
    assert whole.startswith(streamed)
    assert full(parts)[0] == whole == full(list(raw))[0]


def test_filter_keeps_normal_prose_unchanged() -> None:
    text = "[[job:3]]: strong match (a[0] < 3, see [note]). The [[job:3]]'s pay, ok?"
    assert full([text])[0] == text


def test_audit_scans_delivered_text() -> None:
    res = FilterResult(text="see [[job:999]]")
    assert audit_reply("", res, frozenset({3}), 0).delivered_violations == 1

"""Incremental ``[[job:ID]]`` marker filter for streamed model text (AGENT-03, AGENT-05).

The filter is a character-level state machine, so its output cannot depend on
how the stream was chunked. Only markers whose ID appears in the allowed set
(IDs seen in this conversation's tool results) pass through. URLs, markdown
links (the link text is kept) and HTML tags are stripped, and unfinished
markers are dropped. The pending buffer is capped at ``MAX_PENDING`` chars.

Removing text can bring its neighbours together (``<[[script>`` -> ``<script>``),
so ``_emit`` puts a space wherever something was removed between two characters
that could join into new markup.
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field

MAX_PENDING = 32
_TAG_SKIP_CAP = 256
_PAREN_SKIP_CAP = 2048
_URL_PREFIXES = ("http://", "https://")

MARKER_RE = re.compile(r"\[\[job:(\d{1,9})\]\]")
_MARKER_PREFIX_RE = re.compile(r"\[(?:\[(?:j(?:o(?:b(?::(?:\d{0,9}(?:\](?:\])?)?)?)?)?)?)?)?")

# Punctuation that cannot continue a tag, URL, link or marker after a removal.
_SAFE_AFTER_REMOVAL = frozenset(".,;?)'\"")

_TEXT, _URL, _TAG, _PAREN = "text", "url", "tag", "paren"


class _Sentinel:
    """Queue item: link text is done, now skip the ``(url)`` part."""


_SENTINEL = _Sentinel()


@dataclass(frozen=True)
class FilterResult:
    text: str
    emitted_ids: list[int] = field(default_factory=lambda: list[int]())
    blocked_ids: list[int] = field(default_factory=lambda: list[int]())
    stripped_links: int = 0


class MarkerFilter:
    def __init__(self, allowed_ids: frozenset[int] | Iterable[int] = frozenset()) -> None:
        self._allowed: set[int] = set(allowed_ids)
        self._queue: deque[str | _Sentinel] = deque()
        self._p = ""
        self._mode = _TEXT
        self._skipped = 0
        self._depth = 0
        self._out: list[str] = []
        self._all: list[str] = []
        self._emitted: list[int] = []
        self._blocked: list[int] = []
        self._stripped = 0
        self._last = ""  # last character sent
        self._last_was_marker = False
        self._removed = False  # something was dropped since the last emit

    def allow(self, ids: Iterable[int]) -> None:
        self._allowed.update(ids)

    # -- public ---------------------------------------------------------
    def feed(self, chunk: str) -> str:
        self._queue.extend(chunk)
        self._run()
        out = "".join(self._out)
        self._out = []
        return out

    def close(self) -> FilterResult:
        self._run()
        self._finish()
        self._out = []
        return FilterResult(
            text="".join(self._all),
            emitted_ids=list(self._emitted),
            blocked_ids=list(self._blocked),
            stripped_links=self._stripped,
        )

    # -- internals --------------------------------------------------------
    def _emit(self, s: str, marker: bool = False) -> None:
        if self._joins(s[0]):
            s = " " + s
        self._out.append(s)
        self._all.append(s)
        self._last = s[-1]
        self._last_was_marker = marker
        self._removed = False

    def _joins(self, c: str) -> bool:
        """True when ``c`` could combine with the text before it into new markup."""
        if not self._last or self._last.isspace() or c.isspace():
            return False
        if self._last == "]" and (c == "(" or (c == ":" and not self._last_was_marker)):
            return True  # inline link target or reference definition
        return self._removed and c not in _SAFE_AFTER_REMOVAL

    def _push(self, s: str) -> None:
        self._queue.extendleft(reversed(s))

    def _run(self) -> None:
        while self._queue:
            item = self._queue.popleft()
            if isinstance(item, _Sentinel):
                self._finish()
                self._start_paren()
            else:
                self._char(item)

    def _start_paren(self) -> None:
        self._mode, self._depth, self._skipped = _PAREN, 1, 0
        self._removed = True

    def _char(self, c: str) -> None:
        if self._mode == _URL:
            if c.isspace():
                self._mode = _TEXT
                self._text_char(c)
            return
        if self._mode == _TAG:
            self._skipped += 1
            if c == ">":
                self._mode = _TEXT
            elif self._skipped > _TAG_SKIP_CAP:
                self._mode = _TEXT
                self._text_char(c)
            return
        if self._mode == _PAREN:
            self._skipped += 1
            if c == "(":
                self._depth += 1
            elif c == ")":
                self._depth -= 1
                if self._depth <= 0:
                    self._mode = _TEXT
            if self._mode == _PAREN and self._skipped > _PAREN_SKIP_CAP:
                self._mode = _TEXT
            return
        self._text_char(c)

    def _text_char(self, c: str) -> None:
        if not self._p:
            if c in "[]<hH":
                self._p = c
            else:
                self._emit(c)
                return
        else:
            self._p += c
        self._step()

    def _fail(self, drop: int, literal: bool) -> None:
        p = self._p
        self._p = ""
        if literal:
            self._emit(p[0])
        else:
            self._removed = True
        self._push(p[drop:])

    def _step(self) -> None:
        p = self._p
        first = p[0]
        if first == "[":
            if len(p) == 1:
                return
            if p[1] == "[":
                m = MARKER_RE.fullmatch(p)
                if m:
                    jid = int(m.group(1))
                    self._p = ""
                    if jid in self._allowed:
                        self._emit(p, marker=True)
                        if jid not in self._emitted:
                            self._emitted.append(jid)
                    else:
                        self._removed = True
                        if jid not in self._blocked:
                            self._blocked.append(jid)
                elif not _MARKER_PREFIX_RE.fullmatch(p) or len(p) > MAX_PENDING:
                    self._fail(2, literal=False)  # drop the "[[" itself
                return
            idx = p.find("]")
            if idx == -1:
                if len(p) > MAX_PENDING:
                    self._fail(1, literal=True)
            elif idx == len(p) - 1:
                if len(p) > MAX_PENDING + 1:
                    self._fail(1, literal=True)
            elif p[idx + 1] == "(":
                text = p[1:idx]
                self._p = ""
                self._stripped += 1
                self._removed = True
                self._queue.appendleft(_SENTINEL)
                self._push(text)
            else:
                self._fail(1, literal=True)
        elif first == "]":
            # Link text too long to buffer was already sent; its target must still go.
            if len(p) == 1:
                return
            if p[1] == "(":
                self._p = ""
                self._emit("]")
                self._stripped += 1
                self._start_paren()
            else:
                self._fail(1, literal=True)
        elif first == "<":
            if len(p) == 1:
                return
            if p[1].isalpha() or p[1] in "/!":
                self._p = ""
                self._mode, self._skipped = _TAG, 0
                self._removed = True
                self._stripped += 1
            else:
                self._fail(1, literal=True)
        else:  # h / H
            low = p.lower()
            if low in _URL_PREFIXES:
                self._p = ""
                self._mode = _URL
                self._removed = True
                self._stripped += 1
            elif any(t.startswith(low) for t in _URL_PREFIXES):
                return
            else:
                self._fail(1, literal=True)

    def _finish(self) -> None:
        """Resolve pending text as if the stream ended here."""
        if self._mode in (_URL, _TAG):
            self._mode = _TEXT
        while self._p:
            p = self._p
            self._p = ""
            if p.startswith("[[") or p[0] == "<":
                self._removed = True
                continue  # unfinished marker / tag never reaches the client
            if p[0] == "[":
                self._emit("[")
                rest = p[1:]
            else:
                self._emit(p)
                rest = ""
            if rest:
                saved = self._queue
                self._queue = deque(rest)
                self._run()
                self._queue = saved

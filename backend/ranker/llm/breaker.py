"""Circuit breaker: stop calling a model that keeps failing, and try again after a pause.

Without it every search and chat waits for the full timeout while the provider is down. State
lives in the process: the API has one worker, and the job worker learns it on its own.
"""

import time
from collections.abc import Callable, Generator
from contextlib import contextmanager

import structlog

from ranker.llm.errors import LLMError, LLMOutputInvalid, LLMPaused, LLMUnavailable

log = structlog.get_logger("ranker.llm")

FAILURES = 5  # in a row
PAUSE_SECONDS = 60.0


class Attempt:
    """What one call found out. Left at None when it says nothing about the provider."""

    answered: bool | None = None

    def failed(self, exc: LLMError) -> None:
        """An unusable answer is still an answer, and a spent budget is not the model's fault."""
        if isinstance(exc, LLMUnavailable):
            self.answered = False
        elif isinstance(exc, LLMOutputInvalid):
            self.answered = True


class Breaker:
    def __init__(
        self,
        failures: int = FAILURES,
        pause: float = PAUSE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._failures, self._pause, self._clock = failures, pause, clock
        self._count: dict[str, int] = {}
        self._paused_until: dict[str, float] = {}
        self._testing: set[str] = set()

    @contextmanager
    def call(self, model: str) -> Generator[Attempt]:
        """Raises ``LLMPaused`` during a pause. After it, one call at a time may test."""
        test = model in self._paused_until
        if test:
            if self._clock() < self._paused_until[model] or model in self._testing:
                raise LLMPaused("LLM calls are paused after repeated failures")
            self._testing.add(model)
        attempt = Attempt()
        try:
            yield attempt
        finally:
            if test:
                self._testing.discard(model)
            if attempt.answered is not None:
                self._note(model, attempt.answered)

    def _note(self, model: str, answered: bool) -> None:
        if answered:
            self._count.pop(model, None)
            if self._paused_until.pop(model, None) is not None:
                log.info("llm_resumed", model=model)
            return
        self._count[model] = self._count.get(model, 0) + 1
        if self._count[model] >= self._failures:
            self._paused_until[model] = self._clock() + self._pause
            log.warning("llm_paused", model=model, seconds=self._pause)

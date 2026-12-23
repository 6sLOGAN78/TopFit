"""Opt-in live agent eval with the LLM judge. Deselected by default (marker ``llm``).

Run: ``LLM_PROVIDER=openrouter OPENROUTER_API_KEY=... uv run pytest -m llm
tests/test_agent_eval_live.py`` (or ``LLM_PROVIDER=anthropic`` with ``ANTHROPIC_API_KEY``).
Synthetic data in a disposable database; spend is capped at $2.00 before each call.
"""

import pytest

from ranker.evals.agent_eval import LiveConfigError, live_settings, run_eval

pytestmark = pytest.mark.llm


async def test_live_agent_eval_is_launch_ready() -> None:
    try:
        live_settings()
    except LiveConfigError as exc:
        pytest.skip(str(exc))
    report = await run_eval("live", max_usd=2.0, judge=True)
    assert report.launch_ready, report.model_dump_json(indent=2)

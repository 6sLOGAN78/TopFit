"""`ranker` operator CLI.

Exit codes for ``ingest``: 0 succeeded or partial; 1 failed; 2 unknown source / usage;
3 nothing done (per-source lock held, runs-per-day cap reached, or source not configured).
"""

import asyncio
import json
import subprocess
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Annotated, Literal, cast
from uuid import UUID

import anyio.to_thread
import typer
from sqlalchemy import text
from structlog.testing import capture_logs

from ranker.config_loader import load_config
from ranker.db.engine import create_engine_from_settings
from ranker.embeddings.embedder import build_embedder
from ranker.embeddings.service import embed_missing, invalidate_other_models
from ranker.evals.agent_eval import (
    DEFAULT_MAX_USD,
    LiveConfigError,
    PartError,
    check_part,
    check_transcripts_path,
    load_report,
    measure_intent,
    merge_reports,
    remaining,
    run_eval,
    summary_text,
)
from ranker.evals.dedupe_report import dedupe_report, report_text
from ranker.evals.grading import (
    agreement_report,
    blind_review,
    estimate_cost_usd,
    grade_pool,
    graded_pairs,
    load_job_texts,
    load_pool,
    pool_candidates,
    select_review_indices,
)
from ranker.evals.ingest_eval import (
    EvalSetError,
    capture_samples,
    load_eval_set,
    report_markdown,
    score_normalisation,
)
from ranker.evals.judge_calibration import (
    TRANSCRIPTS_PATH,
    RatingsError,
    agreement,
    build_form,
)
from ranker.evals.parse_eval import (
    VARIANTS as PARSE_VARIANTS,
)
from ranker.evals.parse_eval import (
    ParseEvalError,
    ParseVariant,
    load_parse_cases,
    run_parse_eval,
)
from ranker.evals.parse_eval import report_markdown as parse_markdown
from ranker.evals.provenance import read_provenance
from ranker.evals.publish import (
    RUNS_PATH,
    PublishError,
    build_run,
    older_agent_runs,
    save,
)
from ranker.evals.ranking_eval import (
    VARIANTS,
    RankingEvalError,
    Variant,
    check_gate,
    load_judgments,
    load_personas,
    run_ranking_eval,
)
from ranker.evals.ranking_eval import report_markdown as ranking_markdown
from ranker.evals.resume_eval import resume_summary, run_resume_eval
from ranker.evals.snapshot import (
    SHA_NAME,
    SnapshotError,
    export_snapshot,
    load_snapshot,
)
from ranker.ingest.boards import boards_report, run_board_maintenance
from ranker.ingest.expiry import ExpiryConfig, expire_ttl, purge_source
from ranker.ingest.http import SourceHTTPError
from ranker.ingest.pipeline import (
    RunQuotaReached,
    SourceLocked,
    SourceNotConfigured,
    run_ingest,
)
from ranker.ingest.sources import SourcesConfig, UnknownSource, get_adapter_factory, hn
from ranker.observability import configure_logging
from ranker.services.log_budget import logs_report
from ranker.settings import get_settings

app = typer.Typer(no_args_is_help=True, add_completion=False)
boards_app = typer.Typer(no_args_is_help=True, add_completion=False, help="Public ATS boards.")
app.add_typer(boards_app, name="boards")
eval_app = typer.Typer(no_args_is_help=True, add_completion=False, help="Offline evaluations.")
app.add_typer(eval_app, name="eval")
snapshot_app = typer.Typer(
    no_args_is_help=True, add_completion=False, help="Frozen eval job-pool snapshot."
)
eval_app.add_typer(snapshot_app, name="snapshot")
runs_app = typer.Typer(no_args_is_help=True, add_completion=False, help="Ingest run quality.")
app.add_typer(runs_app, name="runs")
users_app = typer.Typer(no_args_is_help=True, add_completion=False, help="User roles.")
app.add_typer(users_app, name="users")

DEFAULT_EVAL_FIXTURE = (
    Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "ingest_eval" / "postings.jsonl"
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL_DATA_DIR = REPO_ROOT / "evals" / "data"
EVAL_RESULTS_DIR = REPO_ROOT / "evals" / "results"

EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_NOTHING_DONE = 3


async def _ingest(source: str, mode: Literal["incremental", "backfill"]) -> int:
    settings = get_settings()
    engine = create_engine_from_settings(settings)
    try:
        summary = await run_ingest(engine, settings, source, mode=mode)
    except UnknownSource:
        typer.echo(json.dumps({"source": source, "error": "UnknownSource"}), err=True)
        return EXIT_USAGE
    except (SourceLocked, RunQuotaReached, SourceNotConfigured) as exc:
        typer.echo(json.dumps({"source": source, "error": type(exc).__name__}), err=True)
        return EXIT_NOTHING_DONE
    finally:
        await engine.dispose()
    typer.echo(
        json.dumps(
            {
                "source": summary.source,
                "run_id": summary.run_id,
                "status": summary.status,
                "fetched": summary.fetched,
                "inserted": summary.inserted,
                "updated": summary.updated,
                "unchanged": summary.unchanged,
                "skipped": summary.skipped,
                "failed": summary.failed,
                "calls_used": summary.calls_used,
                "embedded": summary.embedded,
                "expired": summary.expired,
                "duplicates_grouped": summary.duplicates_grouped,
                "ghost_flagged": summary.ghost_flagged,
                "reposts": summary.reposts,
            }
        )
    )
    return EXIT_FAILED if summary.status == "failed" else 0


async def _embed(model: str | None, invalidate: bool, batch_size: int) -> int:
    settings = get_settings()
    model_name = model or settings.embed_model
    engine = create_engine_from_settings(settings)
    try:
        if invalidate:
            await invalidate_other_models(engine, model_name)
        embedder = await anyio.to_thread.run_sync(partial(build_embedder, settings))
        embedded = await embed_missing(engine, embedder, model_name, batch_size=batch_size)
    finally:
        await engine.dispose()
    typer.echo(json.dumps({"embedded": embedded, "model": model_name}))
    return 0


async def _purge(source: str) -> int:
    engine = create_engine_from_settings(get_settings())
    try:
        purged = await purge_source(engine, source)
    finally:
        await engine.dispose()
    typer.echo(json.dumps({"purged": purged}))
    return 0


async def _expire_ttl(source: str) -> int:
    section = load_config("sources.yaml", SourcesConfig).root.get(source)
    if section is None or section.expiry_policy != "ttl":
        typer.echo(json.dumps({"source": source, "error": "NotATtlSource"}), err=True)
        return EXIT_USAGE
    engine = create_engine_from_settings(get_settings())
    try:
        expired = await expire_ttl(
            engine,
            source=source,
            cfg=ExpiryConfig.model_validate(section.model_dump()),
            now=datetime.now(UTC),
        )
    finally:
        await engine.dispose()
    typer.echo(json.dumps({"expired": expired}))
    return 0


async def _boards_report() -> int:
    engine = create_engine_from_settings(get_settings())
    try:
        rows = await boards_report(engine)
    finally:
        await engine.dispose()
    for row in rows:
        typer.echo(
            json.dumps(
                {
                    "ats": row.ats,
                    "slug": row.slug,
                    "host": row.host,
                    "status": row.status,
                    "origin": row.origin,
                    "in_scope_count": row.in_scope_count,
                    "last_checked_at": row.last_checked_at.isoformat()
                    if row.last_checked_at
                    else None,
                    "reason": row.reason,
                }
            )
        )
    return 0


async def _boards_discover() -> int:
    settings = get_settings()
    engine = create_engine_from_settings(settings)
    try:
        result = await run_board_maintenance(engine, settings)
    finally:
        await engine.dispose()
    typer.echo(
        json.dumps(
            {
                "added": result.added,
                "rejected": result.rejected,
                "dropped": result.dropped,
                "errors": len(result.errors),
                "probes": result.probes,
                "rechecked": result.rechecked,
                "calls_used": result.calls_used,
            }
        )
    )
    return 0


async def _runs_report(since_hours: int) -> int:
    engine = create_engine_from_settings(get_settings())
    since = datetime.now(UTC) - timedelta(hours=since_hours)
    try:
        async with engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT source, status, started_at, finished_at, fetched, in_scope, inserted, "
                    "updated, expired AS closed, duplicates_grouped, ghost_flagged, reposts "
                    "FROM ingest_runs WHERE started_at >= :since ORDER BY started_at, id"
                ),
                {"since": since},
            )
            result = [dict(r._mapping) for r in rows]  # pyright: ignore[reportPrivateUsage]
    finally:
        await engine.dispose()
    for row in result:
        typer.echo(json.dumps(row, default=str))
    return 0


async def _eval_capture(source: str, n: int, out: Path) -> int:
    settings = get_settings()
    engine = create_engine_from_settings(settings)
    try:
        written = await capture_samples(engine, settings, source, n, out)
    finally:
        await engine.dispose()
    typer.echo(json.dumps({"source": source, "written": written, "out": str(out)}))
    return 0


def _git_short_sha() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
            cwd=REPO_ROOT,
        )
    except OSError, subprocess.SubprocessError:
        return "nogit"
    return out.stdout.strip() or "nogit"


def _write_result(out_dir: Path, stamp: str, payload: dict[str, object]) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{stamp}_{_git_short_sha()}.json"
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return path


async def _eval_ranking(
    personas_path: Path,
    judgments_path: Path,
    as_of: datetime,
    variant: str,
    baseline: Path | None,
    max_drop: float,
    ranking_config_path: Path | None,
    out_dir: Path,
) -> int:
    stamp = read_provenance()
    personas = load_personas(personas_path)
    judgments = load_judgments(judgments_path)
    settings = get_settings()
    engine = create_engine_from_settings(settings)
    try:
        embedder = await anyio.to_thread.run_sync(partial(build_embedder, settings))
        report = await run_ranking_eval(
            engine,
            embedder,
            settings,
            personas,
            judgments,
            as_of=as_of,
            variant=cast(Variant, variant),
            ranking_config_path=ranking_config_path,
        )
    finally:
        await engine.dispose()
    gate = check_gate(report, baseline, max_drop)
    taken = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    payload = {
        "timestamp": taken,
        **stamp.model_dump(),
        "report": report.model_dump(mode="json"),
        **gate.as_json(),
    }
    await anyio.to_thread.run_sync(_write_result, out_dir, taken, payload)
    typer.echo(ranking_markdown(report))
    if gate.status == "no_baseline":
        typer.echo("notice: no baseline found, gate skipped")
    typer.echo(json.dumps(gate.as_json()))
    return EXIT_FAILED if gate.status == "fail" else 0


async def _snapshot_export(out: Path) -> int:
    settings = get_settings()
    engine = create_engine_from_settings(settings)
    try:
        meta = await export_snapshot(engine, out)
    finally:
        await engine.dispose()
    typer.echo(json.dumps({**meta.as_json(), "out": str(meta.path)}))
    return 0


async def _snapshot_load(gz: Path, sha_file: Path, replace: bool) -> int:
    settings = get_settings()
    engine = create_engine_from_settings(settings)
    try:
        n = await load_snapshot(engine, gz, sha_file, dsn=settings.database_url, replace=replace)
    except SnapshotError as exc:
        typer.echo(json.dumps({"error": "SnapshotError", "detail": str(exc)}), err=True)
        return EXIT_FAILED
    finally:
        await engine.dispose()
    typer.echo(json.dumps({"loaded": n}))
    return 0


def _as_of_from_meta(as_of: str | None) -> datetime | None:
    text_ = as_of
    if text_ is None:
        meta = EVAL_DATA_DIR / "snapshot.meta.json"
        if not meta.is_file():
            return None
        text_ = str(json.loads(meta.read_text(encoding="utf-8"))["as_of"])
    dt = datetime.fromisoformat(text_)
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def _eval_pool(personas_path: Path, as_of: datetime, pool_path: Path, judgments: Path) -> int:
    personas = load_personas(personas_path)
    settings = get_settings()
    engine = create_engine_from_settings(settings)
    try:
        embedder = await anyio.to_thread.run_sync(partial(build_embedder, settings))
        pooled = await pool_candidates(
            engine,
            embedder,
            settings,
            personas,
            as_of=as_of,
            pool_path=pool_path,
            judgments_path=judgments,
        )
    finally:
        await engine.dispose()
    typer.echo(
        json.dumps(
            {
                "personas": len(pooled),
                "pairs": sum(len(v) for v in pooled.values()),
                "out": str(pool_path),
            }
        )
    )
    return 0


async def _eval_grade(personas_path: Path, pool_path: Path, judgments: Path, yes: bool) -> int:
    from ranker.llm.client import build_gateway

    personas = load_personas(personas_path)
    pool = load_pool(pool_path)
    settings = get_settings()
    done = await anyio.to_thread.run_sync(graded_pairs, judgments)
    n = sum(1 for pid, ids in pool.items() for jid in ids if (pid, jid) not in done)
    typer.echo(
        json.dumps(
            {
                "to_grade": n,
                "model": settings.llm_model_agent,
                "estimated_max_cost_usd": round(estimate_cost_usd(settings, n), 2),
            }
        )
    )
    if not yes:
        typer.echo(json.dumps({"error": "ConfirmationRequired", "hint": "pass --yes"}), err=True)
        return EXIT_USAGE
    engine = create_engine_from_settings(settings)
    try:
        stats = await grade_pool(
            build_gateway(engine, settings),
            engine,
            personas,
            pool,
            judgments,
            model_label=settings.llm_model_agent,
        )
    finally:
        await engine.dispose()
    typer.echo(
        json.dumps(
            {
                "graded": stats.graded,
                "skipped": stats.skipped,
                "errors": stats.errors,
                "stopped": stats.stopped,
                "pending": len(stats.pending),
            }
        )
    )
    return EXIT_FAILED if stats.stopped else 0


async def _eval_review(personas_path: Path, judgments: Path, fraction: float, seed: int) -> int:
    personas = load_personas(personas_path)
    # Match blind_review's ordering, including previously answered pairs on resume.
    rows = sorted(load_judgments(judgments), key=lambda j: (j.persona_id, j.job_id))
    selected = [rows[i] for i in select_review_indices(len(rows), fraction, seed)]
    queries = {p.id: p.query.strip() for p in personas}
    settings = get_settings()
    engine = create_engine_from_settings(settings)
    try:
        texts = await load_job_texts(engine, (j.job_id for j in selected))
    finally:
        await engine.dispose()
    # render_job includes metadata even when the description is empty.
    if any(
        not queries.get(j.persona_id)
        or texts.get(j.job_id, "").split("Description:\n", 1)[-1].strip() in {"", "None"}
        for j in selected
    ):
        typer.echo(json.dumps({"error": "IncompleteReviewData"}), err=True)
        return EXIT_FAILED
    recorded = await anyio.to_thread.run_sync(
        partial(
            blind_review,
            judgments,
            personas,
            texts.__getitem__,
            fraction=fraction,
            seed=seed,
        )
    )
    typer.echo(json.dumps({"recorded": recorded}))
    return 0


@app.callback()
def main() -> None:
    """Ranker operator commands."""


@app.command()
def ingest(
    source: Annotated[str, typer.Argument(help="Source name, e.g. remotive")],
    mode: Annotated[str, typer.Option(help="incremental or backfill")] = "incremental",
) -> None:
    """Run one ingest pass for SOURCE."""
    if mode not in ("incremental", "backfill"):
        typer.echo(json.dumps({"error": "InvalidMode"}), err=True)
        raise typer.Exit(EXIT_USAGE)
    configure_logging(get_settings().log_level)
    code = asyncio.run(_ingest(source, mode))
    raise typer.Exit(code)


@app.command()
def embed(
    missing: Annotated[
        bool, typer.Option("--missing", help="Embed rows with NULL embedding")
    ] = False,
    all_: Annotated[
        bool, typer.Option("--all", help="Re-embed rows embedded by a different model")
    ] = False,
    model: Annotated[str | None, typer.Option(help="Model name to tag and migrate to")] = None,
    batch_size: Annotated[int, typer.Option(min=1, max=256)] = 32,
) -> None:
    """Backfill embeddings (--missing) or migrate them to another model (--all --model X)."""
    if missing == all_:
        typer.echo(json.dumps({"error": "UseExactlyOneOf--missing/--all"}), err=True)
        raise typer.Exit(EXIT_USAGE)
    configure_logging(get_settings().log_level)
    raise typer.Exit(asyncio.run(_embed(model, all_, batch_size)))


@app.command("purge-source")
def purge_source_cmd(
    source: Annotated[str, typer.Argument(help="Source name, e.g. adzuna")],
    yes: Annotated[bool, typer.Option("--yes", help="Confirm the irreversible purge")] = False,
) -> None:
    """Irreversibly remove all content of SOURCE (provider termination / ToS)."""
    try:
        get_adapter_factory(source)
    except UnknownSource:
        typer.echo(json.dumps({"source": source, "error": "UnknownSource"}), err=True)
        raise typer.Exit(EXIT_USAGE) from None
    if not yes:
        typer.echo(json.dumps({"source": source, "error": "RequiresYes"}), err=True)
        raise typer.Exit(EXIT_USAGE)
    configure_logging(get_settings().log_level)
    raise typer.Exit(asyncio.run(_purge(source)))


@app.command("expire-ttl")
def expire_ttl_cmd(
    source: Annotated[str, typer.Argument(help="TTL-policy source, e.g. adzuna")],
) -> None:
    """Run the age-based expiry for a TTL-policy SOURCE."""
    try:
        get_adapter_factory(source)
    except UnknownSource:
        typer.echo(json.dumps({"source": source, "error": "UnknownSource"}), err=True)
        raise typer.Exit(EXIT_USAGE) from None
    configure_logging(get_settings().log_level)
    raise typer.Exit(asyncio.run(_expire_ttl(source)))


@boards_app.command("report")
def boards_report_cmd() -> None:
    """Print one JSON line per known board (status, origin, in-scope count, reason)."""
    configure_logging(get_settings().log_level)
    raise typer.Exit(asyncio.run(_boards_report()))


@boards_app.command("discover")
def boards_discover_cmd() -> None:
    """Run board discovery plus the weekly re-check and print the summary."""
    configure_logging(get_settings().log_level)
    raise typer.Exit(asyncio.run(_boards_discover()))


async def _eval_agent(
    live: bool,
    max_usd: float,
    judge: bool,
    judge_model: str | None,
    out: Path,
    transcripts: Path | None,
    only: list[str] | None,
    merge: Path | None,
) -> int:
    stamp = read_provenance()
    earlier = None
    if merge is not None:
        earlier = await anyio.to_thread.run_sync(load_report, merge)
        check_part(earlier, stamp)
    if transcripts is not None:
        check_transcripts_path(transcripts, continuing=earlier is not None)
    # The turn logs are not part of this command's output.
    with capture_logs():
        report = await run_eval(
            "live" if live else "replay",
            max_usd=max_usd,
            judge=judge,
            judge_model=judge_model,
            scenarios=remaining(earlier, only),
            provenance=stamp,
            transcripts=transcripts,
        )
    if earlier is not None:
        report = merge_reports(earlier, report)
    payload = report.model_dump_json(indent=2) + "\n"
    await anyio.to_thread.run_sync(out.write_text, payload)
    typer.echo(summary_text(report))
    typer.echo(f"report: {out}")
    return report.exit_code


@eval_app.command("agent")
def eval_agent_cmd(
    live: Annotated[
        bool, typer.Option("--live/--replay", help="Call the configured LLM provider")
    ] = False,
    max_usd: Annotated[float, typer.Option(help="Live spend cap, checked before each call")] = (
        DEFAULT_MAX_USD
    ),
    judge: Annotated[
        bool | None, typer.Option("--judge/--no-judge", help="Default: on in live only")
    ] = None,
    judge_model: Annotated[
        str | None, typer.Option(help="Live judge model; default is the agent model")
    ] = None,
    out: Annotated[Path, typer.Option(help="JSON report")] = (
        REPO_ROOT / "docs" / "evals" / "agent-latest.json"
    ),
    transcripts: Annotated[
        Path | None, typer.Option(help="Keep the conversations here, inside evals/results/")
    ] = None,
    only: Annotated[str | None, typer.Option(help="Scenario IDs to run, comma-separated")] = None,
    merge: Annotated[
        Path | None, typer.Option(help="Report of an earlier, stopped part of this run")
    ] = None,
) -> None:
    """26 agent scenarios in a throwaway database (needs Docker). Never uses DATABASE_URL."""
    if judge and not live:
        typer.echo("the judge needs --live: a replay makes no paid call", err=True)
        raise typer.Exit(EXIT_USAGE)
    try:
        code = asyncio.run(
            _eval_agent(
                live,
                max_usd,
                live if judge is None else judge,
                judge_model,
                out,
                transcripts,
                [i.strip() for i in only.split(",") if i.strip()] if only else None,
                merge,
            )
        )
    except (LiveConfigError, PartError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(EXIT_USAGE) from None
    raise typer.Exit(code)


async def _eval_resume(max_usd: float, out: Path) -> int:
    with capture_logs():
        report = await run_resume_eval("live", max_usd=max_usd)
    await anyio.Path(out).write_text(report.model_dump_json(indent=2) + "\n")
    typer.echo(resume_summary(report))
    typer.echo(f"report: {out}")
    return int(report.aborted)


@eval_app.command("resume")
def eval_resume_cmd(
    live: Annotated[bool, typer.Option("--live", help="Call the configured LLM provider")] = False,
    max_usd: Annotated[float, typer.Option(help="Spend cap, checked before each call")] = 0.05,
    out: Annotated[Path, typer.Option(help="JSON report")] = EVAL_RESULTS_DIR / "resume.json",
) -> None:
    """Read 16 made-up resumes with the production parser (needs Docker, spends LLM budget)."""
    if not live:
        typer.echo("this eval needs --live; its free checks are in the test suite", err=True)
        raise typer.Exit(EXIT_USAGE)
    try:
        code = asyncio.run(_eval_resume(max_usd, out))
    except LiveConfigError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(EXIT_USAGE) from None
    raise typer.Exit(code)


@eval_app.command("judge-form")
def eval_judge_form_cmd(
    out: Annotated[Path, typer.Option(help="The page to write")] = (
        EVAL_RESULTS_DIR / "rate-conversations.html"
    ),
    transcripts: Path = TRANSCRIPTS_PATH,
) -> None:
    """Write a local page for rating the saved conversations by hand (EVAL-07)."""
    out.write_text(build_form(transcripts), encoding="utf-8")
    typer.echo(f"open {out} in a browser")


@eval_app.command("judge-agreement")
def eval_judge_agreement_cmd(
    ratings: Annotated[Path, typer.Option(help="The file saved by the rating page")],
    rater: Annotated[Literal["owner", "ai"], typer.Option(help="Who gave these ratings")],
    out: Annotated[Path, typer.Option(help="JSON report")] = EVAL_RESULTS_DIR / "judge.json",
    transcripts: Path = TRANSCRIPTS_PATH,
) -> None:
    """Compare a person's ratings with the AI judge's (EVAL-07)."""
    try:
        report = agreement(ratings, rater, transcripts)
    except RatingsError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(EXIT_USAGE) from None
    out.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    typer.echo(report.model_dump_json(indent=2))


@eval_app.command("publish")
def eval_publish_cmd(
    suite: Annotated[
        Literal["ranking", "agent", "resume", "judge", "older-agent-runs"], typer.Argument()
    ],
    report: Annotated[Path, typer.Option(help="A committed report")],
    compare: Annotated[
        list[Path] | None, typer.Option(help="Ranking only: other variants, same commit")
    ] = None,
    note: Annotated[str | None, typer.Option(help="One sentence shown with the result")] = None,
) -> None:
    """Add a report to the public /evals page. Review the diff before you commit it."""
    try:
        if suite == "older-agent-runs":
            runs = older_agent_runs(report)
        else:
            runs = [build_run(suite, report, compare or [])]
            if note:
                runs[0].note = " ".join(filter(None, (runs[0].note, note)))
    except PublishError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(EXIT_USAGE) from None
    save(runs)
    typer.echo(f"{len(runs)} run(s) in {RUNS_PATH}")


@eval_app.command("agent-intent")
def eval_agent_intent_cmd() -> None:
    """Offline counts of the write-intent gate's wrong refusals and permissions."""
    typer.echo(measure_intent().model_dump_json(indent=2))


@eval_app.command("ingest")
def eval_ingest_cmd(
    fixture: Annotated[Path, typer.Option(help="Labelled postings JSONL")] = DEFAULT_EVAL_FIXTURE,
    markdown: Annotated[bool, typer.Option("--markdown", help="Print a markdown table")] = False,
) -> None:
    """Score normalize_job against the gold labels (no network, no LLM)."""
    if not fixture.is_file():
        typer.echo(json.dumps({"error": "FixtureNotFound", "path": str(fixture)}), err=True)
        raise typer.Exit(EXIT_USAGE)
    try:
        report = score_normalisation(load_eval_set(fixture))
    except EvalSetError as exc:
        typer.echo(json.dumps({"error": "InvalidFixture", "detail": str(exc)}), err=True)
        raise typer.Exit(EXIT_USAGE) from None
    typer.echo(report_markdown(report) if markdown else report.model_dump_json())


@eval_app.command("capture")
def eval_capture_cmd(
    source: Annotated[str, typer.Argument(help="Source name, e.g. greenhouse")],
    n: Annotated[int, typer.Option(min=1, max=200)] = 10,
    out: Annotated[Path, typer.Option(help="JSONL to append unlabelled records to")] = (
        DEFAULT_EVAL_FIXTURE
    ),
) -> None:
    """Fetch SOURCE once through its adapter and append N scrubbed, unlabelled postings."""
    try:
        get_adapter_factory(source)
    except UnknownSource:
        typer.echo(json.dumps({"source": source, "error": "UnknownSource"}), err=True)
        raise typer.Exit(EXIT_USAGE) from None
    configure_logging(get_settings().log_level)
    raise typer.Exit(asyncio.run(_eval_capture(source, n, out)))


@eval_app.command("tune")
def eval_tune_cmd(out: Path = EVAL_RESULTS_DIR) -> None:
    """Write persona cross-validation metrics and refit weights."""
    from ranker.evals.ablation import run

    asyncio.run(run(out, ablate=False))


@eval_app.command("ablation")
def eval_ablation_cmd(
    out: Path = EVAL_RESULTS_DIR,
    live: Annotated[bool, typer.Option("--live", help="Allow paid Haiku cache fill")] = False,
) -> None:
    """Replay independent grades and cached relevance on the frozen evaluation DB."""
    from ranker.evals.ablation import run

    asyncio.run(run(out, ablate=True, live=live))


@eval_app.command("diversity")
def eval_diversity_cmd(
    out: Annotated[Path, typer.Option(help="Directory for the reports")] = EVAL_RESULTS_DIR,
) -> None:
    """Compare MMR and the feedback vector with plain ranking on the frozen evaluation DB."""
    from ranker.evals.diversity_eval import run

    configure_logging(get_settings().log_level)
    raise typer.Exit(0 if asyncio.run(run(out)) else EXIT_FAILED)


@eval_app.command("ranking")
def eval_ranking_cmd(
    personas: Annotated[Path, typer.Option(help="Personas JSONL")] = EVAL_DATA_DIR
    / "personas.jsonl",
    judgments: Annotated[Path, typer.Option(help="Graded judgments JSONL")] = EVAL_DATA_DIR
    / "judgments.jsonl",
    as_of: Annotated[
        str | None, typer.Option(help="ISO timestamp; default from snapshot.meta.json")
    ] = None,
    baseline: Annotated[Path | None, typer.Option(help="baseline.json to gate against")] = None,
    max_drop: Annotated[float, typer.Option(min=0.0, help="Max allowed nDCG@10 drop")] = 0.02,
    ranking_config: Annotated[
        Path | None, typer.Option(help="Alternative ranking.yaml to evaluate (D-12)")
    ] = None,
    out: Annotated[Path, typer.Option(help="Directory for the result JSON")] = EVAL_RESULTS_DIR,
    variant: Annotated[
        str, typer.Option(help="lex | vec | hybrid | hybrid_signals")
    ] = "hybrid_signals",
    mode: Annotated[str, typer.Option(help="Only no-llm is supported")] = "no-llm",
) -> None:
    """Score the production search path against graded judgments (no LLM, exact vectors)."""

    def usage(error: str, **extra: str) -> typer.Exit:
        typer.echo(json.dumps({"error": error, **extra}), err=True)
        return typer.Exit(EXIT_USAGE)

    if mode != "no-llm":
        raise usage("UnsupportedMode", mode=mode)
    if variant not in VARIANTS:
        raise usage("UnknownVariant", variant=variant)
    for path in (personas, judgments):
        if not path.is_file():
            raise usage("FileNotFound", path=str(path))
    if ranking_config is not None and not ranking_config.is_file():
        raise usage("FileNotFound", path=str(ranking_config))
    as_of_text = as_of
    if as_of_text is None:
        meta = EVAL_DATA_DIR / "snapshot.meta.json"
        if not meta.is_file():
            raise usage("AsOfRequired")
        as_of_text = str(json.loads(meta.read_text(encoding="utf-8"))["as_of"])
    try:
        as_of_dt = datetime.fromisoformat(as_of_text)
    except ValueError:
        raise usage("InvalidAsOf", value=as_of_text) from None
    if as_of_dt.tzinfo is None:
        as_of_dt = as_of_dt.replace(tzinfo=UTC)
    configure_logging(get_settings().log_level)
    try:
        code = asyncio.run(
            _eval_ranking(
                personas, judgments, as_of_dt, variant, baseline, max_drop, ranking_config, out
            )
        )
    except RankingEvalError as exc:
        raise usage("InvalidEvalFile", detail=str(exc)) from None
    raise typer.Exit(code)


@eval_app.command("pool")
def eval_pool_cmd(
    personas: Annotated[Path, typer.Option(help="Personas JSONL")] = EVAL_DATA_DIR
    / "personas.jsonl",
    as_of: Annotated[str | None, typer.Option(help="ISO timestamp; default from meta")] = None,
    out: Annotated[Path, typer.Option(help="Pool JSONL")] = EVAL_DATA_DIR / "pool.jsonl",
    judgments: Annotated[Path, typer.Option(help="Judgments JSONL")] = EVAL_DATA_DIR
    / "judgments.jsonl",
) -> None:
    """Union the top 20 of lexical, vector, hybrid and hybrid+signals per persona."""
    if not personas.is_file():
        typer.echo(json.dumps({"error": "FileNotFound", "path": str(personas)}), err=True)
        raise typer.Exit(EXIT_USAGE)
    try:
        as_of_dt = _as_of_from_meta(as_of)
    except ValueError:
        as_of_dt = None
    if as_of_dt is None:
        typer.echo(json.dumps({"error": "AsOfRequired"}), err=True)
        raise typer.Exit(EXIT_USAGE)
    configure_logging(get_settings().log_level)
    raise typer.Exit(asyncio.run(_eval_pool(personas, as_of_dt, out, judgments)))


@eval_app.command("grade")
def eval_grade_cmd(
    personas: Annotated[Path, typer.Option(help="Personas JSONL")] = EVAL_DATA_DIR
    / "personas.jsonl",
    pool: Annotated[Path, typer.Option(help="Pool JSONL")] = EVAL_DATA_DIR / "pool.jsonl",
    judgments: Annotated[Path, typer.Option(help="Judgments JSONL")] = EVAL_DATA_DIR
    / "judgments.jsonl",
    yes: Annotated[bool, typer.Option("--yes", help="Confirm the estimated spend")] = False,
) -> None:
    """Grade pooled candidates 0-3 with the agent model (spends LLM budget; needs --yes)."""
    for path in (personas, pool):
        if not path.is_file():
            typer.echo(json.dumps({"error": "FileNotFound", "path": str(path)}), err=True)
            raise typer.Exit(EXIT_USAGE)
    configure_logging(get_settings().log_level)
    raise typer.Exit(asyncio.run(_eval_grade(personas, pool, judgments, yes)))


@eval_app.command("review")
def eval_review_cmd(
    blind: Annotated[bool, typer.Option("--blind", help="Hide Claude's grade (required)")] = False,
    fraction: Annotated[float, typer.Option(min=0.0, max=1.0)] = 0.2,
    seed: Annotated[int, typer.Option()] = 7,
    personas: Annotated[Path, typer.Option(help="Personas JSONL")] = EVAL_DATA_DIR
    / "personas.jsonl",
    judgments: Annotated[Path, typer.Option(help="Judgments JSONL")] = EVAL_DATA_DIR
    / "judgments.jsonl",
) -> None:
    """Rate a seeded subset blind to Claude's grade; records human_grade."""
    if not blind:
        typer.echo(json.dumps({"error": "BlindRequired", "hint": "pass --blind"}), err=True)
        raise typer.Exit(EXIT_USAGE)
    for path in (personas, judgments):
        if not path.is_file():
            typer.echo(json.dumps({"error": "FileNotFound", "path": str(path)}), err=True)
            raise typer.Exit(EXIT_USAGE)
    configure_logging(get_settings().log_level)
    raise typer.Exit(asyncio.run(_eval_review(personas, judgments, fraction, seed)))


@eval_app.command("agreement")
def eval_agreement_cmd(
    judgments: Annotated[Path, typer.Option(help="Judgments JSONL")] = EVAL_DATA_DIR
    / "judgments.jsonl",
    ai: Annotated[bool, typer.Option("--ai", help="Compare with accepted AI reviews.")] = False,
) -> None:
    """Report agreement with human reviewers by default, or accepted AI reviews with --ai."""
    if not judgments.is_file():
        typer.echo(json.dumps({"error": "FileNotFound", "path": str(judgments)}), err=True)
        raise typer.Exit(EXIT_USAGE)
    typer.echo(json.dumps(agreement_report(load_judgments(judgments), ai=ai).model_dump()))


@snapshot_app.command("export")
def snapshot_export_cmd(
    out: Annotated[Path, typer.Option(help="Output directory")] = EVAL_DATA_DIR,
) -> None:
    """Write the deduplicated active-job snapshot, its sha256 and meta file."""
    configure_logging(get_settings().log_level)
    raise typer.Exit(asyncio.run(_snapshot_export(out)))


@snapshot_app.command("load")
def snapshot_load_cmd(
    gz: Annotated[Path, typer.Option(help="job_pool_snapshot.jsonl.gz")],
    sha256_file: Annotated[
        Path | None, typer.Option(help="sha256sum file; default snapshot.sha256 beside --gz")
    ] = None,
    replace: Annotated[
        bool, typer.Option(help="Truncate jobs first (eval databases only)")
    ] = False,
) -> None:
    """Verify the hash, migrate DATABASE_URL to head and load the snapshot into it."""
    configure_logging(get_settings().log_level)
    sha_file = sha256_file or gz.parent / SHA_NAME
    raise typer.Exit(asyncio.run(_snapshot_load(gz, sha_file, replace)))


async def _eval_parse(queries: Path, variants: list[str], out: Path | None) -> int:
    from ranker.llm.client import build_gateway

    cases = load_parse_cases(queries)
    settings = get_settings()
    engine = create_engine_from_settings(settings)
    try:
        report = await run_parse_eval(
            engine,
            build_gateway(engine, settings),
            settings,
            cases,
            cast("list[ParseVariant]", variants),
        )
    finally:
        await engine.dispose()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = out or EVAL_RESULTS_DIR / f"parse_{stamp}.json"
    payload: dict[str, object] = {"timestamp": stamp, "report": report.model_dump(mode="json")}
    await anyio.to_thread.run_sync(_write_json, target, payload)
    typer.echo(json.dumps(payload))
    typer.echo(parse_markdown(report))
    return 0


def _write_json(target: Path, payload: dict[str, object]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


@eval_app.command("parse")
def eval_parse_cmd(
    queries: Annotated[Path, typer.Option(help="Gold queries JSONL")] = EVAL_DATA_DIR
    / "parse_queries.jsonl",
    variants: Annotated[str, typer.Option(help="Comma list of rules,haiku,jev")] = ",".join(
        PARSE_VARIANTS
    ),
    out: Annotated[Path | None, typer.Option(help="Result JSON; default evals/results")] = None,
    yes: Annotated[bool, typer.Option("--yes", help="Allow paid model calls")] = False,
) -> None:
    """Compare rules, rules+Haiku and rules+Jev query parsing (D-17). Model variants cost money."""

    def usage(error: str, **extra: str) -> typer.Exit:
        typer.echo(json.dumps({"error": error, **extra}), err=True)
        return typer.Exit(EXIT_USAGE)

    chosen = [v.strip() for v in variants.split(",") if v.strip()]
    unknown = [v for v in chosen if v not in PARSE_VARIANTS]
    if not chosen or unknown:
        raise usage("UnknownVariant", variants=",".join(unknown or [variants]))
    if not queries.is_file():
        raise usage("FileNotFound", path=str(queries))
    try:
        cases = load_parse_cases(queries)
    except ParseEvalError as exc:
        raise usage("InvalidFixture", detail=str(exc)) from None
    model_variants = [v for v in chosen if v != "rules"]
    if model_variants and not yes:
        calls = len(cases) * len(model_variants)
        typer.echo(
            json.dumps(
                {
                    "error": "ConfirmationRequired",
                    "estimated_model_calls": calls,
                    "variants": model_variants,
                    "hint": "re-run with --yes to spend LLM budget",
                }
            ),
            err=True,
        )
        raise typer.Exit(EXIT_USAGE)
    configure_logging(get_settings().log_level)
    raise typer.Exit(asyncio.run(_eval_parse(queries, chosen, out)))


async def _set_role(role: str, email: str | None, user_id: UUID | None) -> int:
    from ranker.services import accounts

    engine = create_engine_from_settings(get_settings())
    try:
        found = await accounts.set_role(engine, role, email=email, user_id=user_id)
    except (accounts.UnknownUser, accounts.NeedsPassword) as exc:
        typer.echo(json.dumps({"error": type(exc).__name__}), err=True)
        return EXIT_FAILED
    finally:
        await engine.dispose()
    typer.echo(json.dumps({"id": str(found), "role": role}))
    return 0


@users_app.command("set-role")
def users_set_role_cmd(
    role: Annotated[Literal["user", "admin", "tester"], typer.Argument()],
    email: Annotated[str | None, typer.Option(help="Of an existing account")] = None,
    user_id: Annotated[UUID | None, typer.Option("--id", help="Of a user or guest")] = None,
) -> None:
    """Set the role of one existing user. ``tester`` keeps their activity out of the numbers."""
    from ranker.services.accounts import normalize_email

    if (email is None) == (user_id is None):
        raise typer.BadParameter("Give exactly one of --email or --id")
    try:
        address = normalize_email(email) if email is not None else None
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from None
    raise typer.Exit(asyncio.run(_set_role(role, address, user_id)))


@runs_app.command("report")
def runs_report_cmd(
    since_hours: Annotated[int, typer.Option(min=1)] = 24,
) -> None:
    """Print one JSON line per recent ingest run with the D-20 quality counters."""
    configure_logging(get_settings().log_level)
    raise typer.Exit(asyncio.run(_runs_report(since_hours)))


async def _hn_estimate() -> int:
    settings = get_settings()
    engine = create_engine_from_settings(settings)
    try:
        est = await hn.estimate(engine, settings, datetime.now(UTC))
    except SourceHTTPError as exc:
        typer.echo(json.dumps({"source": "hn", "error": str(exc)}), err=True)
        return EXIT_FAILED
    finally:
        await engine.dispose()
    threads = cast(list[str], est["threads"])
    extract = cast(dict[str, object], est["extract"])
    if "unpriced" in extract:
        cost = follow_on = "unpriced (add the model to llm_prices.yaml; until then no call runs)"
    else:
        cost = f"expected ${extract['expected_usd']:.4f}, worst ${extract['worst_usd']:.4f}"
        follow_on = f"expected ${est['enrich_usd']:.4f} for about {est['enrich_calls']} jobs"
    typer.echo(
        f"Threads: {len(threads)} ({', '.join(threads)})\n"
        f"Comments: {est['total_comments']}\n"
        f"Already cached: {est['cached']}\n"
        f"New extraction calls: {extract['comments']}\n"
        f"Limit per run: {est['per_run']}\n"
        f"Model: {extract['model']}\n"
        f"Extraction input tokens: about {extract['input_tokens']}\n"
        f"Extraction cost: {cost}\n"
        f"Follow-on job enrichment: {follow_on}\n"
        f"LLM spend this month: ${est['spent_usd']:.4f} of ${est['budget_usd']:.2f}"
    )
    return 0


@app.command("hn-estimate")
def hn_estimate_cmd() -> None:
    """Print what reading the Hacker News hiring threads would cost. No LLM call, no writes."""
    configure_logging(get_settings().log_level)
    raise typer.Exit(asyncio.run(_hn_estimate()))


async def _report_dedupe(as_json: bool) -> int:
    engine = create_engine_from_settings(get_settings())
    try:
        async with engine.connect() as conn:
            report = await dedupe_report(conn)
    finally:
        await engine.dispose()
    typer.echo(json.dumps(report) if as_json else report_text(report))
    return 0


@app.command("report-dedupe")
def report_dedupe_cmd(
    as_json: Annotated[bool, typer.Option("--json", help="Full report with every pair")] = False,
) -> None:
    """Report merged duplicates, suspected false merges and suspected misses. Read-only."""
    configure_logging(get_settings().log_level)
    raise typer.Exit(asyncio.run(_report_dedupe(as_json)))


async def _logs_report(per_day: int) -> int:
    engine = create_engine_from_settings(get_settings())
    try:
        async with engine.connect() as conn:
            report = await logs_report(conn, per_day)
    finally:
        await engine.dispose()
    typer.echo(json.dumps(report))
    return 0


@app.command("logs-report")
def logs_report_cmd(
    per_day: Annotated[int, typer.Option(min=1, help="Searches a day to project")] = 1000,
) -> None:
    """Print the size of the search logs and their size after 90 days, as JSON. Read-only."""
    configure_logging(get_settings().log_level)
    raise typer.Exit(asyncio.run(_logs_report(per_day)))


if __name__ == "__main__":
    app()

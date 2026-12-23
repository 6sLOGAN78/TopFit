"""Create one synthetic guest with a profile and a feedback vector in a bench database (OPS-09).

Uses the service functions of the application and no LLM. The signed session cookie goes to a file
that only its owner can read, never to stdout. ``--guest-logs`` and ``--personal-logs`` also run
real searches over ``queries.txt``, to measure how large their log rows are (OPS-08).
"""

import argparse
import asyncio
import json
import os
from itertools import cycle, islice
from pathlib import Path

from churn import check_dsn

PROFILE = {
    "headline": "Backend engineer",
    "years_experience": 3,
    "seniority": "mid",
    "skills": ["python", "fastapi", "postgresql", "docker", "aws", "redis", "kafka"],
    "primary_roles": ["Backend Engineer", "Fullstack Engineer"],
    "experience": [{"title": "Backend Engineer", "company": "Example"}],
}
PREFERENCES = {
    "cities": ["Bengaluru", "Pune", "Hyderabad"],
    "min_salary_inr_annual": 1000000,
    "must_have_skills": ["python"],
}


async def seed(dsn: str, cookie: Path | None, guest_logs: int, personal_logs: int) -> dict:
    os.environ["DATABASE_URL"] = dsn
    from sqlalchemy import text

    from ranker.db.engine import create_engine_from_settings
    from ranker.embeddings.embedder import build_embedder
    from ranker.search.service import SearchRequest, search
    from ranker.services import sessions
    from ranker.services.feedback_vector import recompute_feedback
    from ranker.services.impressions import record_impressions
    from ranker.services.interactions import Interaction, record
    from ranker.services.profile_models import ProfileUpdate
    from ranker.services.profiles import update_profile
    from ranker.settings import get_settings

    settings = get_settings()
    engine = create_engine_from_settings(settings)
    embedder = build_embedder(settings)
    try:
        session = await sessions.create(engine)
        user = session.user_id
        patch = ProfileUpdate.model_validate({"profile": PROFILE, "preferences": PREFERENCES})
        await update_profile(engine, user, patch, embedder, settings.embed_model)
        for action, reason, title, count in (
            ("save", None, "%Backend Engineer", 5),
            ("skip", "not_interested", "%Mobile Engineer", 3),
        ):
            async with engine.connect() as conn:
                jobs = await conn.scalars(
                    text(
                        "SELECT id FROM jobs WHERE status = 'active' AND title LIKE :title "
                        "ORDER BY id LIMIT :n"
                    ),
                    {"title": title, "n": count},
                )
            for job in jobs.all():
                await record(engine, user, Interaction(job_id=job, action=action, reason=reason))
        async with engine.connect() as conn:
            version = await conn.scalar(
                text("SELECT feedback_version FROM user_profiles WHERE user_id = :id"), {"id": user}
            )
        if not await recompute_feedback(engine, user, settings.embed_model, version or 0):
            raise RuntimeError("no feedback vector")

        lines = (Path(__file__).parent / "queries.txt").read_text().splitlines()
        queries = [q.strip() for q in lines if q.strip() and not q.startswith("#")]
        for owner, count in ((None, guest_logs), (user, personal_logs)):
            for q in islice(cycle(queries), count):
                page = await search(
                    engine, embedder, None, settings, SearchRequest(q=q, user_id=owner)
                )
                if owner and page.search_log_id and page.items:
                    await record_impressions(
                        engine, owner, page.search_log_id, [job.id for job in page.items]
                    )
        if cookie:
            fd = os.open(cookie, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            os.fchmod(fd, 0o600)  # the mode above is ignored when the file already exists
            with os.fdopen(fd, "w") as f:
                f.write(sessions.signer(settings).dumps(str(session.id)))
    finally:
        await engine.dispose()
    return {"feedback_version": version, "guest_logs": guest_logs, "personal_logs": personal_logs}


def main() -> None:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    p.add_argument("--dsn", required=True, help="bench database on this machine")
    p.add_argument("--cookie", type=Path, help="file for the signed session cookie")
    p.add_argument("--guest-logs", type=int, default=0)
    p.add_argument("--personal-logs", type=int, default=0)
    args = p.parse_args()
    check_dsn(args.dsn)
    print(json.dumps(asyncio.run(seed(args.dsn, args.cookie, args.guest_logs, args.personal_logs))))


if __name__ == "__main__":
    main()

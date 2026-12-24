"""Which code and data a report was made with (D-08): commit, date and uncommitted changes."""

import subprocess
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]
# What decides a result. Reports and documents may change without making a run dirty.
MEASURED = ("backend", "evals/data")


class Provenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    git_sha: str
    date: str  # UTC, ISO 8601
    dirty: bool  # ``backend/`` or ``evals/data/`` differed from the commit


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(  # noqa: S603 - fixed arguments, no shell
        ["git", *args],  # noqa: S607
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


def read_provenance(root: Path = REPO_ROOT) -> Provenance:
    """Read once, before the first scenario or call. Without git the run counts as dirty."""
    date = datetime.now(UTC).isoformat(timespec="seconds")
    try:
        sha = _git(root, "rev-parse", "HEAD")
        changed = _git(root, "status", "--porcelain", "--untracked-files=all", "--", *MEASURED)
    except OSError, subprocess.CalledProcessError:
        return Provenance(git_sha="unknown", date=date, dirty=True)
    return Provenance(git_sha=sha, date=date, dirty=bool(changed))

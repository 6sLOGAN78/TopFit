"""deploy/deploy.sh with a stand-in for docker that only writes down its arguments."""

import os
import shutil
import subprocess
from pathlib import Path

DEPLOY = Path(__file__).parents[2] / "deploy"


def _deploy(tmp_path: Path, **env: str) -> tuple[str, str]:
    shutil.copy(DEPLOY / "deploy.sh", tmp_path)
    (tmp_path / ".env").write_text("IMAGE_TAG=old\nOTHER=1\n")
    docker = tmp_path / "bin" / "docker"
    docker.parent.mkdir()
    docker.write_text('#!/bin/sh\necho "$@" >> calls\n')
    docker.chmod(0o755)
    path = f"{docker.parent}:{os.environ['PATH']}"
    done = subprocess.run(
        ["/bin/bash", str(tmp_path / "deploy.sh")],
        env={"PATH": path, **env},
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    return (tmp_path / "calls").read_text(), done.stdout


def test_a_deploy_migrates_and_prints_a_rollback_that_does_not(tmp_path: Path) -> None:
    calls, out = _deploy(tmp_path, IMAGE_TAG="new")
    assert calls.index("alembic upgrade head") < calls.index("up -d --wait --wait-timeout")
    # An older image does not know the newer migrations, so its Alembic would fail.
    assert "Rollback: SKIP_MIGRATE=1 IMAGE_TAG=old ./deploy.sh" in out
    assert "IMAGE_TAG=new\n" in (tmp_path / ".env").read_text()


def test_a_rollback_starts_the_old_image_without_migrating(tmp_path: Path) -> None:
    calls, _ = _deploy(tmp_path, IMAGE_TAG="older", SKIP_MIGRATE="1")
    assert "alembic" not in calls
    assert "up -d --wait --wait-timeout" in calls

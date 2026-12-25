"""deploy/deploy.sh with a stand-in for docker that only writes down its arguments."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

DEPLOY = Path(__file__).parents[2] / "deploy"


MONITORING = "prometheus grafana node-exporter"
BACKUP = "30 20 * * * cd /srv/ranker && timeout 2h ./backup.sh >> backup.log 2>&1"


def _stand_in(path: Path, script: str) -> None:
    path.write_text(f"#!/bin/sh\n{script}\n")
    path.chmod(0o755)


def _run(tmp_path: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """Deploys in ``tmp_path``. ``FAIL`` is a part of the docker command that must fail."""
    shutil.copy(DEPLOY / "deploy.sh", tmp_path)
    if not (tmp_path / ".env").exists():
        (tmp_path / ".env").write_text("IMAGE_TAG=old\nOTHER=1\n")
        (tmp_path / "bin").mkdir()
    _stand_in(
        tmp_path / "bin" / "docker",
        'echo "$@" >> calls\n[ -z "$FAIL" ] || [ "$IMAGE_TAG" = "$GOOD" ] || '
        'case "$*" in *"$FAIL"*) exit 1;; esac\necho "$IMAGE_TAG $*" >> worked',
    )
    # The real one would change the crontab of whoever runs the tests.
    _stand_in(
        tmp_path / "bin" / "crontab",
        """[ -z "$CRONTAB_BROKEN" ] || { echo "permission denied" >&2; exit 1; }
if [ "$1" = -l ]; then cat cron 2>/dev/null || { echo "no crontab for me" >&2; exit 1; }
else cat > cron.new && mv cron.new cron; fi""",
    )
    return subprocess.run(
        ["/bin/bash", str(tmp_path / "deploy.sh")],
        env={"PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "IMAGE_TAG": "new", **env},
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )


def _deploy(tmp_path: Path, **env: str) -> tuple[str, str]:
    done = _run(tmp_path, **env)
    assert done.returncode == 0, done.stderr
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


def test_the_grafana_password_is_made_once_and_never_shown(tmp_path: Path) -> None:
    first = _run(tmp_path)
    file = tmp_path / "grafana.env"
    content = file.read_text()
    password = content.removeprefix("GF_SECURITY_ADMIN_PASSWORD=").strip()
    assert len(password) == 48
    assert file.stat().st_mode & 0o777 == 0o600
    second = _run(tmp_path)
    assert file.read_text() == content
    shown = first.stdout + first.stderr + second.stdout + second.stderr
    for text in (shown, (tmp_path / ".env").read_text(), (tmp_path / "calls").read_text()):
        assert password not in text
    assert "WARNING" not in shown


def test_the_memory_job_is_added_once_and_the_backup_job_stays(tmp_path: Path) -> None:
    cron = tmp_path / "cron"
    cron.write_text(f"{BACKUP}\n* * * * * cd /old && ./container-memory.sh\n")
    for _ in range(2):
        _deploy(tmp_path)
        job = f"* * * * * cd {tmp_path} && ./container-memory.sh >/dev/null 2>&1"
        assert cron.read_text().splitlines() == [BACKUP, job]


def test_the_memory_job_is_added_to_an_empty_crontab(tmp_path: Path) -> None:
    _deploy(tmp_path)
    assert (tmp_path / "cron").read_text().count("\n") == 1


def test_a_crontab_that_cannot_be_read_is_left_alone(tmp_path: Path) -> None:
    (tmp_path / "cron").write_text(f"{BACKUP}\n")
    done = _run(tmp_path, CRONTAB_BROKEN="1")
    assert done.returncode == 0 and "WARNING: monitoring" in done.stderr
    assert (tmp_path / "cron").read_text() == f"{BACKUP}\n"


@pytest.mark.parametrize("step", ["pull", "up -d --no-deps --force-recreate"])
def test_a_monitoring_failure_is_only_a_warning(tmp_path: Path, step: str) -> None:
    done = _run(tmp_path, FAIL=f"{step} {MONITORING}")
    assert done.returncode == 0
    assert "WARNING: monitoring" in done.stderr
    assert "Deployed IMAGE_TAG=new" in done.stdout
    assert "caddy reload" in (tmp_path / "calls").read_text()


@pytest.mark.parametrize("step", ["pull db api worker web caddy", "alembic", "up -d --wait --wait"])
def test_a_failure_of_the_app_stops_the_deploy(tmp_path: Path, step: str) -> None:
    done = _run(tmp_path, FAIL=step)
    assert done.returncode != 0
    assert "Deployed" not in done.stdout
    assert MONITORING not in (tmp_path / "calls").read_text()


@pytest.mark.parametrize("step", ["up -d --wait --wait-timeout", "caddy reload"])
def test_a_version_that_does_not_start_is_replaced_by_the_one_before(
    tmp_path: Path, step: str
) -> None:
    done = _run(tmp_path, FAIL=step, GOOD="old")
    assert done.returncode != 0 and "new did not start. old runs again" in done.stderr
    # Compose reads the shell's IMAGE_TAG before .env, so both must be back.
    last = (tmp_path / "worked").read_text().splitlines()[-1]
    assert last.startswith("old ") and "up -d --wait --wait-timeout" in last
    env = (tmp_path / ".env").read_text()
    assert "\nIMAGE_TAG=old\n" in env and "OTHER=1" in env
    assert (tmp_path / "calls").read_text().count("alembic") == 1


@pytest.mark.parametrize("step", ["pull db api", "alembic"])
def test_a_failure_before_the_switch_leaves_the_running_version_alone(
    tmp_path: Path, step: str
) -> None:
    done = _run(tmp_path, FAIL=step, GOOD="old")
    assert done.returncode != 0 and "old was never stopped" in done.stderr
    assert "--wait-timeout" not in (tmp_path / "calls").read_text()
    assert "\nIMAGE_TAG=old\n" in (tmp_path / ".env").read_text()


def test_nothing_is_restarted_when_the_same_version_is_deployed_again(tmp_path: Path) -> None:
    done = _run(tmp_path, FAIL="up -d --wait --wait-timeout", IMAGE_TAG="old")
    assert done.returncode != 0 and "no earlier version" in done.stderr
    assert (tmp_path / "calls").read_text().count("--wait-timeout") == 1


def test_container_memory_leaves_out_file_cache(tmp_path: Path) -> None:
    shutil.copy(DEPLOY / "container-memory.sh", tmp_path)
    (tmp_path / "bin").mkdir()
    (tmp_path / "textfile").mkdir()
    _stand_in(tmp_path / "bin" / "docker", "echo aaa db\necho bbb api\necho gone web")
    for name, used, cache in (("aaa", 900, 600), ("bbb", 300, 0)):
        group = tmp_path / "groups" / f"docker-{name}.scope"
        group.mkdir(parents=True)
        (group / "memory.current").write_text(f"{used}\n")
        (group / "memory.stat").write_text(f"anon 1\ninactive_file {cache}\n")
    subprocess.run(
        ["/bin/bash", str(tmp_path / "container-memory.sh")],
        env={
            "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}",
            "CGROUP_ROOT": str(tmp_path / "groups"),
        },
        check=True,
    )
    [out] = (tmp_path / "textfile").iterdir()  # no temporary file is left
    assert out.stat().st_mode & 0o777 == 0o644  # node-exporter runs as another user
    values = [line for line in out.read_text().splitlines() if not line.startswith("#")]
    assert values == [
        'container_memory_bytes{name="db"} 300',
        'container_memory_bytes{name="api"} 300',
    ]


@pytest.mark.skipif(not shutil.which("docker"), reason="needs docker compose")
@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("mem_limit: 192m", "mem_limit: 512m"),
        ("    mem_limit: 32m\n", ""),
        ("- /proc:/host/proc:ro", "- /var/run/docker.sock:/s:ro"),
        ("    mem_limit: 32m\n", "    mem_limit: 32m\n    privileged: true\n"),
        ("    mem_limit: 32m\n", "    mem_limit: 32m\n    ports: ['9100:9100']\n"),
    ],
)
def test_the_compose_check_finds_unsafe_changes(tmp_path: Path, old: str, new: str) -> None:
    shutil.copy(DEPLOY / "check-prod-ports.sh", tmp_path)
    compose = (DEPLOY / "compose.prod.yaml").read_text()
    assert old in compose
    file = tmp_path / "compose.prod.yaml"
    for content, passes in ((compose, True), (compose.replace(old, new), False)):
        file.write_text(content)
        done = subprocess.run(
            ["/bin/bash", str(tmp_path / "check-prod-ports.sh")], capture_output=True, check=False
        )
        assert (done.returncode == 0) is passes, done.stderr

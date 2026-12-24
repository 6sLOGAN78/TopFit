"""deploy/backup.sh, deploy/backup-repo/retention.yml and deploy/restore-drill.sh (OPS-07).

No network and no real key: a stub GitHub API runs on localhost, and `age` runs in a throwaway
container built from ubuntu:24.04, the server's OS. The full rehearsal at the end needs the api
image in BACKUP_TEST_API_IMAGE. `make backup-test` and CI's backup-rehearsal job set it.
"""

import asyncio
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from ranker.settings import get_settings
from tests.conftest import BACKEND_DIR, PG_IMAGE
from tests.fixtures.search.jobs_seed import seed_bulk

DEPLOY = BACKEND_DIR.parent / "deploy"
CI_YML = BACKEND_DIR.parent / ".github/workflows/ci.yml"
API_IMAGE = os.environ.get("BACKUP_TEST_API_IMAGE", "")
TOKEN = "github_pat_CANARYTOKEN0123456789"
SECRET = "canary-session-secret-" + "z" * 42
COMPLETE = ("db.dump.age", "manifest.json", "session-secret.age")
TAG = re.compile(r"backup-\d{8}T\d{6}Z")
TOOLS_DOCKERFILE = b"""FROM ubuntu:24.04
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends age cron jq
"""


def sh(*args: str | Path, **kwargs: Any) -> subprocess.CompletedProcess[str]:
    kwargs = {"check": True, "capture_output": True, "text": True, "timeout": 300} | kwargs
    return subprocess.run([str(a) for a in args], **kwargs)


def which(tool: str) -> str:
    """A missing tool is a skip on a laptop and a failure in CI."""
    path = shutil.which(tool)
    if path is None:
        reason = f"{tool} is not installed"
        if os.environ.get("CI"):
            pytest.fail(reason)
        pytest.skip(reason)
    return path


def executable(path: Path, content: str) -> None:
    path.write_text(content)
    path.chmod(0o755)


# --- stub GitHub -------------------------------------------------------------------------------


class GitHub:
    """The five release endpoints the scripts use. `fault` breaks one of them."""

    def __init__(self) -> None:
        self.releases: list[dict[str, Any]] = []
        self.blobs: dict[tuple[int, str], bytes] = {}
        self.deleted_tags: list[str] = []
        self.requests: list[str] = []
        self.unauthorised = 0
        self.fault = ""
        self.next_id = 1
        self.lock = Lock()
        self.url = ""

    def add(self, tag: str, age: timedelta, *, draft: bool = False, **changes: Any) -> int:
        """Seed a release. `changes` may replace its asset list."""
        when = (datetime.now(UTC) - age).strftime("%Y-%m-%dT%H:%M:%SZ")
        release = {
            "id": self.next_id,
            "tag_name": tag,
            "draft": draft,
            # GitHub's created_at is the date of the tagged commit, so it must not be used.
            "created_at": "2020-01-01T00:00:00Z",
            "published_at": None if draft else when,
            "assets": [{"name": n, "size": 10, "state": "uploaded"} for n in COMPLETE],
        } | changes
        self.next_id += 1
        self.releases.append(release)
        return release["id"]

    def tags(self) -> set[str]:
        return {r["tag_name"] for r in self.releases}

    def handle(
        self, method: str, path: str, query: dict[str, list[str]], body: bytes
    ) -> tuple[int, Any]:
        release_id = int(m[1]) if (m := re.search(r"/releases/(\d+)", path)) else 0
        found = [r for r in self.releases if r["id"] == release_id]
        if method == "GET" and path.endswith("/releases"):
            page, size = int(query["page"][0]), int(query["per_page"][0])
            shown = self.releases
            if self.fault == "list":
                return 500, {"message": "boom"}
            if self.fault == "new release not listed yet":
                shown = shown[:-1]
            return 200, shown[(page - 1) * size : page * size]
        if method == "POST" and path.endswith("/releases"):
            if self.fault == "create":
                return 422, {"message": "Repository is empty."}
            body_json = json.loads(body)
            self.add(body_json["tag_name"], timedelta(0), draft=body_json["draft"], assets=[])
            release = self.releases[-1]
            url = f"{self.url}/upload/repos/o/r/releases/{release['id']}/assets{{?name,label}}"
            return 201, release | {"upload_url": url}
        if method == "DELETE" and "/git/refs/tags/" in path:
            self.deleted_tags.append(path.rsplit("/", 1)[1])
            return 204, None
        if not found:
            return 404, {"message": "Not Found"}
        release = found[0]
        if method == "POST" and path.endswith("/assets"):
            return self.upload(release, query["name"][0], body)
        if method == "GET":
            return 200, release
        if method == "PATCH":
            if self.fault == "publish":
                return 400, {"message": "no"}
            release["draft"] = json.loads(body)["draft"]
            release["published_at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            return 200, release
        if self.fault == "delete":
            return 403, {"message": "Forbidden"}
        self.releases.remove(release)
        return 204, None

    def upload(self, release: dict[str, Any], name: str, body: bytes) -> tuple[int, Any]:
        last = name == "manifest.json"
        if self.fault == "upload" and last:
            return 400, {"message": "bad upload"}
        if self.fault == "truncated upload" and name == "db.dump.age":
            body = body[:-1]
        if self.fault == "damaged upload" and name == "db.dump.age":
            body = body[:-1] + bytes([body[-1] ^ 1])
        asset = {
            "name": name,
            "size": len(body),
            "state": "starter" if self.fault == "unfinished upload" and last else "uploaded",
            "digest": None
            if self.fault in {"no digests", "truncated upload"}
            else "sha256:" + hashlib.sha256(body).hexdigest(),
        }
        release["assets"].append(asset)
        self.blobs[release["id"], name] = body
        return 201, asset


@pytest.fixture
def github() -> Iterator[GitHub]:
    state = GitHub()

    class Handler(BaseHTTPRequestHandler):
        def respond(self) -> None:
            url = urlsplit(self.path)
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            with state.lock:
                state.requests.append(f"{self.command} {url.path}")
                if self.headers.get("Authorization") == f"Bearer {TOKEN}":
                    code, answer = state.handle(self.command, url.path, parse_qs(url.query), body)
                else:
                    state.unauthorised += 1
                    code, answer = 401, {"message": "Bad credentials"}
            payload = b"" if answer is None else json.dumps(answer).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        do_GET = do_POST = do_PATCH = do_DELETE = respond

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state.url = f"http://127.0.0.1:{server.server_address[1]}"
    Thread(target=server.serve_forever, daemon=True).start()
    yield state
    server.shutdown()
    server.server_close()


# --- the server's folder -----------------------------------------------------------------------


@pytest.fixture(scope="session")
def tools_image() -> str:
    """ubuntu:24.04 with the distribution's age, so nothing is installed on this machine."""
    tag = "ranker-backup-test-tools"
    sh(which("docker"), "build", "-q", "-t", tag, "-", input=TOOLS_DOCKERFILE, text=False)
    return tag


@pytest.fixture(scope="session")
def age_bin(tools_image: str, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A folder with an `age` command that runs in the container. Files must be under tmp."""
    folder = tmp_path_factory.mktemp("age-bin")
    base = tmp_path_factory.getbasetemp()
    run = f"exec {which('docker')} run --rm -i --network none -u {os.getuid()} -v {base}:{base}"
    for tool in ("age", "age-keygen"):
        executable(folder / tool, f'#!/bin/sh\n{run} {tools_image} {tool} "$@"\n')
    return folder


@pytest.fixture(scope="session")
def identity(age_bin: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("keys") / "throwaway.key"
    path.write_text(sh(age_bin / "age-keygen").stdout)
    return path


def public_key(identity: Path) -> str:
    match = re.search(r"age1[0-9a-z]+", identity.read_text())
    assert match
    return match[0]


FAKE_DOCKER = r"""#!/bin/bash
# Stands in for `docker compose exec -T db sh -c COMMAND`.
last="${!#}"
case "$last" in
  *psql*) [ "$FAKE" != psql ] || exit 1
    bytes=1000; [ "$FAKE" != disk ] || bytes=9000000000000000
    echo '{"alembic_revision":"0014","server_version":"18.7","database_bytes":'$bytes',
      "row_counts":{"jobs":100,"users":5,"search_logs":7}}' ;;
  *pg_restore*) if [ "$FAKE" = check ]; then head -c 10 > /dev/null; exit 1; fi; cat > /dev/null ;;
  *pg_dump*) head -c 100000 /dev/zero | tr '\0' 'P'
    if [ "$FAKE" = dump ]; then echo "pg_dump: error: connection lost" >&2; exit 1; fi
    if [ "$FAKE" = block ]; then
      touch "$BLOCK.started"
      until [ -e "$BLOCK" ]; do sleep 0.1; done
    fi
    echo END ;;
  *) echo "unexpected: $*" >&2; exit 99 ;;
esac
"""


class Server:
    """A copy of /srv/ranker with a fake database and the stub GitHub."""

    def __init__(self, root: Path, github: GitHub, age_bin: Path, identity: Path) -> None:
        self.dir = root / "srv"
        self.bin = root / "bin"
        self.log = root / "commands.log"
        self.age_bin, self.identity = age_bin, identity
        self.dir.mkdir()
        self.bin.mkdir()
        self.dir.chmod(0o750)
        shutil.copy(DEPLOY / "backup.sh", self.dir)
        (self.dir / ".env").write_text(f"POSTGRES_PASSWORD=canary-db\nSESSION_SECRET={SECRET}\n")
        self.config()
        executable(self.bin / "docker", FAKE_DOCKER)
        self.env = {
            "PATH": f"{self.bin}:{age_bin}:/usr/bin:/bin",
            "HOME": str(root),
            "GITHUB_API_URL": github.url,
            "BLOCK": str(root / "go"),
        }

    def config(self, *, mode: int = 0o600, **changes: str) -> None:
        values = {"BACKUP_REPO": "o/r", "BACKUP_TOKEN": TOKEN}
        values |= {"AGE_RECIPIENT": public_key(self.identity)} | changes
        path = self.dir / "backup.env"
        path.write_text("".join(f"{k}={v}\n" for k, v in values.items()))
        path.chmod(mode)

    def start(self, fake: str = "") -> subprocess.Popen[str]:
        return subprocess.Popen(
            ["./backup.sh"],
            cwd=self.dir,
            env=self.env | {"FAKE": fake},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )

    def run(self, fake: str = "") -> tuple[int, str]:
        process = self.start(fake)
        output, _ = process.communicate(timeout=120)
        return process.returncode, output

    def leftovers(self) -> set[str]:
        expected = {"backup.sh", ".env", "backup.env", "compose.prod.yaml", ".backup.lock"}
        return {p.name for p in self.dir.iterdir()} - expected


@pytest.fixture
def server(tmp_path: Path, github: GitHub, age_bin: Path, identity: Path) -> Server:
    for tool in ("jq", "flock", "curl"):
        which(tool)
    return Server(tmp_path, github, age_bin, identity)


def decrypt(server: Server, name: str, data: bytes) -> bytes:
    path = server.dir.parent / name
    path.write_bytes(data)
    age = server.age_bin / "age"
    return sh(age, "-d", "-i", server.identity, path, text=False).stdout  # pyright: ignore[reportReturnType]


# --- backup.sh ---------------------------------------------------------------------------------


def test_backup_is_complete_and_only_the_key_owner_can_read_it(
    server: Server, github: GitHub
) -> None:
    code, output = server.run()
    assert code == 0, output
    assert re.search(r"backup ok utc=\S+ tag=backup-\S+ dump_bytes=\d+ pruned=0", output)

    [release] = github.releases
    assert TAG.fullmatch(release["tag_name"])
    assert not release["draft"]
    files = {name: github.blobs[release["id"], name] for name in COMPLETE}
    assert {a["name"] for a in release["assets"]} == set(COMPLETE)
    assert decrypt(server, "dump", files["db.dump.age"]) == b"P" * 100000 + b"END\n"
    # Only SESSION_SECRET is taken from .env.
    secret = decrypt(server, "secret", files["session-secret.age"])
    assert secret.decode() == f"SESSION_SECRET={SECRET}\n"

    manifest = json.loads(files["manifest.json"])
    assert manifest["alembic_revision"] == "0014"
    assert manifest["server_version"] == "18.7"
    assert manifest["row_counts"] == {"jobs": 100, "users": 5, "search_logs": 7}
    assert datetime.fromisoformat(manifest["created_at"]) > datetime.now(UTC) - timedelta(minutes=5)
    for name in ("db.dump.age", "session-secret.age"):
        expected = {"sha256": hashlib.sha256(files[name]).hexdigest(), "bytes": len(files[name])}
        assert manifest["files"][name] == expected
    assert server.leftovers() == set()


def test_token_and_secret_stay_out_of_arguments_environment_and_output(
    server: Server, github: GitHub
) -> None:
    tools = ("curl", "jq", "sed", "tee", "grep", "tail", "tr", "sha256sum", "cat", "age", "docker")
    for tool in tools:
        real = shutil.which(tool, path=server.env["PATH"])
        assert real
        if tool == "docker":
            shutil.move(real, real := str(server.bin / "real-docker"))
        log = f"{{ printf '%s ' {tool} \"$@\"; echo; env; }} >> {server.log}"
        executable(server.bin / tool, f'#!/bin/bash\n{log}\nexec {real} "$@"\n')
    code, output = server.run()
    assert code == 0, output
    log = server.log.read_text()
    assert "curl -sS -X PATCH" in log  # the wrappers were really used
    assert github.unauthorised == 0
    for canary in (TOKEN, SECRET, "canary-db"):
        assert canary not in log
        assert canary not in output


@pytest.mark.parametrize("fake", ["psql", "disk", "dump", "check"])
def test_database_failure_uploads_nothing(server: Server, github: GitHub, fake: str) -> None:
    code, output = server.run(fake)
    assert code != 0
    assert "backup FAILED" in output
    assert "backup ok" not in output
    assert github.requests == []
    assert server.leftovers() == set()


@pytest.mark.parametrize(
    ("script", "message"),
    [
        ("head -c 100 > /dev/null; exit 1", "step=dump"),
        ("cat > /dev/null; exit 1", "step=dump"),
        ("cat > /dev/null; truncate -s 2G /proc/self/fd/1", "over the 2040109465 limit"),
    ],
    ids=["age dies early", "age fails at the end", "dump over 1.9 GiB"],
)
def test_encryption_failure_uploads_nothing(
    server: Server, github: GitHub, script: str, message: str
) -> None:
    executable(server.bin / "age", f"#!/bin/bash\n{script}\n")
    code, output = server.run()
    assert code != 0
    assert message in output
    assert github.requests == []
    assert server.leftovers() == set()


@pytest.mark.parametrize(
    "fault",
    ["create", "upload", "truncated upload", "damaged upload", "unfinished upload", "publish"],
)
def test_upload_failure_leaves_no_release(server: Server, github: GitHub, fault: str) -> None:
    old = github.add("backup-20200101T000000Z", timedelta(days=99))
    github.fault = fault
    code, output = server.run()
    assert code != 0
    assert "backup FAILED" in output
    assert [r["id"] for r in github.releases] == [old]
    assert server.leftovers() == set()
    if fault == "create":
        assert "Repository is empty." in output


def test_missing_digest_falls_back_to_the_size_check(server: Server, github: GitHub) -> None:
    github.fault = "no digests"
    code, output = server.run()
    assert code == 0, output


def test_unreachable_github_fails(server: Server, github: GitHub) -> None:
    server.env["GITHUB_API_URL"] = "http://127.0.0.1:9"
    code, output = server.run()
    assert code != 0
    assert "step=upload" in output
    assert server.leftovers() == set()


def test_draft_that_cannot_be_deleted_never_counts(server: Server, github: GitHub) -> None:
    executable(
        server.bin / "curl",
        '#!/bin/bash\n[[ "$*" != *"-X DELETE"* && "$*" != *"name=manifest.json"* ]] || exit 7\n'
        f'exec {which("curl")} "$@"\n',
    )
    code, output = server.run()
    assert code != 0
    assert "does not count as a backup" in output
    assert [r["draft"] for r in github.releases] == [True]
    assert server.leftovers() == set()
    code, output = retention(github)
    assert code != 0
    assert "There is no complete backup" in output


@pytest.mark.parametrize(
    "changes",
    [
        {"mode": 0o640},
        {"mode": 0o604},
        {"BACKUP_TOKEN": ""},
        {"BACKUP_REPO": "../other"},
        {"AGE_RECIPIENT": ""},
        {"AGE_RECIPIENT": "AGE-SECRET-KEY-1CANARYPRIVATE"},
    ],
    ids=str,
)
def test_bad_configuration_is_refused(
    server: Server, github: GitHub, changes: dict[str, Any]
) -> None:
    server.config(**changes)
    code, output = server.run()
    assert code != 0
    assert "step=config" in output
    assert "CANARYPRIVATE" not in output
    assert github.requests == []
    assert server.leftovers() == set()


def test_missing_configuration_or_session_secret_is_refused(server: Server) -> None:
    (server.dir / ".env").write_text("SESSION_SECRET=\n")
    code, output = server.run()
    assert code != 0
    assert "SESSION_SECRET is missing" in output
    (server.dir / "backup.env").unlink()
    code, output = server.run()
    assert code != 0
    assert "backup.env is missing" in output


def wait_for(path: Path) -> None:
    deadline = time.monotonic() + 60
    while not path.exists():
        assert time.monotonic() < deadline
        time.sleep(0.05)


def test_second_run_does_nothing(server: Server, github: GitHub) -> None:
    first = server.start("block")
    wait_for(Path(server.env["BLOCK"] + ".started"))
    code, output = server.run()
    assert code != 0
    assert "another backup is running; nothing done" in output
    assert github.requests == []
    Path(server.env["BLOCK"]).touch()
    output, _ = first.communicate(timeout=120)
    assert first.returncode == 0, output
    assert len(github.releases) == 1


def test_killed_run_leaves_no_files_and_the_next_one_works(server: Server, github: GitHub) -> None:
    process = server.start("block")
    wait_for(Path(server.env["BLOCK"] + ".started"))
    os.killpg(process.pid, signal.SIGTERM)  # what `timeout` in the cron entry does
    process.communicate(timeout=60)
    assert process.returncode != 0
    assert server.leftovers() == set()
    assert github.requests == []

    # SIGKILL gives no chance to clean up, so the next run does it.
    (server.dir / ".backup-tmp").mkdir()
    (server.dir / ".backup-tmp/db.dump.age").write_text("old")
    code, output = server.run()
    assert code == 0, output
    assert server.leftovers() == set()


# --- pruning and the freshness alert -----------------------------------------------------------


def retention(github: GitHub) -> tuple[int, str]:
    """Run the workflow's own script, as GitHub would."""
    workflow = yaml.safe_load((DEPLOY / "backup-repo/retention.yml").read_text())
    [step] = workflow["jobs"]["retention"]["steps"]
    env = {k: v for k, v in step["env"].items() if k != "TOKEN"} | {
        "TOKEN": TOKEN,
        "PATH": os.environ["PATH"],
        "GITHUB_API_URL": github.url,
        "GITHUB_REPOSITORY": "o/r",
    }
    done = sh("bash", "-c", step["run"], env=env, check=False, stderr=subprocess.STDOUT,
              capture_output=False, stdout=subprocess.PIPE)  # fmt: skip
    assert TOKEN not in done.stdout
    return done.returncode, done.stdout


DAY = timedelta(days=1)
PARTIAL = [{"name": "db.dump.age", "size": 10, "state": "uploaded"}]
UNFINISHED = [{"name": n, "size": 10, "state": "starter"} for n in COMPLETE]


def seed_mixed_releases(github: GitHub) -> None:
    github.add("backup-20260101T203000Z", 40 * DAY)
    github.add("backup-20260102T203000Z", 31 * DAY)
    github.add("backup-20260103T203000Z", 29 * DAY)
    github.add("backup-20260104T203000Z", 50 * DAY, draft=True)  # its tag gives the age
    github.add("v1.0", 400 * DAY)
    github.add("notes-backup-1", 400 * DAY)


MIXED_KEPT = {"backup-20260103T203000Z", "v1.0", "notes-backup-1"}


def test_backup_prunes_only_old_backups(server: Server, github: GitHub) -> None:
    seed_mixed_releases(github)
    code, output = server.run()
    assert code == 0, output
    assert "pruned=3" in output
    assert MIXED_KEPT < github.tags()
    assert len(github.releases) == 4
    # A draft has no git tag to delete.
    assert github.deleted_tags == ["backup-20260101T203000Z", "backup-20260102T203000Z"]


def test_retention_prunes_only_old_backups(github: GitHub) -> None:
    seed_mixed_releases(github)
    github.add("backup-20260105T203000Z", timedelta(hours=13))
    code, output = retention(github)
    assert code == 0, output
    assert github.tags() == MIXED_KEPT | {"backup-20260105T203000Z"}


def seed_stopped_backups(github: GitHub) -> None:
    """The newest complete backup is 45 days old; newer ones are all incomplete."""
    github.add("backup-20260101T203000Z", 60 * DAY)
    github.add("backup-20260116T203000Z", 45 * DAY)
    github.add("backup-20260121T203000Z", 40 * DAY, assets=PARTIAL)
    github.add("backup-20260122T203000Z", 5 * DAY, assets=UNFINISHED)
    github.add(f"backup-{datetime.now(UTC):%Y%m%d}T000000Z", timedelta(0), draft=True)


def test_newest_complete_backup_is_kept_however_old(server: Server, github: GitHub) -> None:
    seed_stopped_backups(github)
    code, output = retention(github)
    assert code != 0
    assert "over 36 hours old" in output
    kept = github.tags()
    assert "backup-20260116T203000Z" in kept
    assert "backup-20260101T203000Z" not in kept
    assert "backup-20260121T203000Z" not in kept
    assert len(kept) == 3

    # The same rule in backup.sh, when GitHub does not list the new release yet.
    github.releases.clear()
    seed_stopped_backups(github)
    github.fault = "new release not listed yet"
    code, output = server.run()
    assert code == 0, output
    assert kept <= github.tags()
    assert len(github.releases) == 4


def test_nothing_is_deleted_without_a_complete_backup(server: Server, github: GitHub) -> None:
    github.add("backup-20260101T203000Z", 60 * DAY, assets=PARTIAL)
    code, output = retention(github)
    assert code != 0
    assert "There is no complete backup" in output
    assert len(github.releases) == 1

    github.fault = "new release not listed yet"
    code, output = server.run()
    assert code != 0
    assert "no complete backup is listed" in output
    assert len(github.releases) == 2  # the new backup stays


@pytest.mark.parametrize(("hours", "ok"), [(13, True), (35, True), (36.75, False), (900, False)])
def test_freshness_alert(github: GitHub, hours: float, ok: bool) -> None:
    github.add("backup-20260101T203000Z", timedelta(hours=hours))
    code, _ = retention(github)
    assert (code == 0) is ok
    assert len(github.releases) == 1


def test_empty_repository_fails_the_freshness_check(github: GitHub) -> None:
    code, _ = retention(github)
    assert code != 0


def test_pruning_reads_every_page(server: Server, github: GitHub) -> None:
    for n in range(150):
        github.add(f"note-{n}", DAY)
    github.add("backup-20260101T203000Z", 31 * DAY)
    code, output = server.run()
    assert code == 0, output
    assert "pruned=1" in output
    github.add("backup-20260102T203000Z", 31 * DAY)
    code, output = retention(github)
    assert code == 0, output
    assert "backup-20260102T203000Z" not in github.tags()


@pytest.mark.parametrize("fault", ["list", "delete"])
def test_prune_failure_is_reported_but_keeps_the_new_backup(
    server: Server, github: GitHub, fault: str
) -> None:
    github.add("backup-20260101T203000Z", 31 * DAY)
    github.fault = fault
    code, output = server.run()
    assert code != 0
    assert "is safe" in output
    assert [r["draft"] for r in github.releases] == [False, False]
    code, _ = retention(github)
    assert code != 0


# --- wiring ------------------------------------------------------------------------------------


def test_both_deploy_paths_copy_the_script() -> None:
    ci = yaml.safe_load(CI_YML.read_text())
    steps = {s.get("name"): s for s in ci["jobs"]["deploy"]["steps"]}
    assert "deploy/backup.sh" in steps["Copy deploy files"]["run"]
    # A server without backup.env or age must still deploy: the job never runs a backup.
    assert "backup" not in steps["Deploy"]["run"].replace("measure-memory.sh backup.sh &&", "")
    assert "backup.sh" not in (DEPLOY / "deploy.sh").read_text()
    makefile = (BACKEND_DIR.parent / "Makefile").read_text()
    assert re.search(r"scp .*deploy/backup\.sh", makefile)


def test_make_deploy_copies_the_same_files_as_ci() -> None:
    steps = yaml.safe_load(CI_YML.read_text())["jobs"]["deploy"]["steps"]
    copy = next(s["run"] for s in steps if s.get("name") == "Copy deploy files")
    makefile = (BACKEND_DIR.parent / "Makefile").read_text()
    by_hand = next(line for line in makefile.splitlines() if "scp " in line)
    assert set(re.findall(r"deploy/[\w.-]+", by_hand)) == set(re.findall(r"deploy/[\w.-]+", copy))


def test_ci_rehearsal_blocks_deploys_and_has_no_registry_access() -> None:
    jobs = yaml.safe_load(CI_YML.read_text())["jobs"]
    job = jobs["backup-rehearsal"]
    assert "backup-rehearsal" in jobs["images"]["needs"]
    assert "images" in jobs["deploy"]["needs"]
    assert job["permissions"] == {"contents": "read"}
    assert "secrets." not in json.dumps(job)
    assert "login" not in json.dumps(job)
    step = next(s for s in job["steps"] if s.get("name") == "Backup and restore rehearsal")
    assert step["env"]["BACKUP_TEST_API_IMAGE"] == "ranker-api:rehearsal"
    assert "backup" not in json.dumps(jobs["images"]["steps"])


def test_drill_uses_the_production_database_image() -> None:
    compose = yaml.safe_load((DEPLOY / "compose.prod.yaml").read_text())
    image = compose["services"]["db"]["image"]
    assert f"DB_IMAGE={image} " in (DEPLOY / "restore-drill.sh").read_text()


def test_drill_containers_are_confined() -> None:
    script = (DEPLOY / "restore-drill.sh").read_text()
    assert "docker network create --internal " in script
    assert "--security-opt no-new-privileges --cap-drop ALL" in script
    assert script.count("docker run ") == script.count('"${CONFINED[@]}"') == 2
    # No published port, host folder, Docker socket or superuser restore.
    assert not re.search(r"--privileged|docker\.sock| -p | --publish", script)
    assert re.findall(r" -v (\S+:\S+)", script) == ['"$run:/var/lib/postgresql"']
    assert "--no-comments -U ranker" in script


def test_example_configuration_has_no_values() -> None:
    lines = (DEPLOY / "backup.env.example").read_text().splitlines()
    settings = [line for line in lines if not line.startswith("#") and line]
    assert settings == ["BACKUP_REPO=", "BACKUP_TOKEN=", "AGE_RECIPIENT="]


def test_bootstrap_installs_cron_only_with_backup_env(tools_image: str) -> None:
    script = (DEPLOY / "bootstrap.sh").read_text()
    block = script[script.index('echo "== backup cron =="') : script.index('echo "== summary =="')]
    steps = f"""set -euo pipefail
useradd -m deploy; mkdir -p /srv/ranker
({block}); crontab -u deploy -l 2>/dev/null || echo NO-CRONTAB
echo '5 5 * * * other' | crontab -u deploy -; touch /srv/ranker/backup.env
({block}); ({block}); crontab -u deploy -l"""
    output = sh("docker", "run", "--rm", "-i", "--network", "none", tools_image, "bash",
                input=steps).stdout  # fmt: skip
    before, after = output.split("NO-CRONTAB")
    assert "20" not in before
    entry = "30 20 * * * cd /srv/ranker && timeout 2h ./backup.sh >> backup.log 2>&1"
    assert [line for line in after.splitlines() if "* * *" in line] == ["5 5 * * * other", entry]


# --- restore-drill.sh --------------------------------------------------------------------------


def test_drill_refuses_to_run_on_the_production_server(tools_image: str) -> None:
    done = sh("docker", "run", "--rm", "--network", "none", "-v", f"{DEPLOY}:/d:ro", tools_image,
              "bash", "-c", "mkdir /srv/ranker && /d/restore-drill.sh --backup x --image x "
              "--identity x", check=False)  # fmt: skip
    assert done.returncode == 1
    assert "production server" in done.stderr


GOOD_MANIFEST = {
    "format": 1,
    "created_at": "2026-12-23T20:30:00Z",
    "alembic_revision": "0014",
    "server_version": "18.7 (Debian 18.7-1.pgdg13+2)",
    "database_bytes": 1000,
    "row_counts": {"jobs": 5, "users": 5, "search_logs": 5},
}
# Answers every database question of the drill, so a bad manifest would reach the comparisons.
DRILL_DOCKER = """#!/bin/bash
echo "$*" >> "$DOCKER_LOG"
case "$*" in
  *version_num*) echo 0014 ;;
  *count*) echo 5 ;;
  *pg_restore*) cat > /dev/null ;;
esac
"""


def drill_with_manifest(
    server: Server, root: Path, write: Callable[[dict[str, Any], str], str]
) -> tuple[subprocess.CompletedProcess[str], bool]:
    """Run the drill against a fake Docker. `write` gets a valid manifest and a value that runs
    a command if bash evaluates it. Returns the run and whether that command was executed."""
    executable(server.bin / "docker", DRILL_DOCKER)
    folder, pwned, log = root / "backup", root / "PWNED", root / "docker.log"
    folder.mkdir()
    log.touch()
    files: dict[str, Any] = {}
    for name, content in (("db.dump.age", b"dump"), ("session-secret.age", b"SESSION_SECRET=x")):
        path = folder / name
        with path.open("wb") as out:
            subprocess.run(
                [server.age_bin / "age", "-r", public_key(server.identity)],
                input=content,
                stdout=out,
                check=True,
            )
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        files[name] = {"sha256": digest, "bytes": path.stat().st_size}
    manifest = json.loads(json.dumps(GOOD_MANIFEST | {"files": files}))
    # `expected` is set in the script, so its subscript is evaluated even under `set -u`.
    (folder / "manifest.json").write_text(write(manifest, f"expected[$(touch {pwned})]"))
    done = sh(
        *(DEPLOY / "restore-drill.sh", "--backup", folder, "--image", "x"),
        *("--identity", server.identity),
        env=server.env | {"DOCKER_LOG": str(log)},
        check=False,
    )
    started = re.search(r"^(run|network create|volume create)", log.read_text(), re.M)
    refused = re.search("the manifest is not valid|is missing or empty", done.stderr)
    assert bool(started) is not bool(refused)
    return done, pwned.exists()


def test_drill_accepts_the_valid_manifest(server: Server, tmp_path: Path) -> None:
    """Keeps the tests below honest: without an attack, the same input gets past the counts."""
    done, _ = drill_with_manifest(server, tmp_path, lambda good, _: json.dumps(good))
    assert "search_logs: 5 rows, manifest 5" in done.stdout
    assert "DRILL FAILED at: start the app" in done.stderr


FIELDS: list[tuple[str, ...]] = [
    ("row_counts", "jobs"),
    ("row_counts", "users"),
    ("row_counts", "search_logs"),
    ("files", "db.dump.age", "bytes"),
    ("files", "db.dump.age", "sha256"),
    ("alembic_revision",),
    ("created_at",),
    ("server_version",),
]


def with_value(manifest: dict[str, Any], field: tuple[str, ...], value: Any) -> dict[str, Any]:
    changed = json.loads(json.dumps(manifest))
    target = changed
    for part in field[:-1]:
        target = target[part]
    target[field[-1]] = value
    return changed


@pytest.mark.parametrize("field", FIELDS, ids=".".join)
def test_drill_never_runs_what_a_manifest_says(
    server: Server, tmp_path: Path, field: tuple[str, ...]
) -> None:
    done, executed = drill_with_manifest(
        server, tmp_path, lambda good, bad: json.dumps(with_value(good, field, bad))
    )
    assert not executed
    assert "the manifest is not valid" in done.stderr


JOBS = ("row_counts", "jobs")


@pytest.mark.parametrize(
    "write",
    [
        lambda good, bad: json.dumps(with_value(good, JOBS, bad)) + "\n" + json.dumps(good),
        # Without readable checksums only the valid document answers the checksum comparison, and
        # "+" joins the two row counts into one expression.
        lambda good, bad: (
            json.dumps(with_value(good, JOBS, bad + "+") | {"files": 5}) + "\n" + json.dumps(good)
        ),
        lambda good, bad: json.dumps(good) + "\n" + json.dumps(with_value(good, JOBS, bad)),
        lambda good, _: json.dumps(good) * 2,
        lambda good, _: "[" + json.dumps(good) + "]",
        lambda good, _: "",
        lambda good, _: "\n",
        lambda good, bad: json.dumps(good).replace('"jobs": 5', f'"jobs": 5, "jobs": "{bad}"'),
    ],
    ids=[
        "hostile then valid",
        "hostile without files then valid",
        "valid then hostile",
        "valid twice",
        "in a list",
        "empty",
        "blank",
        "duplicate key, hostile last",
    ],
)
def test_drill_takes_exactly_one_manifest(
    server: Server, tmp_path: Path, write: Callable[[dict[str, Any], str], str]
) -> None:
    done, executed = drill_with_manifest(server, tmp_path, write)
    assert not executed
    assert done.returncode != 0
    assert re.search("the manifest is not valid|manifest.json is missing or empty", done.stderr)


def test_drill_uses_the_value_it_checked_when_a_key_is_repeated(
    server: Server, tmp_path: Path
) -> None:
    def write(good: dict[str, Any], bad: str) -> str:
        return json.dumps(good).replace('"jobs": 5', f'"jobs": "{bad}", "jobs": 5')

    done, executed = drill_with_manifest(server, tmp_path, write)
    assert not executed
    assert "jobs: 5 rows, manifest 5" in done.stdout


class Rehearsal:
    """A synthetic production stack, backed up by backup.sh through the real `docker compose`."""

    def __init__(self, root: Path, identity: Path, env: dict[str, str]) -> None:
        self.root, self.identity, self.env = root, identity, env
        self.backup = root / "backup"

    def copy(self, name: str) -> Path:
        return Path(shutil.copytree(self.backup, self.root / name))

    def drill(self, folder: Path, identity: Path | None = None) -> tuple[int, str]:
        done = sh(
            *(DEPLOY / "restore-drill.sh", "--backup", folder, "--image", API_IMAGE),
            *("--identity", identity or self.identity),
            **{"env": self.env, "check": False, "timeout": 600, "capture_output": False},
            **{"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT},
        )
        assert SECRET not in done.stdout
        assert "AGE-SECRET-KEY" not in done.stdout
        return done.returncode, done.stdout


async def _seed(url: str) -> None:
    engine = create_async_engine(url)
    try:
        await seed_bulk(engine, 1500)
        async with engine.begin() as conn:
            await conn.execute(text("INSERT INTO users SELECT FROM generate_series(1, 40)"))
            await conn.execute(
                text(
                    "INSERT INTO search_logs (query_text, pipeline_version, results, latency_ms) "
                    "SELECT 'CANARY-QUERY ' || n, 'test', '[]', 5 FROM generate_series(1, 300) n"
                )
            )
    finally:
        await engine.dispose()


@pytest.fixture(scope="module")
def rehearsal(
    age_bin: Path, identity: Path, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Callable[[GitHub], Rehearsal]]:
    if not API_IMAGE:
        pytest.skip("needs the api image: run `make backup-test` (CI: backup-rehearsal job)")
    root = tmp_path_factory.mktemp("rehearsal")
    project = f"ranker-backup-test-{uuid.uuid4().hex[:12]}"
    server_dir = root / "srv"
    server_dir.mkdir()
    shutil.copy(DEPLOY / "backup.sh", server_dir)
    # "unless-stopped" would bring the database back after a reboot in the middle of a test.
    compose_file = (DEPLOY / "compose.prod.yaml").read_text()
    (server_dir / "compose.prod.yaml").write_text(
        compose_file.replace("restart: unless-stopped", 'restart: "no"')
    )
    (server_dir / ".env").write_text(
        f"COMPOSE_PROJECT_NAME={project}\nPOSTGRES_USER=ranker\nPOSTGRES_DB=ranker\n"
        f"POSTGRES_PASSWORD=synthetic\nSESSION_SECRET={SECRET}\nGHCR_OWNER=x\n"
        "PUBLIC_HOSTNAME=h\nACME_EMAIL=e\n"
    )
    config = server_dir / "backup.env"
    config.write_text(
        f"BACKUP_REPO=o/r\nBACKUP_TOKEN={TOKEN}\nAGE_RECIPIENT={public_key(identity)}\n"
    )
    config.chmod(0o600)
    env = os.environ | {"PATH": f"{age_bin}:{os.environ['PATH']}"}
    result = Rehearsal(root, identity, env)
    compose = ("docker", "compose", "-f", server_dir / "compose.prod.yaml")

    def make(github: GitHub) -> Rehearsal:
        """Back up on first use. The stub server lives for one test, so it is passed in."""
        if result.backup.exists():
            return result
        sh(*compose, "up", "-d", "--wait", "db")
        name = f"{project}-db-1"
        template = "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}"
        address = sh("docker", "inspect", "-f", template, name).stdout.strip()
        url = f"postgresql+psycopg://ranker:synthetic@{address}:5432/ranker"
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("DATABASE_URL", url)
            get_settings.cache_clear()
            command.upgrade(Config(str(BACKEND_DIR / "alembic.ini")), "head")
        get_settings.cache_clear()
        asyncio.run(_seed(url))
        done = sh(server_dir / "backup.sh", env=env | {"GITHUB_API_URL": github.url})
        print(done.stdout)
        [release] = github.releases
        result.backup.mkdir()
        for asset in COMPLETE:
            (result.backup / asset).write_bytes(github.blobs[release["id"], asset])
        return result

    yield make
    sh(*compose, "down", "-v", check=False)


def docker_state() -> set[str]:
    """Names of everything a drill could create or remove."""
    names = sh("docker", "ps", "-a", "--format", "{{.Names}}").stdout
    names += sh("docker", "volume", "ls", "-q").stdout
    names += sh("docker", "network", "ls", "--format", "{{.Name}}").stdout
    return set(names.split())


@pytest.fixture
def bystander() -> Iterator[str]:
    """A container and volume with names close to the drill's own. They must survive."""
    name = f"ranker-drill-bystander-{uuid.uuid4().hex[:8]}"
    sh("docker", "volume", "create", name)
    sh("docker", "create", "--name", name, "-v", f"{name}:/data", PG_IMAGE)
    yield name
    sh("docker", "rm", name, check=False)
    sh("docker", "volume", "rm", name, check=False)


def test_rehearsal_restores_a_working_app(
    rehearsal: Callable[[GitHub], Rehearsal], github: GitHub, bystander: str
) -> None:
    run = rehearsal(github)
    code, output = run.drill(run.backup)
    print(output)
    assert code == 0, output
    assert "jobs: 1500 rows, manifest 1500" in output
    assert "users: 40 rows, manifest 40" in output
    assert "search_logs: 300 rows, manifest 300" in output
    assert "one search returned jobs" in output
    assert "DRILL PASSED" in output
    state = docker_state()
    assert bystander in state
    assert {n for n in state if re.match(r"ranker-drill-[0-9a-f]{16}", n)} == set()


def damage(folder: Path, change: Callable[[bytes], bytes], *, fix_checksum: bool) -> None:
    dump = folder / "db.dump.age"
    data = change(dump.read_bytes())
    dump.write_bytes(data)
    if fix_checksum:
        manifest = json.loads((folder / "manifest.json").read_text())
        manifest["files"]["db.dump.age"]["sha256"] = hashlib.sha256(data).hexdigest()
        (folder / "manifest.json").write_text(json.dumps(manifest))


def flip_middle(data: bytes) -> bytes:
    middle = len(data) // 2
    return data[:middle] + bytes([data[middle] ^ 1]) + data[middle + 1 :]


@pytest.mark.parametrize(
    ("change", "fix_checksum", "message"),
    [
        (flip_middle, False, "DRILL FAILED at: checksums"),
        (flip_middle, True, "DRILL FAILED at: restore"),
        (lambda data: data[:-70000], True, "DRILL FAILED at: restore"),
    ],
    ids=["damaged", "damaged with a matching checksum", "cut off with a matching checksum"],
)
def test_drill_fails_on_a_damaged_dump(
    rehearsal: Callable[[GitHub], Rehearsal],
    github: GitHub,
    request: pytest.FixtureRequest,
    change: Callable[[bytes], bytes],
    fix_checksum: bool,
    message: str,
) -> None:
    run = rehearsal(github)
    folder = run.copy(re.sub(r"\W+", "-", request.node.name))
    damage(folder, change, fix_checksum=fix_checksum)
    code, output = run.drill(folder)
    assert code != 0
    assert message in output
    assert "Restored copy removed." in output
    assert "DRILL PASSED" not in output


def test_drill_fails_on_the_wrong_key(
    rehearsal: Callable[[GitHub], Rehearsal], github: GitHub, age_bin: Path
) -> None:
    run = rehearsal(github)
    other = run.root / "other.key"
    other.write_text(sh(age_bin / "age-keygen").stdout)
    code, output = run.drill(run.backup, other)
    assert code != 0
    assert "DRILL FAILED at: decrypt with this key" in output


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("alembic_revision", "0001", "database revision is"),
        ("row_counts", {"jobs": 1500, "users": 42, "search_logs": 300}, "users differs by more"),
    ],
)
def test_drill_fails_when_the_manifest_disagrees(
    rehearsal: Callable[[GitHub], Rehearsal], github: GitHub, key: str, value: Any, message: str
) -> None:
    run = rehearsal(github)
    folder = run.copy(f"wrong-{key}")
    path = folder / "manifest.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | {key: value}))
    code, output = run.drill(folder)
    assert code != 0
    assert message in output
    assert "DRILL FAILED at: compare with the manifest" in output

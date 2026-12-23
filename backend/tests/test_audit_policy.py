"""security/audit.py decides whether a dependency audit passes (SEC-08). No network here."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.test_resume_files import pdf

SECURITY = Path(__file__).parents[2] / "security"
TODAY = "2026-12-23"
ENTRY = {
    "ecosystem": "pip",
    "id": "GHSA-aaaa-bbbb-cccc",
    "package": "demo",
    "reason": "no fixed release",
    "exposure": "not reachable",
    "added": TODAY,
    "expires": "2027-01-22",
}
ROW = f"| demo | 1.0 | libfoo 1.2.0 | CVE-2026-1 | not reachable | {TODAY} | 2027-01-22 |"
HEAD = """## Bundled libraries

| Package | Version | Bundled library | Advisory | Exposure | Reviewed | Review by |
|---|---|---|---|---|---|---|
"""


class Repo:
    """A throwaway repository layout, because audit.py finds its files relative to itself."""

    def __init__(self, root: Path) -> None:
        self.root = root
        for name in ("security", "backend", "web", "bin"):
            (root / name).mkdir()
        shutil.copy(SECURITY / "audit.py", root / "security")
        self.ignores()
        self.table(ROW)
        (root / "backend/uv.lock").write_text('[[package]]\nname = "demo"\nversion = "1.0"\n')
        lock = {"packages": {"node_modules/child": {"version": "7.0.0"}}}
        (root / "web/package-lock.json").write_text(json.dumps(lock))

    def ignores(self, *entries: dict[str, str]) -> None:
        (self.root / "security/audit-ignores.json").write_text(json.dumps(entries))

    def table(self, *rows: str) -> None:
        (self.root / "security/README.md").write_text(HEAD + "\n".join(rows) + "\n\n## Next\n")

    def report(self, content: object) -> str:
        path = self.root / "report.json"
        path.write_text(content if isinstance(content, str) else json.dumps(content))
        return str(path)

    def tool(self, name: str, script: str) -> None:
        path = self.root / "bin" / name
        path.write_text("#!/bin/sh\n" + script)
        path.chmod(0o755)

    def run(self, *args: str, **env: str) -> tuple[int, str]:
        path = f"{self.root / 'bin'}:{os.environ['PATH']}"
        done = subprocess.run(
            [sys.executable, "security/audit.py", *args, "--today", TODAY, "--retry-wait", "0"],
            cwd=self.root,
            env={**os.environ, "PATH": path, **env},
            capture_output=True,
            text=True,
            timeout=60,
        )
        return done.returncode, done.stdout + done.stderr


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(tmp_path)


def pip_report(*fixed: str, vulnerable: bool = True) -> dict[str, Any]:
    vuln = {"id": "CVE-2026-9", "aliases": ["GHSA-aaaa-bbbb-cccc"], "fix_versions": fixed}
    return {
        "dependencies": [
            {"name": "demo", "version": "1.0", "vulns": [vuln] if vulnerable else []},
            {"name": "other", "version": "2.0", "vulns": []},
        ],
        "fixes": [],
    }


def npm_report(range_: str = "<=7.0.0", fix: object = False) -> dict[str, Any]:
    """`parent` -> `middle` -> `child`: only `child` carries the advisory."""
    advisory = {"url": "https://github.com/advisories/GHSA-aaaa-bbbb-cccc", "range": range_}
    base = {"severity": "low", "nodes": [], "fixAvailable": fix}
    vulnerabilities = {
        "parent": {**base, "via": ["middle"]},
        "middle": {**base, "via": ["child", "parent"]},
        "child": {**base, "via": [advisory], "nodes": ["node_modules/child"]},
    }
    return {
        "auditReportVersion": 2,
        "vulnerabilities": vulnerabilities,
        "metadata": {"vulnerabilities": {"total": 3}, "dependencies": {"total": 9}},
    }


def test_clean_report_passes(repo: Repo) -> None:
    assert repo.run("pip", repo.report(pip_report(vulnerable=False)))[0] == 0


def test_unignored_finding_fails_with_everything_needed_to_fix_it(repo: Repo) -> None:
    code, out = repo.run("pip", repo.report(pip_report("1.1")))
    assert code == 1
    for part in ("demo", "1.0", "CVE-2026-9", "1.1"):
        assert part in out


@pytest.mark.parametrize("ident", ["GHSA-aaaa-bbbb-cccc", "CVE-2026-9"])
def test_ignore_matches_id_or_alias(repo: Repo, ident: str) -> None:
    repo.ignores({**ENTRY, "id": ident})
    code, out = repo.run("pip", repo.report(pip_report()))
    assert code == 0
    assert "accepted until 2027-01-22" in out


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"expires": "2026-12-22"}, "expired"),
        ({"expires": "2027-03-24"}, "90 days"),
        ({"expires": "soon"}, "expires"),
        ({"reason": " "}, "reason"),
        ({"reason": None}, "reason"),
        ({"ecosystem": "cargo"}, "ecosystem"),
        ({"package": "another"}, "wrong package"),
    ],
)
def test_bad_ignore_fails(repo: Repo, change: dict[str, Any], message: str) -> None:
    repo.ignores({k: v for k, v in {**ENTRY, **change}.items() if v is not None})
    code, out = repo.run("pip", repo.report(pip_report()))
    assert code == 1
    assert message in out


@pytest.mark.parametrize("expires", [TODAY, "2027-03-23"])
def test_ignore_date_limits_are_inclusive(repo: Repo, expires: str) -> None:
    repo.ignores({**ENTRY, "expires": expires})
    assert repo.run("pip", repo.report(pip_report()))[0] == 0


def test_unused_ignore_fails(repo: Repo) -> None:
    repo.ignores(ENTRY)
    code, out = repo.run("pip", repo.report(pip_report(vulnerable=False)))
    assert code == 1
    assert "remove this entry" in out


def test_ignored_advisory_with_a_fix_fails(repo: Repo) -> None:
    repo.ignores(ENTRY)
    code, out = repo.run("pip", repo.report(pip_report("1.1")))
    assert code == 1
    assert "upgrade instead" in out


@pytest.mark.parametrize("content", ["", "{", "[]", "{}", "null", '{"dependencies": []}'])
@pytest.mark.parametrize("ecosystem", ["pip", "npm"])
def test_unusable_report_is_never_a_pass(repo: Repo, ecosystem: str, content: str) -> None:
    assert repo.run(ecosystem, repo.report(content))[0] == 2


def test_missing_and_partial_reports_are_never_a_pass(repo: Repo) -> None:
    assert repo.run("pip", "absent.json")[0] == 2
    skipped = pip_report(vulnerable=False)
    skipped["dependencies"].append({"name": "private", "skip_reason": "not found"})
    assert repo.run("pip", repo.report(skipped))[0] == 2
    # What npm prints when the registry cannot be reached.
    assert repo.run("npm", repo.report({"message": "request failed", "error": {}}))[0] == 2


def test_npm_finding_names_the_installed_version_and_fix(repo: Repo) -> None:
    code, out = repo.run("npm", repo.report(npm_report(">=7.0.0 <7.1.1")))
    assert code == 1
    assert "child 7.0.0: GHSA-aaaa-bbbb-cccc" in out
    assert "7.1.1" in out


def test_npm_ignored_root_clears_its_parents(repo: Repo) -> None:
    repo.ignores({**ENTRY, "ecosystem": "npm", "package": "child"})
    assert repo.run("npm", repo.report(npm_report()))[0] == 0


@pytest.mark.parametrize("report", [npm_report("<7.1.1"), npm_report(fix=True)])
def test_npm_ignored_advisory_with_a_fix_fails(repo: Repo, report: dict[str, Any]) -> None:
    repo.ignores({**ENTRY, "ecosystem": "npm", "package": "child"})
    code, out = repo.run("npm", repo.report(report))
    assert code == 1
    assert "upgrade instead" in out


def test_npm_chain_without_an_advisory_is_malformed(repo: Repo) -> None:
    report = npm_report()
    report["vulnerabilities"]["child"]["via"] = ["parent"]
    assert repo.run("npm", repo.report(report))[0] == 2


def test_run_retries_twice_then_reads_the_report(repo: Repo) -> None:
    good = repo.root / "good.json"
    good.write_text(json.dumps({**npm_report(), "vulnerabilities": {}}).replace("3}", "0}"))
    repo.tool("npm", f"echo x >> ../calls; [ $(wc -l < ../calls) -lt 3 ] && exit 1; cat {good}\n")
    code, out = repo.run("npm", "out.json", "--run")
    assert (code, (repo.root / "calls").read_text()) == (0, "x\n" * 3), out


def test_run_never_reuses_an_old_report(repo: Repo) -> None:
    report = repo.report(pip_report(vulnerable=False))
    repo.tool("uv", "exit 0\n")
    repo.tool("uvx", "echo x >> ../calls; exit 1\n")
    assert repo.run("pip", report, "--run")[0] == 2
    assert (repo.root / "calls").read_text() == "x\n" * 3


def test_run_rejects_an_exit_code_that_contradicts_the_report(repo: Repo) -> None:
    source = repo.root / "clean.json"
    source.write_text(json.dumps(pip_report(vulnerable=False)))
    repo.tool("uv", "exit 0\n")
    repo.tool("uvx", f'for last; do :; done; cp {source} "$last"; exit 1\n')
    assert repo.run("pip", str(repo.root / "out.json"), "--run")[0] == 2


def test_bundled_row_in_date_passes(repo: Repo) -> None:
    code, out = repo.run("bundled", "--latest", "demo=1.0")
    assert code == 0
    assert "accepted until 2027-01-22" in out


@pytest.mark.parametrize(
    ("row", "latest", "message"),
    [
        (ROW.replace("2027-01-22", "2026-12-22"), "1.0", "review date"),
        (ROW.replace("2027-01-22", "2027-03-24"), "1.0", "90 days"),
        (ROW, "1.1", "1.1"),
        (ROW.replace("| 1.0 |", "| 0.9 |"), "0.9", "uv.lock"),
        (ROW.replace("| not reachable ", ""), "1.0", "malformed"),
        (ROW.replace("not reachable", " "), "1.0", "malformed"),
        (ROW.replace("2027-01-22", "later"), "1.0", "malformed"),
    ],
)
def test_bad_bundled_row_fails(repo: Repo, row: str, latest: str, message: str) -> None:
    repo.table(row)
    code, out = repo.run("bundled", "--latest", f"demo={latest}")
    assert code == 1
    assert message in out


def test_missing_bundled_table_fails(repo: Repo) -> None:
    readme = repo.root / "security/README.md"
    readme.write_text("# Nothing here\n")
    assert repo.run("bundled")[0] == 1
    readme.unlink()
    assert repo.run("bundled")[0] == 1


def test_unreachable_pypi_is_an_error_not_a_pass(repo: Repo) -> None:
    # A proxy on a closed local port, so no request leaves the machine.
    code, out = repo.run("bundled", https_proxy="http://127.0.0.1:9", no_proxy="")
    assert code == 2, out


def test_app_never_loads_pillow_fonts_or_imagemath(tmp_path: Path) -> None:
    """The exposure claims in security/ depend on this. If it fails, review both entries."""
    sample = tmp_path / "cv.pdf"
    sample.write_bytes(pdf())
    script = (
        "import sys, pathlib\n"
        "import ranker.embeddings.embedder\n"
        "from fastembed import TextEmbedding\n"
        "from ranker.services.resume_worker import extract\n"
        "text = extract('cv.pdf', pathlib.Path(sys.argv[1]).read_bytes())\n"
        "assert text == 'Synthetic Resume'\n"
        "print(*(m for m in sys.modules if m.startswith('PIL.')))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", script, str(sample)], capture_output=True, text=True, check=True
    )
    loaded = done.stdout.split()
    assert "PIL.Image" in loaded  # the check would mean nothing if Pillow were not loaded at all
    assert not {"PIL._imagingft", "PIL.ImageFont", "PIL._imagingmath", "PIL.ImageMath"} & {*loaded}

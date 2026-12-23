"""Decide whether a dependency audit passes. Policy: security/README.md.

audit.py pip REPORT       check a pip-audit JSON report
audit.py npm REPORT       check an npm audit JSON report
audit.py bundled          check the "Bundled libraries" table in security/README.md
Add --run after REPORT to run the audit tool first (older argparse rejects it before REPORT).

Exit codes: 0 pass, 1 policy failure, 2 no usable answer (never treat 2 as a pass).
Standard library only and Python 3.10 or later, so it runs with the system python3.
"""

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, TypeVar

T = TypeVar("T")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MAX_DAYS = 90
ATTEMPTS = 3
TOOL_TIMEOUT = 240
FIELDS = {"ecosystem", "id", "package", "reason", "exposure", "added", "expires"}
COLUMNS = [
    "Package",
    "Version",
    "Bundled library",
    "Advisory",
    "Exposure",
    "Reviewed",
    "Review by",
]


class NoAnswer(Exception):
    """The report or registry gave nothing we can judge."""


@dataclass(frozen=True)
class Finding:
    package: str
    version: str
    ids: tuple[str, ...]
    fixed: str  # empty when no fixed version is known

    def __str__(self) -> str:
        return f"{self.package} {self.version}: {' / '.join(self.ids)}"


def normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def date_problem(value: str, today: date, what: str) -> str | None:
    """`today` itself is still in date."""
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return f"{what} is not a YYYY-MM-DD date"
    if day < today:
        return f"{what} {value} has passed: it expired, so check again (security/README.md)"
    if day > today + timedelta(days=MAX_DAYS):
        return f"{what} {value} is more than {MAX_DAYS} days ahead"
    return None


# --- reports -----------------------------------------------------------------------------------


def pip_findings(report: dict[str, Any]) -> list[Finding]:
    dependencies = report["dependencies"]
    if not dependencies:
        raise NoAnswer("the report lists no dependencies")
    if skipped := [d["name"] for d in dependencies if "vulns" not in d]:
        raise NoAnswer(f"not audited: {', '.join(skipped)}")
    return [
        Finding(d["name"], d["version"], (v["id"], *v["aliases"]), ", ".join(v["fix_versions"]))
        for d in dependencies
        for v in d["vulns"]
    ]


def npm_findings(report: dict[str, Any]) -> list[Finding]:
    vulnerable = report["vulnerabilities"]
    counts = report["metadata"]
    if not counts["dependencies"]["total"]:
        raise NoAnswer("the report lists no dependencies")
    if counts["vulnerabilities"]["total"] != len(vulnerable):
        raise NoAnswer("the report's total does not match its findings")

    def reaches_advisory(name: str, seen: set[str]) -> bool:
        if name in seen:
            return False
        seen.add(name)
        return any(
            isinstance(via, dict) or reaches_advisory(via, seen) for via in vulnerable[name]["via"]
        )

    # A parent is vulnerable only through its children, so the advisories are the whole list.
    if orphans := [name for name in vulnerable if not reaches_advisory(name, set())]:
        raise NoAnswer(f"no advisory found for: {', '.join(orphans)}")

    lock = json.loads((ROOT / "web/package-lock.json").read_text())["packages"]
    findings: list[Finding] = []
    for name, entry in vulnerable.items():
        versions = {lock.get(node, {}).get("version", "?") for node in entry["nodes"]}
        for via in entry["via"]:
            if isinstance(via, dict):
                # "<7.1.1" means 7.1.1 is fixed; "<=7.1.1" only names the last bad version.
                fixed = ", ".join(re.findall(r"<\s*(\d[^\s|]*)", via["range"]))
                if not fixed and entry["fixAvailable"] is True:
                    fixed = "a newer version"
                ident = via["url"].rstrip("/").rsplit("/", 1)[-1]
                findings.append(Finding(name, ", ".join(sorted(versions)), (ident,), fixed))
    return findings


PARSERS: dict[str, Callable[[dict[str, Any]], list[Finding]]] = {
    "pip": pip_findings,
    "npm": npm_findings,
}


def read_report(ecosystem: str, path: Path) -> list[Finding]:
    try:
        return PARSERS[ecosystem](json.loads(path.read_text()))
    except (OSError, ValueError, LookupError, TypeError, AttributeError) as exc:
        raise NoAnswer(f"unusable report {path}: {type(exc).__name__}") from exc


def run_tool(ecosystem: str, report: Path) -> list[Finding]:
    """Both tools exit 1 for findings and for network errors, so only the report can tell."""
    report.unlink(missing_ok=True)
    try:
        if ecosystem == "pip":
            requirements = report.with_suffix(".requirements.txt")
            export = "uv export --quiet --frozen --no-emit-project --format requirements-txt -o"
            subprocess.run(
                [*export.split(), str(requirements)],
                cwd=ROOT / "backend",
                check=True,
                timeout=TOOL_TIMEOUT,
            )
            audit = "uvx --python 3.14 pip-audit==2.10.1 --disable-pip --require-hashes"
            options = ["--timeout", "60", "-r", str(requirements), "-f", "json", "-o", str(report)]
            status = subprocess.run(
                [*audit.split(), *options], cwd=ROOT / "backend", timeout=TOOL_TIMEOUT
            ).returncode
        else:
            with report.open("w") as out:
                status = subprocess.run(
                    ["npm", "audit", "--json"], cwd=ROOT / "web", stdout=out, timeout=TOOL_TIMEOUT
                ).returncode
    except (OSError, subprocess.SubprocessError) as exc:
        raise NoAnswer(f"could not run the {ecosystem} audit: {type(exc).__name__}") from exc
    findings = read_report(ecosystem, report)
    if status != (1 if findings else 0):
        raise NoAnswer(f"exit code {status} contradicts a report with {len(findings)} findings")
    return findings


def retry(action: Callable[[], T], wait: float) -> T:
    for attempt in range(1, ATTEMPTS):
        try:
            return action()
        except NoAnswer as exc:
            print(f"attempt {attempt} of {ATTEMPTS} failed: {exc}", file=sys.stderr)
            time.sleep(wait)
    return action()


# --- policy ------------------------------------------------------------------------------------


def load_ignores(today: date) -> tuple[list[dict[str, str]], list[str]]:
    """Return usable entries and problems. A bad entry never accepts a finding."""
    try:
        entries = json.loads((HERE / "audit-ignores.json").read_text())
    except (OSError, ValueError) as exc:
        return [], [f"audit-ignores.json is unreadable: {type(exc).__name__}"]
    if not isinstance(entries, list):
        return [], ["audit-ignores.json must be a list"]
    good: list[dict[str, str]] = []
    problems: list[str] = []
    for number, entry in enumerate(entries, 1):
        if not isinstance(entry, dict):
            problems.append(f"ignore {number} must be an object")
            continue
        bad = [f for f in sorted(FIELDS) if not str(entry.get(f) or "").strip()]
        found = [f"needs {', '.join(bad)}"] if bad else []
        if extra := entry.keys() - FIELDS:
            found.append(f"has unknown fields {', '.join(sorted(extra))}")
        if not found:
            if entry["ecosystem"] not in PARSERS:
                found.append("has an unknown ecosystem (use pip or npm)")
            try:
                date.fromisoformat(entry["added"])
            except (TypeError, ValueError):
                found.append("added is not a YYYY-MM-DD date")
            if problem := date_problem(str(entry["expires"]), today, "expires"):
                found.append(problem)
        problems += [f"ignore {number} ({entry.get('id')}) {text}" for text in found]
        if not found:
            good.append(entry)
    return good, problems


def judge(ecosystem: str, findings: list[Finding], today: date) -> list[str]:
    entries, problems = load_ignores(today)
    entries = [e for e in entries if e["ecosystem"] == ecosystem]
    used: set[int] = set()
    for finding in findings:
        match = next(
            (
                i
                for i, e in enumerate(entries)
                if e["id"] in finding.ids and normal(e["package"]) == normal(finding.package)
            ),
            None,
        )
        if match is None:
            problems.append(f"{finding} (fixed in: {finding.fixed or 'no fixed version'})")
            continue
        used.add(match)
        if finding.fixed:
            problems.append(f"{finding} is ignored but fixed in {finding.fixed}: upgrade instead")
        else:
            print(f"{finding} accepted until {entries[match]['expires']}")
    for i, entry in enumerate(entries):
        if i in used:
            continue
        others = {f.package for f in findings if entry["id"] in f.ids}
        if others - {entry["package"]}:
            text = f"names the wrong package {entry['package']}, not {', '.join(sorted(others))}"
        else:
            text = "matches no finding: remove this entry"
        problems.append(f"ignore {entry['id']} {text}")
    return problems


def bundled_rows() -> list[list[str]]:
    """Rows of the README table. Raises ValueError when it is missing or malformed."""
    text = (HERE / "README.md").read_text()
    _, heading, section = text.partition("\n## Bundled libraries\n")
    if text.startswith("## Bundled libraries\n"):
        heading, section = "found", text.split("\n", 1)[1]
    if not heading:
        raise ValueError("no Bundled libraries section")
    lines = [x.strip() for x in section.split("\n## ")[0].splitlines() if x.startswith("|")]
    rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in lines]
    if len(rows) < 2 or rows[0] != COLUMNS or not all(re.fullmatch("-+", c) for c in rows[1]):
        raise ValueError("no table with the expected columns")
    for row in rows[2:]:
        if len(row) != len(COLUMNS) or not all(row):
            raise ValueError(f"bad row for {row[0] or 'unnamed package'}")
        date.fromisoformat(row[5])
        date.fromisoformat(row[6])
    return rows[2:]


def latest_release(package: str) -> str:
    url = f"https://pypi.org/pypi/{package}/json"
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            return str(json.load(response)["info"]["version"])
    except (OSError, ValueError, LookupError, TypeError) as exc:
        raise NoAnswer(f"PyPI gave no version for {package}: {type(exc).__name__}") from exc


def check_bundled(today: date, known: dict[str, str], wait: float) -> list[str]:
    try:
        rows = bundled_rows()
    except (OSError, ValueError) as exc:
        return [f"the bundled library table is missing or malformed: {exc}"]
    # tomllib needs Python 3.11; package tables in uv.lock always start with these two lines.
    lock = re.findall(
        r'^name = "([^"]+)"\nversion = "([^"]+)"$', (ROOT / "backend/uv.lock").read_text(), re.M
    )
    problems: list[str] = []
    for package, version, library, advisory, _, _, review_by in rows:
        label = f"{package} {version} bundling {library} ({advisory})"
        found: list[str] = []
        if problem := date_problem(review_by, today, "review date"):
            found.append(problem)
        locked = {v for name, v in lock if normal(name) == normal(package)}
        if locked != {version}:
            found.append(f"uv.lock has {', '.join(sorted(locked)) or 'no such package'}")
        latest = known.get(package) or retry(lambda name=package: latest_release(name), wait)
        if latest != version:
            found.append(f"PyPI's latest is {latest}: check whether it fixes this, then upgrade")
        problems += [f"{label}: {text}" for text in found]
        if not found:
            print(f"{label} accepted until {review_by}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="Dependency audit policy (security/README.md)")
    parser.add_argument("check", choices=[*PARSERS, "bundled"])
    parser.add_argument("report", nargs="?", type=Path)
    parser.add_argument("--run", action="store_true", help="run the audit tool to write REPORT")
    parser.add_argument("--retry-wait", type=float, default=15, metavar="SECONDS")
    parser.add_argument("--today", type=date.fromisoformat, help="for tests")
    parser.add_argument("--latest", action="append", default=[], metavar="NAME=VERSION")
    args = parser.parse_args()
    today = args.today or datetime.now(timezone.utc).date()
    if (args.check == "bundled") != (args.report is None):
        parser.error("pip and npm need a REPORT; bundled takes none")
    try:
        if args.check == "bundled":
            known = dict(pair.split("=", 1) for pair in args.latest)
            problems = check_bundled(today, known, args.retry_wait)
        else:
            report = args.report.resolve()
            findings = (
                retry(lambda: run_tool(args.check, report), args.retry_wait)
                if args.run
                else read_report(args.check, report)
            )
            problems = judge(args.check, findings, today)
    except NoAnswer as exc:
        print(f"ERROR {args.check}: {exc}", file=sys.stderr)
        return 2
    for problem in problems:
        print(f"FAIL {args.check}: {problem}", file=sys.stderr)
    if not problems:
        print(f"{args.check} audit passed")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

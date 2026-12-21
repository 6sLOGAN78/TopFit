"""Measure how often rules would request a model, before cache lookup."""

import argparse
import json
from pathlib import Path
from typing import Any

from ranker.search.parse import fallback_fragment


def _stats(total: int, hits: int) -> dict[str, int | float]:
    return dict(total=total, would_call=hits, share=hits / total if total else 0.0)


def report(paths: list[Path]) -> dict[str, Any]:
    files: dict[str, dict[str, int | float]] = {}
    fragments: list[str] = []
    total = hits = 0
    for path in paths:
        n = called = 0
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            q = json.loads(line)["query"] if path.suffix == ".jsonl" else line
            n += 1
            if fragment := fallback_fragment(q):
                called += 1
                if len(fragments) < 20:
                    fragments.append(fragment)
        files[path.name] = _stats(n, called)
        total += n
        hits += called
    return {**_stats(total, hits), "per_file": files, "fragments": fragments}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="+")
    print(json.dumps(report(parser.parse_args().files), indent=2))

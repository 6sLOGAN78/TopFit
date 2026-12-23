# Dependency audits

CI fails on any known vulnerability in a Python or npm dependency, at any severity, including development tools. The checks run on every pull request, on every push to `main` (before a deploy) and once a day.

| Check | Command | What it reads |
|---|---|---|
| Python | `python3 security/audit.py pip REPORT --run` | `backend/uv.lock`, through pip-audit |
| npm | `python3 security/audit.py npm REPORT --run` | `web/package-lock.json`, through npm audit |
| Bundled | `python3 security/audit.py bundled` | The table below, `backend/uv.lock` and PyPI |

`make audit` runs all three, and `.github/workflows/audit.yml` runs them daily. Exit code 1 means a policy failure. Exit code 2 means there was no usable answer, for example because a registry was down after three attempts. Neither one is a pass.

## When a check fails

1. **Upgrade** the package: `uv lock --upgrade-package NAME` in `backend/`, or `npm update NAME` in `web/`.
2. If a parent package pins the bad version, add a narrow entry to `overrides` in `web/package.json`, then run the web checks.
3. If there is no fixed version, add a dated entry to `audit-ignores.json`.

An ignore entry needs every field: `ecosystem` (`pip` or `npm`), `id`, `package`, `reason`, `exposure`, `added` and `expires`. `expires` can be at most 90 days ahead. CI also fails when an entry has expired, when it matches nothing any more, and when the advisory gets a fixed version.

Entries are added only through a reviewed commit that shows how the exposure was checked.

**To renew an entry**, check the advisory and our exposure again. Then change the date and write a new reason that says what you checked. Never change only the date.

## Bundled libraries

Python wheels can contain native libraries that pip-audit does not see. The ones we know to be vulnerable are listed here. The check fails when the review date passes or is more than 90 days ahead, when PyPI has a different latest version, or when `uv.lock` no longer matches the row.

| Package | Version | Bundled library | Advisory | Exposure | Reviewed | Review by |
|---|---|---|---|---|---|---|
| pillow | 13.0.0 | libbrotlidec 1.2.0 | CVE-2026-111497 | Not reachable: no font or untrusted image reaches Pillow | 2026-12-23 | 2027-01-22 |

**Only the libraries in this table are tracked. No other bundled native library is scanned**, in Pillow or in any other wheel (onnxruntime and psycopg-binary, for example).

### Evidence for the Pillow row

CVE-2026-111497 is an out-of-bounds write in the Brotli decoder, fixed in 1.2.1. Checked on 2026-12-23 against the Linux x86_64 wheel for Python 3.14:

- `ldd` on every extension module in the wheel: only `PIL/_imagingft` (the module behind `ImageFont`) links FreeType, and through it `libbrotlidec`.
- `backend/ranker` has no reference to PIL.
- fastembed has only `from PIL import Image`. pypdf imports `PIL` and `PIL.Image`. Neither mentions `ImageFont`.
- The only upload is a resume. `services/resume_worker.py` accepts PDF, DOCX and TXT, and calls pypdf's `extract_text()`, never `.images`.
- `backend/tests/test_audit_policy.py` imports the embedder, extracts text from a sample PDF and checks that `PIL._imagingft` was not loaded.

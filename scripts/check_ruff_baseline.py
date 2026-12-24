#!/usr/bin/env python3
"""Fail on pyflakes (ruff F) findings that are not in the committed baseline.

Runs `ruff check --select F --output-format json .` from the repository root and
reduces each finding to "file: code: message", without line or column numbers, so
edits that only shift lines don't break CI. Findings are counted per key, so a
second identical finding in a file is still reported as new.

Usage (from anywhere; stdlib only, needs `ruff` on PATH):
    python3 scripts/check_ruff_baseline.py           # check against ruff-baseline.txt
    python3 scripts/check_ruff_baseline.py --update  # rewrite the baseline

When findings are fixed, the script lists them as gone; run with --update to
shrink the baseline. Fix new findings rather than adding them to it.
"""

import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "ruff-baseline.txt"


def current_findings() -> tuple[Counter, dict[str, list[str]]]:
    result = subprocess.run(
        ["ruff", "check", "--select", "F", "--output-format", "json", "--exit-zero", "."],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        sys.exit(f"ruff failed (exit {result.returncode}):\n{result.stderr}")
    counts: Counter = Counter()
    locations: dict[str, list[str]] = {}
    for finding in json.loads(result.stdout):
        path = Path(finding["filename"])
        try:
            path = path.resolve().relative_to(ROOT)
        except ValueError:
            pass
        file = path.as_posix()
        code = finding.get("code") or "syntax-error"
        # Some messages cite a line ("redefinition of unused `x` from line 12"); drop the number.
        message = re.sub(r"\bline \d+", "line N", " ".join(finding["message"].split()))
        key = f"{file}: {code}: {message}"
        counts[key] += 1
        row = (finding.get("location") or {}).get("row", "?")
        locations.setdefault(key, []).append(f"{file}:{row}")
    return counts, locations


def main() -> None:
    counts, locations = current_findings()

    if "--update" in sys.argv[1:]:
        lines = sorted(counts.elements())
        BASELINE.write_text("".join(f"{line}\n" for line in lines))
        print(f"Wrote {len(lines)} findings to {BASELINE.name}")
        return

    baseline: Counter = Counter()
    if BASELINE.exists():
        baseline.update(line for line in BASELINE.read_text().splitlines() if line.strip())

    added = counts - baseline
    gone = baseline - counts

    if gone:
        print(f"{sum(gone.values())} baselined finding(s) no longer occur; shrink the baseline with")
        print("`python3 scripts/check_ruff_baseline.py --update`:")
        for key in sorted(gone.elements()):
            print(f"  - {key}")

    if added:
        print(f"\n{sum(added.values())} new ruff F finding(s) not in {BASELINE.name}:", file=sys.stderr)
        for key in sorted(added):
            print(f"  + {key}  (at {', '.join(locations[key])})", file=sys.stderr)
        print("\nFix them; the baseline is only for findings that predate this check.", file=sys.stderr)
        sys.exit(1)

    print(f"ruff F: no new findings ({sum(counts.values())} baselined finding(s) remain).")


if __name__ == "__main__":
    main()

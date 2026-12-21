#!/usr/bin/env python3
"""Compare a current SARIF file against a previous (baseline) SARIF file.

Fingerprint = ruleId + artifactLocation.uri + hash of the code snippet
(region snippet text if present, otherwise the result message text).
Line numbers are deliberately not part of it, so unrelated edits that
shift code do not turn existing findings into "new" ones. The flip side:
a second occurrence of the same rule with the same snippet text in the
same file is not reported as new.

Outputs (appended to $GITHUB_OUTPUT when run under GitHub Actions):
  new-count        results whose fingerprint is absent from the baseline
                   (0 when no baseline was compared)
  total-count      results in the current SARIF
  baseline-found   "true" if a baseline file was provided and readable
  baseline-status  found | missing | error
  baseline-reason  one-line explanation

--new-out writes a JSON report with the same information plus the list
of new results (ruleId, level, location). ci-templates uses it for the
deep-run summary; in deep mode nothing fails on findings.

When no baseline is available every current result is counted as
existing (new-count = 0) and baseline-status says why, so the summary can
show "n/a" instead of a misleading 0.

Usage:
  compare_sarif.py --current cur.sarif [--baseline prev.sarif]
                   [--baseline-status S --baseline-reason R]
                   [--new-out new.json]

This module is also imported by scripts/ci/results.py.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys


def location(result: dict) -> tuple[str, int | None]:
    locations = result.get("locations") or [{}]
    phys = (locations[0] or {}).get("physicalLocation", {}) if locations else {}
    uri = (phys.get("artifactLocation") or {}).get("uri", "")
    line = (phys.get("region") or {}).get("startLine")
    return uri, line


def fingerprint(result: dict) -> str:
    rule_id = result.get("ruleId", "")
    locations = result.get("locations") or [{}]
    phys = (locations[0] or {}).get("physicalLocation", {}) if locations else {}
    uri = (phys.get("artifactLocation") or {}).get("uri", "")
    region = phys.get("region") or {}
    snippet = (region.get("snippet") or {}).get("text", "")
    if not snippet:
        snippet = ((result.get("message") or {}).get("text", "")) or ""
    digest = hashlib.sha256(snippet.encode("utf-8")).hexdigest()[:16]
    return f"{rule_id}|{uri}|{digest}"


def load_results(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or not isinstance(data.get("runs"), list):
        raise ValueError("not a SARIF log (no runs array)")
    results = []
    for run in data["runs"]:
        results.extend(run.get("results") or [])
    return results


def summarize(result: dict) -> dict:
    uri, line = location(result)
    return {
        "ruleId": result.get("ruleId", ""),
        "level": result.get("level", "warning"),
        "uri": uri,
        "line": line,
        "fingerprint": fingerprint(result),
    }


def compare(current: list[dict], baseline: list[dict] | None) -> list[dict]:
    """Return the current results absent from baseline ([] if no baseline)."""
    if baseline is None:
        return []
    known = {fingerprint(r) for r in baseline}
    return [r for r in current if fingerprint(r) not in known]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--current", required=True)
    ap.add_argument("--baseline")
    ap.add_argument("--baseline-status", default="")
    ap.add_argument("--baseline-reason", default="")
    ap.add_argument("--new-out")
    args = ap.parse_args()

    current = load_results(args.current)
    status = args.baseline_status or ("found" if args.baseline else "missing")
    reason = args.baseline_reason or ("" if args.baseline else "no baseline file given")

    baseline = None
    if args.baseline:
        try:
            baseline = load_results(args.baseline)
            status = "found"
        except (OSError, ValueError) as exc:
            status, reason = "error", f"could not read baseline SARIF: {exc}"
            print(f"warning: {reason}", file=sys.stderr)
    elif status == "found":
        status, reason = "missing", reason or "no baseline file given"

    new_results = compare(current, baseline)
    found = baseline is not None

    if args.new_out:
        with open(args.new_out, "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "baseline_found": found,
                    "baseline_status": status,
                    "baseline_reason": reason,
                    "total": len(current),
                    "new_count": len(new_results),
                    "new": [summarize(r) for r in new_results],
                },
                fh,
                indent=2,
            )

    lines = [
        f"new-count={len(new_results)}",
        f"total-count={len(current)}",
        f"baseline-found={'true' if found else 'false'}",
        f"baseline-status={status}",
        f"baseline-reason={' '.join(reason.split())}",
    ]
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())

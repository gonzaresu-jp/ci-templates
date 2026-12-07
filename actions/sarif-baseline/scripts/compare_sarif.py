#!/usr/bin/env python3
"""Compare a current SARIF file against a previous (baseline) SARIF file.

Fingerprint = ruleId + artifactLocation.uri + hash of the code snippet
(region snippet text if present, otherwise the result message text).

Outputs (written to $GITHUB_OUTPUT when run under GitHub Actions):
  new-count        number of results whose fingerprint is absent from baseline
  total-count      number of results in the current SARIF
  baseline-found   "true" if a baseline file was provided and readable

Also writes a JSON file (--new-out) listing only the new results, so the
summary job can apply the fail-on policy to new findings only (spec 8).

Per spec 7.1-3: when no baseline exists, every current result is treated
as "existing" (new-count = 0) and baseline-found is "false" so the caller
can note that in the job summary.

Usage:
  compare_sarif.py --current cur.sarif [--baseline prev.sarif] [--new-out new.json]
"""
import argparse
import hashlib
import json
import os
import sys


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


def load_results(path):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    results = []
    for run in data.get("runs", []):
        results.extend(run.get("results", []))
    return results


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--current", required=True)
    ap.add_argument("--baseline")
    ap.add_argument("--new-out")
    args = ap.parse_args()

    current = load_results(args.current)
    total = len(current)

    baseline_found = False
    baseline_fps = set()
    if args.baseline and os.path.isfile(args.baseline):
        try:
            baseline_fps = {fingerprint(r) for r in load_results(args.baseline)}
            baseline_found = True
        except Exception as exc:  # unreadable baseline -> treat as no baseline
            print(f"warning: could not read baseline SARIF: {exc}", file=sys.stderr)

    if baseline_found:
        new_results = [r for r in current if fingerprint(r) not in baseline_fps]
    else:
        # Spec 7.1-3: no previous artifact -> all findings are "existing".
        new_results = []

    if args.new_out:
        with open(args.new_out, "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "baseline_found": baseline_found,
                    "total": total,
                    "new_count": len(new_results),
                    "new": [
                        {
                            "ruleId": r.get("ruleId", ""),
                            "level": r.get("level", "warning"),
                            "message": (r.get("message") or {}).get("text", ""),
                            "fingerprint": fingerprint(r),
                        }
                        for r in new_results
                    ],
                },
                fh,
                indent=2,
            )

    out = os.environ.get("GITHUB_OUTPUT")
    lines = [
        f"new-count={len(new_results)}",
        f"total-count={total}",
        f"baseline-found={'true' if baseline_found else 'false'}",
    ]
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())

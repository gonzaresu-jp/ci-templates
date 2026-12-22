#!/usr/bin/env python3
"""Compare a current SARIF file against a previous (baseline) SARIF file.

Fingerprint = ruleId + artifactLocation.uri + hash of the code snippet
(region snippet text if present, otherwise the result message text).
Line numbers are deliberately not part of it, so unrelated edits that
shift code do not turn existing findings into "new" ones.

Results are compared by count per fingerprint: if the baseline has one
occurrence and the current file has two, one is new. This matters most
for gitleaks, whose redacted snippets are all "REDACTED", so every
finding of one rule in one file has the same fingerprint. The flip side:
when one occurrence is fixed and an identical one is added between two
runs, the count is unchanged and nothing is reported as new.

partialFingerprints are not part of the fingerprint: gitleaks' only hold
commit data, so rewriting history would turn every finding into a new
one, and most other tools write none.

Outputs (appended to $GITHUB_OUTPUT when run under GitHub Actions):
  new-count        results not accounted for by the baseline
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
from collections import Counter


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _physical_location(result: dict) -> dict:
    """First physicalLocation of a result; {} when absent or malformed."""
    locations = result.get("locations")
    first = locations[0] if isinstance(locations, list) and locations else None
    return _dict(_dict(first).get("physicalLocation"))


def location(result: dict) -> tuple[str, int | None]:
    phys = _physical_location(result)
    line = _dict(phys.get("region")).get("startLine")
    if not isinstance(line, int) or isinstance(line, bool):
        line = None
    return _text(_dict(phys.get("artifactLocation")).get("uri")), line


def fingerprint(result: dict) -> str:
    phys = _physical_location(result)
    snippet = _text(_dict(_dict(phys.get("region")).get("snippet")).get("text"))
    if not snippet:
        snippet = _text(_dict(result.get("message")).get("text"))
    # surrogatepass: JSON may carry lone surrogates, which plain UTF-8 rejects
    digest = hashlib.sha256(snippet.encode("utf-8", "surrogatepass")).hexdigest()[:16]
    return f"{_text(result.get('ruleId'))}|{location(result)[0]}|{digest}"


def load_results(path: str) -> list[dict]:
    """All results of a SARIF log; ValueError when it is not a usable log.

    A log without runs, or a run whose `results` is absent or null, does
    not say "nothing found": it does not say what was found. Every tool
    ci-templates runs writes one run with an empty array when it is clean
    (observed with the pinned versions), so anything else is an error
    rather than 0 findings.
    """
    with open(path, encoding="utf-8") as fh:
        try:
            data = json.load(fh)
        except RecursionError:
            raise ValueError("JSON is nested too deeply") from None
    if not isinstance(data, dict) or not isinstance(data.get("runs"), list):
        raise ValueError("not a SARIF log (no runs array)")
    if not data["runs"]:
        raise ValueError("SARIF log has no run")
    results = []
    for i, run in enumerate(data["runs"]):
        if not isinstance(run, dict):
            raise ValueError(f"runs[{i}] is not an object")
        items = run.get("results")
        if not isinstance(items, list):
            raise ValueError(f"runs[{i}].results is not an array")
        for j, item in enumerate(items):
            if not isinstance(item, dict):
                raise ValueError(f"runs[{i}].results[{j}] is not an object")
        results.extend(items)
    return results


def summarize(result: dict) -> dict:
    uri, line = location(result)
    return {
        "ruleId": _text(result.get("ruleId")),
        "level": _text(result.get("level")) or "warning",
        "uri": uri,
        "line": line,
        "fingerprint": fingerprint(result),
    }


def _occurrence(result: dict) -> tuple[str, str, int | None]:
    """Fingerprint plus position; only used to pick *which* one is new."""
    commit = _text(_dict(result.get("partialFingerprints")).get("commitSha"))
    return fingerprint(result), commit, location(result)[1]


def compare(current: list[dict], baseline: list[dict] | None) -> list[dict]:
    """Return the current results not accounted for by baseline.

    Counted per fingerprint: n occurrences now and m in the baseline give
    max(0, n - m) new results. [] if there is no baseline.
    """
    if baseline is None:
        return []
    known = Counter(fingerprint(r) for r in baseline)
    # Occurrences at an unchanged position are the existing ones, so they
    # use up the baseline count first. This decides which of several
    # indistinguishable results is reported, never how many.
    unmoved = Counter(_occurrence(r) for r in baseline)
    existing = set()
    for i, r in enumerate(current):
        key = _occurrence(r)
        if unmoved[key] > 0:
            unmoved[key] -= 1
            known[key[0]] -= 1
            existing.add(i)
    new = []
    for i, r in enumerate(current):
        if i in existing:
            continue
        fp = fingerprint(r)
        if known[fp] > 0:
            known[fp] -= 1
        else:
            new.append(r)
    return new


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--current", required=True)
    ap.add_argument("--baseline")
    ap.add_argument("--baseline-status", default="")
    ap.add_argument("--baseline-reason", default="")
    ap.add_argument("--new-out")
    args = ap.parse_args()

    try:
        current = load_results(args.current)
    except (OSError, ValueError) as exc:
        print(f"::error::could not read current SARIF: {exc}")
        return 1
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

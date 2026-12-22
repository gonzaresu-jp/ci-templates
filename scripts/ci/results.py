#!/usr/bin/env python3
"""Result handling shared by all ci-templates jobs.

Subcommands (all paths are relative to the job's working directory):

  check     Record whether one scanner run succeeded.
            --tool NAME --rc N --ok 0,1 [--sarif FILE] [--allow-missing]
            An exit code outside --ok, or a SARIF file that is missing or
            not valid SARIF, is a *scan error*: it is appended to
            sarif-out/scan-errors-<job>.txt (via --job) and printed as a
            GitHub error annotation. Always exits 0 so later scanners and
            the collect step still run.

  paths [--devskim] VALUE
            Split the comma-separated paths-ignore input: items are trimmed,
            empty items dropped, items containing whitespace rejected with a
            warning. Default output: one item per line (Semgrep --exclude,
            ruff --extend-exclude). --devskim: one comma-separated glob list
            for DevSkim-Action's ignore-globs, including its defaults.

  actionlint-sarif IN.json OUT.sarif
            Convert `actionlint -format '{{json .}}'` output to SARIF so
            actionlint findings are counted like every other tool's.
            Exits 1 without leaving OUT behind when IN is not the expected
            JSON.

  gitleaks-sarif IN.sarif OUT.sarif
            Copy gitleaks' SARIF report without the personal metadata it
            adds from git (see clean_gitleaks). Exits 1 without leaving
            OUT behind when IN is not the expected SARIF.

  empty-sarif TOOL OUT.sarif
            Write a valid SARIF log with no results (e.g. OSV-Scanner found
            no lockfile at all).

  collect   Per-job aggregation. Counts findings, decides which ones are
            NEW, writes sarif-out/new-findings-<job>.json and the job
            outputs (status, total, new, errors, retention).
              fast + pull_request: results of range-scoped files (see
                --range-scoped: Semgrep with --baseline-commit, gitleaks on
                the PR commit range) are all new; results of full-scan tools
                (ruff, DevSkim, zizmor, actionlint) are new only when they
                are in a file changed by the PR.
              fast + push: nothing is new (pushes are not gated).
              deep: each SARIF file is compared with the file of the same
                name in the previous deep run's artifact (--baseline-dir,
                filled by fetch-baseline.sh). Without a usable baseline the
                job's new count is "n/a", never a silent 0.

  summary   The entry workflow's summary job: job table, severity table,
            new findings, baseline notes, scan errors; applies fail-on to
            new findings (fast pull requests only) and the scan-error
            policy (fail | warn) in every mode.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "actions", "sarif-baseline", "scripts"))
from compare_sarif import compare, load_results, location, summarize  # noqa: E402

OUT_DIR = "sarif-out"
LEVEL_RANK = {"error": 3, "warning": 2, "note": 1, "none": 0}
THRESHOLD = {"critical": 3, "high": 3, "medium": 2}
JOBS = ["hygiene", "js-ts", "csharp", "java", "python", "deps"]


# ---------------------------------------------------------------- helpers
def gh_output(**values: object) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    lines = [f"{k.replace('_', '-')}={v}" for k, v in values.items()]
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    print(" ".join(lines))


def annotate(kind: str, title: str, message: str) -> None:
    message = " ".join(str(message).split())
    print(f"::{kind} title={title}::{message}")


def errors_file(job: str) -> str:
    return os.path.join(OUT_DIR, f"scan-errors-{job}.txt")


def read_lines(path: str) -> list[str]:
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as fh:
        return [line.rstrip("\n") for line in fh if line.strip()]


def normalize_uri(uri: str) -> str:
    """Map a SARIF artifact URI to a repository-relative POSIX path."""
    u = (uri or "").replace("\\", "/")
    if u.startswith("file://"):
        u = u[len("file://"):]
    prefixes = [os.environ.get("GITHUB_WORKSPACE", ""), "/github/workspace", os.getcwd()]
    for prefix in prefixes:
        prefix = prefix.replace("\\", "/").rstrip("/")
        if prefix and (u == prefix or u.startswith(prefix + "/")):
            u = u[len(prefix):]
            break
    while u.startswith("./"):
        u = u[2:]
    return u.lstrip("/")


def uri_in_changed(uri: str, changed: set) -> bool:
    """True when a SARIF URI names one of the PR-changed files.

    SARIF artifact URIs are RFC 3986 references, so tools emitting
    file:// URIs percent-encode spaces and non-ASCII characters, while
    `git diff --name-only` returns raw paths. Match both the raw and
    the percent-decoded form so a literal "%" in a path reported by a
    non-encoding tool still matches.
    """
    normalized = normalize_uri(uri)
    return normalized in changed or urllib.parse.unquote(normalized) in changed


def level_of(result: dict) -> str:
    level = result.get("level")
    return level if isinstance(level, str) and level in LEVEL_RANK else "warning"


def effective_level(sarif_name: str, result: dict) -> str:
    """Level used for counting and for the fail-on policy.

    gitleaks reports every finding at SARIF ``warning`` (= medium), so a
    newly committed secret would not trip ``fail-on: high``. A leaked
    secret is not a medium finding: ci-templates promotes gitleaks
    results to ``error`` (= high) when it aggregates them. The level in
    the SARIF artifact stays as gitleaks wrote it.
    """
    if sarif_name == "gitleaks.sarif":
        return "error"
    return level_of(result)


# ---------------------------------------------------------------- paths
DEVSKIM_DEFAULT_GLOBS = ["**/.git/**", "**/bin/**"]


def split_paths(value: str) -> list[str]:
    items = []
    for raw in (value or "").split(","):
        item = raw.strip()
        if not item:
            continue
        if any(ch.isspace() for ch in item):
            # stderr: stdout of `paths` is consumed as data
            print(f"warning: paths-ignore item with whitespace ignored: '{item}'", file=sys.stderr)
            continue
        items.append(item)
    return items


def devskim_globs(items: list[str]) -> list[str]:
    globs = list(DEVSKIM_DEFAULT_GLOBS)
    for item in items:
        item = item.strip("/")
        if item.startswith("./"):
            item = item[2:]
        base = item if item.startswith("**/") else f"**/{item}"
        if any(ch in item for ch in "*?["):
            globs.append(base)
        else:  # a plain name/path: the entry itself and everything below it
            globs += [base, f"{base}/**"]
    return globs


def cmd_paths(a: argparse.Namespace) -> int:
    items = split_paths(a.value)
    if a.devskim:
        print(",".join(devskim_globs(items)))
    elif a.joined:
        print(",".join(items))
    else:
        for item in items:
            print(item)
    return 0


# ---------------------------------------------------------------- check
def cmd_check(a: argparse.Namespace) -> int:
    ok = {int(x) for x in a.ok.split(",") if x.strip()}
    problems = []
    if a.fail:
        problems.append(a.fail)
    elif a.rc not in ok:
        problems.append(f"exited with code {a.rc} (expected {sorted(ok)})")
    if a.sarif:
        if not os.path.isfile(a.sarif):
            if not a.allow_missing:
                problems.append(f"produced no {os.path.basename(a.sarif)}")
        else:
            try:
                load_results(a.sarif)
            except (OSError, ValueError) as exc:
                problems.append(f"wrote an invalid SARIF file {os.path.basename(a.sarif)} ({exc})")
    os.makedirs(OUT_DIR, exist_ok=True)
    if problems:
        msg = f"{a.tool}: " + "; ".join(problems)
        with open(errors_file(a.job), "a", encoding="utf-8") as fh:
            fh.write(msg + "\n")
        annotate("error", "ci-templates scan error", msg)
    else:
        print(f"{a.tool}: ok (exit {a.rc})")
    return 0


# ---------------------------------------------------------------- SARIF writers
def sarif_log(tool: str, results: list[dict], uri: str) -> dict:
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{"tool": {"driver": {"name": tool, "informationUri": uri}}, "results": results}],
    }


def convert(a: argparse.Namespace, tool: str, build) -> int:
    """Write build(a.input) to a.output, or fail leaving no output at all."""
    if os.path.exists(a.output):
        os.remove(a.output)
    try:
        log = build(a.input)
    except RecursionError:
        annotate("error", "ci-templates scan error", f"{tool}: report is nested too deeply")
        return 1
    except (OSError, ValueError) as exc:
        annotate("error", "ci-templates scan error", f"{tool}: unusable report ({exc})")
        return 1
    with open(a.output, "w", encoding="utf-8") as fh:
        json.dump(log, fh, indent=2)
    print(f"{tool}: {sum(len(r['results']) for r in log['runs'])} finding(s) -> {a.output}")
    return 0


def field(item: dict, name: str, kind: type, default):
    """item[name] checked against kind; default when absent or null."""
    value = item.get(name)
    if value is None:
        return default
    if not isinstance(value, kind) or isinstance(value, bool):
        raise ValueError(f"'{name}' is not of type {kind.__name__}")
    return value


def actionlint_log(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        items = json.load(fh)
    # A clean run prints "[]" (observed with the pinned version), so empty
    # output or null means the output is broken, not that nothing was found.
    if not isinstance(items, list):
        raise ValueError("not a JSON array")
    results = []
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            raise ValueError(f"item {i} is not an object")
        message, kind = field(it, "message", str, ""), field(it, "kind", str, "unknown")
        filepath = field(it, "filepath", str, "")
        line, column = field(it, "line", int, 1) or 1, field(it, "column", int, 1) or 1
        print(f"{filepath}:{line}:{column}: {message} [{kind}]")
        results.append({
            "ruleId": f"actionlint/{kind}",
            # actionlint has no severities; every finding is a real defect
            # in a workflow file, reported as "warning" (= medium).
            "level": "warning",
            "message": {"text": message},
            "locations": [{"physicalLocation": {
                "artifactLocation": {"uri": normalize_uri(filepath)},
                "region": {"startLine": line, "startColumn": column,
                           "snippet": {"text": field(it, "snippet", str, "").split("\n")[0]}},
            }}],
        })
    return sarif_log("actionlint", results, "https://github.com/rhysd/actionlint")


def cmd_actionlint_sarif(a: argparse.Namespace) -> int:
    return convert(a, "actionlint", actionlint_log)


# What survives of a gitleaks result. These are allowlists, so metadata
# that a later gitleaks version adds is dropped until someone reviews it.
GITLEAKS_RESULT_KEYS = ("ruleId", "ruleIndex", "level", "message", "locations")
GITLEAKS_FINGERPRINT_KEYS = ("commitSha",)


def clean_gitleaks(path: str) -> dict:
    """gitleaks' SARIF log without personal metadata.

    Even with --redact, gitleaks 8.30.1 puts the commit's author name,
    e-mail address, date and complete commit message into every result's
    partialFingerprints. The message is not redacted either, so it can
    repeat a secret. None of it is needed for triage: rule, file, line and
    commit SHA are kept, which is also what a .gitleaksignore entry is
    made of, and whoever may read the repository can look up the rest
    from the SHA.
    """
    load_results(path)  # validates runs and results
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    runs = []
    for run in data["runs"]:
        results = []
        for r in run["results"]:
            kept = {k: r[k] for k in GITLEAKS_RESULT_KEYS if k in r}
            prints = field(r, "partialFingerprints", dict, {})
            prints = {k: field(prints, k, str, "") for k in GITLEAKS_FINGERPRINT_KEYS if k in prints}
            if prints:
                kept["partialFingerprints"] = prints
            results.append(kept)
        runs.append({"tool": field(run, "tool", dict, {}), "results": results})
    return {k: data[k] for k in ("$schema", "version") if k in data} | {"runs": runs}


def cmd_gitleaks_sarif(a: argparse.Namespace) -> int:
    return convert(a, "gitleaks", clean_gitleaks)


def cmd_empty_sarif(a: argparse.Namespace) -> int:
    with open(a.output, "w", encoding="utf-8") as fh:
        json.dump(sarif_log(a.tool, [], ""), fh, indent=2)
    return 0


# ---------------------------------------------------------------- collect
def changed_files(base: str, head: str) -> set[str] | None:
    if not base or not head:
        return None
    proc = subprocess.run(["git", "diff", "--name-only", "-z", f"{base}...{head}"],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        return None
    return {p for p in proc.stdout.split("\0") if p}


def cmd_collect(a: argparse.Namespace) -> int:
    job, mode, event = a.job, a.mode, a.event
    retention = "30" if mode == "deep" else "7"
    report = {"job": job, "mode": mode, "event": event, "status": "ran",
              "total": 0, "new_count": None, "new_basis": "", "new": [],
              "baseline_status": "", "baseline_reason": "", "errors": [], "notes": []}
    os.makedirs(OUT_DIR, exist_ok=True)

    if a.skipped:
        report.update(status="skipped", new_count=0, new_basis="skipped")
        report["notes"].append(a.skipped)
        write_report(job, report)
        gh_output(status="skipped", total=0, new=0, errors=0, retention=retention)
        return 0

    errors = read_lines(errors_file(job))
    expected = [e for e in (a.expect or "").split(",") if e]
    for name in expected:
        tool = name.rsplit(".", 1)[0].split("-")[0]
        if not os.path.isfile(os.path.join(OUT_DIR, name)) and not any(
                name in e or e.startswith(tool + ":") for e in errors):
            errors.append(f"{name}: expected SARIF file is missing")

    files: dict[str, list[dict]] = {}
    for path in sorted(glob.glob(os.path.join(OUT_DIR, "*.sarif"))):
        name = os.path.basename(path)
        try:
            files[name] = load_results(path)
        except (OSError, ValueError) as exc:
            if not any(name in e for e in errors):
                errors.append(f"{name}: not valid SARIF ({exc})")
    report["total"] = sum(len(r) for r in files.values())

    new: list[dict] = []
    if mode == "fast" and event == "pull_request":
        range_scoped = {n for n in (a.range_scoped or "").split(",") if n}
        changed = changed_files(a.base_sha, a.head_sha)
        report["new_basis"] = "pull request: range-scoped tools + full-scan findings in changed files"
        if changed is None and any(n not in range_scoped for n in files):
            report["notes"].append("could not list the files changed by the pull request; "
                                   "all full-scan findings are treated as new")
        for name, results in files.items():
            for r in results:
                if name in range_scoped or changed is None or uri_in_changed(location(r)[0], changed):
                    new.append(dict(summarize(r), level=effective_level(name, r),
                                    file=name, uri=normalize_uri(location(r)[0])))
        report["new_count"] = len(new)
    elif mode == "deep":
        status = read_first(os.path.join(a.baseline_dir, "status")) if a.baseline_dir else "error"
        reason = read_first(os.path.join(a.baseline_dir, "reason")) if a.baseline_dir else ""
        if not a.baseline_dir:
            reason = "no baseline directory given"
        compared, missing = 0, []
        if status == "found":
            for name, results in files.items():
                prev = find_file(os.path.join(a.baseline_dir, "files"), name)
                if prev is None:
                    missing.append(name)
                    continue
                try:
                    baseline = load_results(prev)
                except (OSError, ValueError) as exc:
                    missing.append(f"{name} (unreadable: {exc})")
                    continue
                compared += 1
                for r in compare(results, baseline):
                    new.append(dict(summarize(r), level=effective_level(name, r),
                                    file=name, uri=normalize_uri(location(r)[0])))
            if missing:
                report["notes"].append("no previous file to compare for: " + ", ".join(missing))
            if files and compared == 0:
                status, reason = "missing", "previous artifact has none of this run's SARIF files"
            elif missing:
                status = "partial"
        report["baseline_status"], report["baseline_reason"] = status, reason
        report["new_basis"] = "deep: fingerprint diff against the previous scheduled run"
        report["new_count"] = len(new) if (status in ("found", "partial") or not files) else None
    else:
        report["new_basis"] = f"{event or 'non-PR'} event: findings are treated as existing"
        report["new_count"] = 0

    report["new"] = new
    report["errors"] = errors
    write_report(job, report)
    for e in errors:
        print(f"scan error: {e}")
    gh_output(status="ran", total=report["total"],
              new="n/a" if report["new_count"] is None else report["new_count"],
              errors=len(errors), retention=retention)
    return 0


def read_first(path: str) -> str:
    lines = read_lines(path)
    return lines[0] if lines else ""


def find_file(root: str, name: str) -> str | None:
    for dirpath, _, filenames in os.walk(root):
        if name in filenames:
            return os.path.join(dirpath, name)
    return None


def load_report(path: str) -> dict:
    """A new-findings-*.json report; ValueError when it is not usable."""
    with open(path, encoding="utf-8") as fh:
        try:
            data = json.load(fh)
        except RecursionError:
            raise ValueError("JSON is nested too deeply") from None
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    for key in ("job", "mode", "status", "baseline_status", "baseline_reason"):
        data[key] = field(data, key, str, "")
    data["total"] = field(data, "total", int, 0)
    field(data, "new_count", int, None)  # null = could not be determined
    for key, kind in (("errors", str), ("notes", str), ("new", dict)):
        data[key] = field(data, key, list, [])
        if not all(isinstance(x, kind) for x in data[key]):
            raise ValueError(f"'{key}' has an item that is not of type {kind.__name__}")
    for item in data["new"]:
        for key in ("ruleId", "level", "uri", "file"):
            item[key] = field(item, key, str, "")
        field(item, "line", int, None)
    return data


def load_needs(text: str, errors: list[str]) -> dict:
    """The `needs` context; problems are appended to errors."""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        errors.append("the job results (NEEDS_JSON) are missing or not a JSON object; "
                      "which jobs ran is unknown")
        return {}
    needs = {}
    for job, info in data.items():
        if (not isinstance(info, dict) or not isinstance(info.get("result"), str)
                or not isinstance(info.get("outputs") or {}, dict)):
            errors.append(f"job {job}: unusable entry in the job results (NEEDS_JSON)")
            continue
        needs[job] = info
    return needs


def write_report(job: str, report: dict) -> None:
    with open(os.path.join(OUT_DIR, f"new-findings-{job}.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)


# ---------------------------------------------------------------- summary
def cmd_summary(a: argparse.Namespace) -> int:
    env = os.environ
    mode, event = env.get("MODE", "fast"), env.get("EVENT_NAME", "")
    fail_on = (env.get("FAIL_ON") or "none").strip().lower()
    scan_error = (env.get("SCAN_ERROR") or "fail").strip().lower()
    visibility = env.get("VISIBILITY", "")
    sarif_dir = a.dir

    errors: list[str] = []
    needs = load_needs(env.get("NEEDS_JSON") or "", errors)
    notes: list[str] = [n for n in (env.get("DETECT_NOTES") or "").split("|") if n.strip()]
    if fail_on not in ("none", *THRESHOLD):
        errors.append(f"input fail-on='{fail_on}' is not one of none, medium, high, critical")
    if scan_error not in ("fail", "warn"):
        errors.append(f"input scan-error='{scan_error}' is not one of fail, warn")
        scan_error = "fail"
    if env.get("DOWNLOAD_OUTCOME", "success") not in ("success", ""):
        errors.append("downloading this run's SARIF artifacts failed")

    reports = {}
    for path in sorted(glob.glob(os.path.join(sarif_dir, "new-findings-*.json"))):
        try:
            data = load_report(path)
            reports[data.get("job") or os.path.basename(path)[13:-5]] = data
        except (OSError, ValueError) as exc:
            errors.append(f"{os.path.basename(path)}: unreadable ({exc})")

    job_rows = []
    for job in JOBS:
        info = needs.get(job, {})
        result = info.get("result", "skipped")
        out = info.get("outputs", {}) or {}
        rep = reports.get(job)
        if result == "skipped":
            job_rows.append((job, "not run", "-", "-", "-"))
            continue
        if result != "success":
            errors.append(f"job {job} finished with result '{result}'")
            job_rows.append((job, f"**{result}**", "-", "-", "-"))
            continue
        if out.get("status") == "skipped" and rep is None:
            job_rows.append((job, "skipped (public repository: SAST covered by CodeQL default setup)", "-", "-", "0"))
            continue
        if rep is None:
            errors.append(f"job {job} succeeded but its new-findings report is missing")
            job_rows.append((job, "**no report**", out.get("total", "-"), out.get("new", "-"), "-"))
            continue
        for e in rep.get("errors", []):
            errors.append(f"{job}: {e}")
        if rep.get("status") == "skipped":
            job_rows.append((job, "skipped: " + "; ".join(rep.get("notes", [])), "-", "-", "0"))
            continue
        new = rep.get("new_count")
        job_rows.append((job, "ran", str(rep.get("total", 0)), "n/a" if new is None else str(new),
                         str(len(rep.get("errors", [])))))

    sev_rows = []
    for path in sorted(glob.glob(os.path.join(sarif_dir, "*.sarif"))):
        try:
            results = load_results(path)
        except (OSError, ValueError) as exc:
            name = os.path.basename(path)
            if not any(name in e for e in errors):  # already reported by its job
                errors.append(f"{name}: not valid SARIF ({exc})")
            continue
        counts = {"error": 0, "warning": 0, "note": 0, "none": 0}
        for r in results:
            counts[effective_level(os.path.basename(path), r)] += 1
        sev_rows.append((os.path.basename(path), counts["error"], counts["warning"],
                         counts["note"], sum(counts.values())))

    new_items = [dict(n, job=job) for job, rep in reports.items() for n in rep.get("new", [])]
    threshold = THRESHOLD.get(fail_on)
    gated = mode == "fast" and event == "pull_request"
    worst = max((LEVEL_RANK.get(n.get("level"), 2) for n in new_items), default=0)
    fail_findings = threshold is not None and gated and worst >= threshold
    fail_errors = bool(errors) and scan_error == "fail"

    L: list[str] = []
    L += ["## Security summary (ci-templates)", "",
          f"- Repository visibility: **{visibility}** ({env.get('VISIBILITY_SOURCE', 'unknown source')})",
          f"- Mode: **{mode}** (event: {event})",
          f"- Profiles: `{env.get('PROFILES', '[]')}`"]
    if visibility == "public":
        L.append("- SAST: skipped by ci-templates; CodeQL default setup covers public repositories.")
    L += ["", "### Findings per job", "",
          "| Job | Status | Total | New | Scan errors |", "|---|---|---:|---:|---:|"]
    L += [f"| {j} | {s} | {t} | {n} | {e} |" for j, s, t, n, e in job_rows]
    L += ["", "How *New* is decided: fast pull request = findings of Semgrep/gitleaks "
          "(already limited to the PR) plus findings of full-scan tools (ruff, DevSkim, "
          "zizmor, actionlint) located in files the PR changed; push = nothing is new; "
          "deep = difference to the previous scheduled run (`n/a` = no usable baseline). "
          "See docs/TRIAGE.md."]
    L += ["", "### Findings per SARIF file (by severity)", ""]
    if sev_rows:
        L += ["| File | error | warning | note | total |", "|---|---:|---:|---:|---:|"]
        L += [f"| {f} | {e} | {w} | {n} | {t} |" for f, e, w, n, t in sev_rows]
    else:
        L.append("No SARIF artifacts were produced in this run.")
    if new_items:
        L += ["", f"### New findings ({len(new_items)})", "",
              "| Job | Tool file | Rule | Level | Location |", "|---|---|---|---|---|"]
        for n in new_items[:50]:
            loc = n.get("uri", "") + (f":{n['line']}" if n.get("line") else "")
            L.append(f"| {n['job']} | {n.get('file', '')} | `{n.get('ruleId', '')}` | {n.get('level', '')} | `{loc}` |")
        if len(new_items) > 50:
            L.append(f"| … | | {len(new_items) - 50} more in the new-findings-*.json artifacts | | |")
    baseline_notes = []
    for job, rep in reports.items():
        st = rep.get("baseline_status")
        if rep.get("mode") == "deep" and st and st != "found":
            baseline_notes.append(f"- {job}: baseline **{st}** — {rep.get('baseline_reason', '')}. "
                                  + ("New findings could not be determined (shown as n/a)."
                                     if rep.get("new_count") is None else "Only some files were compared."))
        for note in rep.get("notes", []):
            if rep.get("status") != "skipped":
                baseline_notes.append(f"- {job}: {note}")
    if baseline_notes or notes:
        L += ["", "### Notes", ""] + [f"- {n}" for n in notes] + baseline_notes
    if errors:
        L += ["", f"### Scan errors ({len(errors)})", "",
              "A scanner failed, crashed or produced no/invalid SARIF. Its findings are "
              "unknown, so this run cannot be treated as clean."]
        L += [f"- {e}" for e in errors]
    L += ["", "Severity labels are the tools' own, with one exception: gitleaks findings "
          "(reported by gitleaks at `warning`) are counted as `error` here, so a newly "
          "committed secret trips `fail-on: high`. SARIF levels map as: error = high/critical, "
          "warning = medium, note = low/info. Because SARIF has a single `error` level, "
          "`fail-on: critical` behaves exactly like `fail-on: high`.", ""]
    if threshold is None:
        L.append("fail-on is `none`: this run never fails on findings.")
    elif fail_findings:
        L.append(f"**fail-on `{fail_on}` triggered** by new findings at or above the threshold.")
    else:
        L.append(f"fail-on `{fail_on}`: not triggered (mode={mode}, event={event}; "
                 "fail-on applies to new findings on pull requests in fast mode only).")
    if errors:
        L.append(f"scan-error policy `{scan_error}`: "
                 + ("**this run fails because of the scan errors above.**" if fail_errors
                    else "scan errors are reported but do not fail the run."))
        for e in errors:
            annotate("error" if fail_errors else "warning", "ci-templates scan error", e)

    text = "\n".join(L) + "\n"
    print(text)
    if env.get("GITHUB_STEP_SUMMARY"):
        with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8", errors="backslashreplace") as fh:
            fh.write(text)
    return 1 if (fail_findings or fail_errors) else 0


# ---------------------------------------------------------------- main
def main() -> int:
    # Tool output may hold characters that cannot be encoded (lone
    # surrogates from JSON escapes); printing them must not abort a job.
    sys.stdout.reconfigure(errors="backslashreplace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check")
    c.add_argument("--job", required=True)
    c.add_argument("--tool", required=True)
    c.add_argument("--rc", type=int, default=0)
    c.add_argument("--fail", default="", help="record this reason as a scan error")
    c.add_argument("--ok", default="0")
    c.add_argument("--sarif")
    c.add_argument("--allow-missing", action="store_true")

    c = sub.add_parser("paths")
    c.add_argument("--devskim", action="store_true")
    c.add_argument("--joined", action="store_true")
    c.add_argument("value", nargs="?", default="")

    c = sub.add_parser("actionlint-sarif")
    c.add_argument("input")
    c.add_argument("output")

    c = sub.add_parser("empty-sarif")
    c.add_argument("tool")
    c.add_argument("output")

    c = sub.add_parser("collect")
    c.add_argument("--job", required=True)
    c.add_argument("--mode", default=os.environ.get("MODE", "fast"))
    c.add_argument("--event", default=os.environ.get("EVENT_NAME", ""))
    c.add_argument("--expect", default="")
    c.add_argument("--range-scoped", default="")
    c.add_argument("--base-sha", default=os.environ.get("BASE_SHA", ""))
    c.add_argument("--head-sha", default=os.environ.get("HEAD_SHA", ""))
    c.add_argument("--baseline-dir", default="")
    c.add_argument("--skipped", default="")

    c = sub.add_parser("summary")
    c.add_argument("--dir", default="all-sarif")

    c = sub.add_parser("gitleaks-sarif")
    c.add_argument("input")
    c.add_argument("output")

    a = ap.parse_args()
    return {"check": cmd_check, "paths": cmd_paths, "actionlint-sarif": cmd_actionlint_sarif,
            "gitleaks-sarif": cmd_gitleaks_sarif,
            "empty-sarif": cmd_empty_sarif, "collect": cmd_collect,
            "summary": cmd_summary}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())

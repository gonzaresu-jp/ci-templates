#!/usr/bin/env python3
"""Unit tests for scripts/ci/results.py and compare_sarif.py (stdlib only).

Run: python3 scripts/ci/test_results.py   (selftest runs this on every PR)
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "results.py")
sys.path.insert(0, HERE)
import results  # noqa: E402


def sarif(items, tool="t"):
    return {"version": "2.1.0", "runs": [{"tool": {"driver": {"name": tool}}, "results": [
        {"ruleId": rule, "level": level, "message": {"text": rule},
         "locations": [{"physicalLocation": {"artifactLocation": {"uri": uri},
                                             "region": {"startLine": 1, "snippet": {"text": snip}}}}]}
        for rule, uri, snip, level in items]}]}


def write(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(data if isinstance(data, str) else json.dumps(data))


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def run(args, cwd, env=None):
    e = dict(os.environ, GITHUB_OUTPUT=os.path.join(cwd, "gh_output"))
    e.pop("GITHUB_STEP_SUMMARY", None)
    e.update(env or {})
    p = subprocess.run([sys.executable, RESULTS, *args], cwd=cwd, env=e, capture_output=True, text=True)
    out = {}
    if os.path.exists(os.path.join(cwd, "gh_output")):
        with open(os.path.join(cwd, "gh_output"), encoding="utf-8") as fh:
            for line in fh:
                k, _, v = line.rstrip("\n").partition("=")
                out[k] = v
        os.remove(os.path.join(cwd, "gh_output"))
    return p, out


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid"))
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=cwd, capture_output=True, text=True).stdout.strip()


class Paths(unittest.TestCase):
    def test_trim_and_reject_whitespace(self):
        self.assertEqual(results.split_paths(" dist , generated/** ,,bad item"), ["dist", "generated/**"])

    def test_devskim_globs_keep_defaults(self):
        globs = results.devskim_globs(["dist", "gen/**"])
        self.assertEqual(globs[:2], results.DEVSKIM_DEFAULT_GLOBS)
        self.assertIn("**/dist/**", globs)
        self.assertIn("**/gen/**", globs)

    def test_normalize_uri(self):
        os.environ["GITHUB_WORKSPACE"] = "/home/runner/work/r/r"
        self.assertEqual(results.normalize_uri("file:///home/runner/work/r/r/a/b.py"), "a/b.py")
        self.assertEqual(results.normalize_uri("/github/workspace/x.cs"), "x.cs")
        self.assertEqual(results.normalize_uri("./.github\\workflows\\a.yml"), ".github/workflows/a.yml")

    def test_uri_in_changed_percent_decoding(self):
        changed = {"dir with space/\u65e5\u672c\u8a9e.py", "literal%20name.py"}
        self.assertTrue(results.uri_in_changed(
            "file:///github/workspace/dir%20with%20space/%E6%97%A5%E6%9C%AC%E8%AA%9E.py", changed))
        self.assertTrue(results.uri_in_changed("literal%20name.py", changed))
        self.assertFalse(results.uri_in_changed("other%20file.py", changed))


class Check(unittest.TestCase):
    def test_rc_and_sarif(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "sarif-out/ok.sarif"), sarif([]))
            write(os.path.join(d, "sarif-out/bad.sarif"), "{")
            run(["check", "--job", "j", "--tool", "a", "--rc", "0", "--sarif", "sarif-out/ok.sarif"], d)
            run(["check", "--job", "j", "--tool", "b", "--rc", "7", "--sarif", "sarif-out/ok.sarif"], d)
            run(["check", "--job", "j", "--tool", "c", "--rc", "0", "--sarif", "sarif-out/bad.sarif"], d)
            run(["check", "--job", "j", "--tool", "d", "--rc", "1", "--ok", "0,1", "--sarif", "sarif-out/none.sarif"], d)
            with open(os.path.join(d, "sarif-out/scan-errors-j.txt"), encoding="utf-8") as fh:
                errs = fh.read().splitlines()
            self.assertEqual([e.split(":")[0] for e in errs], ["b", "c", "d"])


class Collect(unittest.TestCase):
    def test_fast_pr_new_is_range_plus_changed_files(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "old.py"), "x\n")
            git(d, "init", "-q")
            git(d, "add", "-A")
            base = git(d, "commit", "-qm", "base")
            write(os.path.join(d, "new.py"), "y\n")
            git(d, "add", "-A")
            head = git(d, "commit", "-qm", "pr")
            write(os.path.join(d, "sarif-out/semgrep-x.sarif"), sarif([("s1", "old.py", "a", "error")]))
            write(os.path.join(d, "sarif-out/ruff.sarif"),
                  sarif([("r1", "old.py", "b", "error"), ("r2", "file://" + d.replace("\\", "/") + "/new.py", "c", "warning")]))
            _, out = run(["collect", "--job", "x", "--mode", "fast", "--event", "pull_request",
                          "--expect", "semgrep-x.sarif,ruff.sarif", "--range-scoped", "semgrep-x.sarif",
                          "--base-sha", base, "--head-sha", head], d, {"GITHUB_WORKSPACE": d})
            self.assertEqual((out["total"], out["new"], out["errors"]), ("3", "2", "0"))
            rep = load(os.path.join(d, "sarif-out/new-findings-x.json"))
            self.assertEqual(sorted(n["ruleId"] for n in rep["new"]), ["r2", "s1"])

    def test_gitleaks_findings_are_promoted_to_error(self):
        # gitleaks reports secrets at SARIF "warning"; aggregation must
        # promote them so fail-on: high gates a newly committed secret.
        self.assertEqual(results.effective_level("gitleaks.sarif", {"level": "warning"}), "error")
        self.assertEqual(results.effective_level("zizmor.sarif", {"level": "warning"}), "warning")
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "sarif-out/gitleaks.sarif"),
                  sarif([("generic-api-key", "a.txt", "s", "warning")], tool="gitleaks"))
            run(["collect", "--job", "hygiene", "--mode", "fast", "--event", "pull_request",
                 "--expect", "gitleaks.sarif", "--range-scoped", "gitleaks.sarif"], d)
            rep = load(os.path.join(d, "sarif-out/new-findings-hygiene.json"))
            self.assertEqual([n["level"] for n in rep["new"]], ["error"])

    def test_push_is_never_new(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "sarif-out/a.sarif"), sarif([("r", "f", "s", "error")]))
            _, out = run(["collect", "--job", "x", "--mode", "fast", "--event", "push", "--expect", "a.sarif"], d)
            self.assertEqual((out["total"], out["new"]), ("1", "0"))

    def test_missing_expected_sarif_is_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "sarif-out"))
            _, out = run(["collect", "--job", "x", "--mode", "fast", "--event", "push", "--expect", "zizmor.sarif"], d)
            self.assertEqual(out["errors"], "1")

    def _deep(self, d, status, files):
        write(os.path.join(d, "sarif-out/semgrep-x.sarif"), sarif([("a", "f", "1", "error"), ("b", "f", "2", "error")]))
        write(os.path.join(d, "sarif-out/devskim.sarif"), sarif([("c", "g", "3", "warning")]))
        write(os.path.join(d, "base/status"), status + "\n")
        write(os.path.join(d, "base/reason"), "r\n")
        for name, data in files.items():
            write(os.path.join(d, "base/files/security-sarif-x-abc", name), data)
        return run(["collect", "--job", "x", "--mode", "deep", "--event", "schedule",
                    "--baseline-dir", "base"], d)[1]

    def test_deep_baseline_found_compares_per_file(self):
        with tempfile.TemporaryDirectory() as d:
            out = self._deep(d, "found", {
                "semgrep-x.sarif": json.dumps(sarif([("a", "f", "1", "error")])),
                # a DevSkim result must not be matched against Semgrep's file
                "devskim.sarif": json.dumps(sarif([("c", "g", "3", "warning")]))})
            self.assertEqual(out["new"], "1")

    def test_deep_partial_baseline(self):
        with tempfile.TemporaryDirectory() as d:
            out = self._deep(d, "found", {"semgrep-x.sarif": json.dumps(sarif([]))})
            self.assertEqual(out["new"], "2")
            rep = load(os.path.join(d, "sarif-out/new-findings-x.json"))
            self.assertEqual(rep["baseline_status"], "partial")

    def test_deep_without_baseline_is_not_zero(self):
        for status in ("error", "missing"):
            with tempfile.TemporaryDirectory() as d:
                self.assertEqual(self._deep(d, status, {})["new"], "n/a")


class Summary(unittest.TestCase):
    def _summary(self, d, needs, fail_on="high", scan_error="fail", event="pull_request", mode="fast"):
        env = {"MODE": mode, "EVENT_NAME": event, "FAIL_ON": fail_on, "SCAN_ERROR": scan_error,
               "VISIBILITY": "private", "NEEDS_JSON": json.dumps(needs)}
        return run(["summary", "--dir", "all"], d, env)[0]

    def _report(self, d, job, new=(), errors=()):
        write(os.path.join(d, f"all/new-findings-{job}.json"),
              {"job": job, "mode": "fast", "status": "ran", "total": len(new), "new_count": len(new),
               "new": [{"ruleId": "r", "level": lv, "uri": "f"} for lv in new], "errors": list(errors)})

    def test_fail_on_applies_to_new_findings(self):
        with tempfile.TemporaryDirectory() as d:
            self._report(d, "hygiene", new=["warning"])
            needs = {"hygiene": {"result": "success", "outputs": {"status": "ran"}}}
            self.assertEqual(self._summary(d, needs, fail_on="high").returncode, 0)
            self.assertEqual(self._summary(d, needs, fail_on="medium").returncode, 1)
            self.assertEqual(self._summary(d, needs, fail_on="medium", event="push").returncode, 0)

    def test_scan_errors_fail_unless_warn(self):
        with tempfile.TemporaryDirectory() as d:
            self._report(d, "hygiene", errors=["zizmor: exited with code 1"])
            needs = {"hygiene": {"result": "success", "outputs": {"status": "ran"}}}
            self.assertEqual(self._summary(d, needs, fail_on="none").returncode, 1)
            self.assertEqual(self._summary(d, needs, fail_on="none", scan_error="warn").returncode, 0)
            self.assertEqual(self._summary(d, needs, fail_on="none", mode="deep", event="schedule").returncode, 1)

    def test_failed_job_or_missing_report_is_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "all"))
            failed = {"hygiene": {"result": "failure", "outputs": {}}}
            self.assertEqual(self._summary(d, failed, fail_on="none").returncode, 1)
            no_report = {"hygiene": {"result": "success", "outputs": {"status": "ran"}}}
            self.assertEqual(self._summary(d, no_report, fail_on="none").returncode, 1)
            skipped = {"js-ts": {"result": "success", "outputs": {"status": "skipped"}}}
            self.assertEqual(self._summary(d, skipped, fail_on="none").returncode, 0)


if __name__ == "__main__":
    unittest.main(verbosity=1)

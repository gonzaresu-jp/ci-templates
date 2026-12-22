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
import compare_sarif  # noqa: E402  (path set up by results)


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


def res(rule="r", uri="f", snip="REDACTED", line=1, commit=None):
    r = {"ruleId": rule, "message": {"text": "m"},
         "locations": [{"physicalLocation": {"artifactLocation": {"uri": uri},
                                             "region": {"startLine": line, "snippet": {"text": snip}}}}]}
    if commit:
        r["partialFingerprints"] = {"commitSha": commit}
    return r


class Compare(unittest.TestCase):
    def test_counts_identical_fingerprints(self):
        one, two = res(line=1, commit="a"), res(line=9, commit="b")
        self.assertEqual(results.compare([one, two], [one]), [two])
        # the reported one is the one that was not there before, in any order
        self.assertEqual(results.compare([two, one], [one]), [two])
        self.assertEqual(results.compare([one, two], [two, one]), [])
        self.assertEqual(len(results.compare([one, two, two], [])), 3)

    def test_moving_or_removing_is_not_new(self):
        self.assertEqual(results.compare([res(line=50), res(line=60)], [res(line=1), res(line=2)]), [])
        self.assertEqual(results.compare([res(line=2)], [res(line=1), res(line=2)]), [])
        # history rewritten: same findings, other commit SHAs
        self.assertEqual(results.compare([res(commit="x")], [res(commit="a")]), [])

    def test_position_never_changes_the_count(self):
        # one moved to the other's old line and one was added
        cur = [res(line=2), res(line=3), res(line=4)]
        self.assertEqual(len(results.compare(cur, [res(line=1), res(line=2)])), 1)

    def test_no_baseline(self):
        self.assertEqual(results.compare([res()], None), [])

    def test_cli_counts_and_rejects_bad_current(self):
        with tempfile.TemporaryDirectory() as d:
            log = lambda rs: {"runs": [{"results": rs}]}
            write(os.path.join(d, "cur.sarif"), log([res(line=1), res(line=2)]))
            write(os.path.join(d, "prev.sarif"), log([res(line=1)]))
            write(os.path.join(d, "bad.sarif"), "{")
            cli = lambda cur: subprocess.run(
                [sys.executable, compare_sarif.__file__, "--current", cur, "--baseline", "prev.sarif"],
                cwd=d, capture_output=True, text=True, env={k: v for k, v in os.environ.items() if k != "GITHUB_OUTPUT"})
            self.assertIn("new-count=1\n", cli("cur.sarif").stdout)
            p = cli("bad.sarif")
            self.assertEqual(p.returncode, 1)
            self.assertNotIn("Traceback", p.stderr)


WRONG = [None, 1, True, "s", [], {}, [None], [1], ["s"], [[]], [{}]]


class DefensiveParsing(unittest.TestCase):
    def test_load_results_rejects_what_is_not_a_result_list(self):
        bad = [[], "x", None, {}, {"runs": None}, {"runs": {}}, {"runs": []}, {"runs": [None]}, {"runs": ["x"]},
               {"runs": [{}]}, {"runs": [{"results": None}]}, {"runs": [{"results": {}}]},
               {"runs": [{"results": [None]}]}, {"runs": [{"results": [{}, "x"]}]},
               {"runs": [{"results": []}, {"results": 0}]}]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.sarif")
            for data in bad:
                write(path, json.dumps(data))
                with self.subTest(data=data), self.assertRaises(ValueError):
                    results.load_results(path)
            write(path, "[" * 200000)
            with self.assertRaises(ValueError):
                results.load_results(path)
            write(path, {"runs": [{"results": [{"a": 1}]}, {"results": []}]})
            self.assertEqual(results.load_results(path), [{"a": 1}])

    def test_malformed_results_do_not_raise(self):
        cases = [{}]
        for w in WRONG:
            cases += [{"ruleId": w}, {"level": w}, {"message": w}, {"message": {"text": w}}, {"locations": w},
                      {"partialFingerprints": w}, {"partialFingerprints": {"commitSha": w}},
                      {"locations": [{"physicalLocation": w}]},
                      {"locations": [{"physicalLocation": {"artifactLocation": w, "region": w}}]},
                      {"locations": [{"physicalLocation": {"artifactLocation": {"uri": w},
                                                           "region": {"startLine": w, "snippet": w}}}]},
                      {"locations": [{"physicalLocation": {"region": {"snippet": {"text": w}}}}]}]
        cases.append({"message": {"text": "\ud800"}})
        for r in cases:
            with self.subTest(result=r):
                s = results.summarize(r)
                self.assertIsInstance(s["uri"], str)
                self.assertIsInstance(s["ruleId"], str)
                self.assertNotIsInstance(s["line"], (str, bool))
                self.assertIn(results.level_of(r), results.LEVEL_RANK)
                self.assertEqual(results.compare([r], [r]), [])

    def test_malformed_sarif_is_a_scan_error_not_zero_findings(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "sarif-out/a.sarif"), {"runs": [{"results": None}]})
            run(["check", "--job", "j", "--tool", "a", "--sarif", "sarif-out/a.sarif"], d)
            _, out = run(["collect", "--job", "j", "--mode", "fast", "--event", "push", "--expect", "a.sarif"], d)
            self.assertEqual(out["errors"], "1")

    def test_actionlint_sarif(self):
        with tempfile.TemporaryDirectory() as d:
            src, dst = os.path.join(d, "in.json"), os.path.join(d, "out.sarif")
            for bad in ("", "null", "{", "{}", '"x"', "[1]", '[{"line": "1"}]', '[{"message": []}]', '[{"snippet": 1}]'):
                write(src, bad)
                write(dst, "stale")
                p, _ = run(["actionlint-sarif", src, dst], d)
                with self.subTest(text=bad):
                    self.assertEqual(p.returncode, 1)
                    self.assertIn("::error", p.stdout)
                    self.assertNotIn("Traceback", p.stderr)
                    self.assertFalse(os.path.exists(dst))
            write(src, "[]")
            self.assertEqual(run(["actionlint-sarif", src, dst], d)[0].returncode, 0)
            self.assertEqual(results.load_results(dst), [])
            write(src, [{"message": "m", "filepath": "./a.yml", "line": 3, "column": 2, "kind": "k", "snippet": "s\n^"},
                        {"message": None}])
            self.assertEqual(run(["actionlint-sarif", src, dst], d)[0].returncode, 0)
            first = results.summarize(results.load_results(dst)[0])
            self.assertEqual((first["ruleId"], first["uri"], first["line"]), ("actionlint/k", "a.yml", 3))


class GitleaksSarif(unittest.TestCase):
    # Shape observed with gitleaks 8.30.1 --redact.
    PRIVATE = {"email": "alice@example.invalid", "author": "Alice Author", "date": "2026-01-01T00:00:00Z",
               "commitMessage": "do not publish\n\nSigned-off-by: Bob <bob@example.invalid>"}

    def _raw(self, **extra):
        r = res(rule="generic-api-key", uri="a.conf", line=3)
        r["partialFingerprints"] = dict(self.PRIVATE, commitSha="c" * 40)
        r["properties"] = {"tags": []}
        r.update(extra)
        return {"$schema": "s", "version": "2.1.0", "runs": [
            {"tool": {"driver": {"name": "gitleaks", "rules": [{"id": "generic-api-key"}]}}, "results": [r]}]}

    def _clean(self, d, data):
        write(os.path.join(d, "raw.sarif"), data)
        p, _ = run(["gitleaks-sarif", "raw.sarif", "out.sarif"], d)
        return p, os.path.join(d, "out.sarif")

    def test_personal_metadata_is_removed_and_triage_data_kept(self):
        with tempfile.TemporaryDirectory() as d:
            raw = self._raw(futureField={"committer": "Carol Committer"})
            raw["runs"][0]["results"][0]["partialFingerprints"]["futureKey"] = "Carol Committer"
            p, path = self._clean(d, raw)
            self.assertEqual(p.returncode, 0)
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            for private in ("alice", "Alice", "2026-01-01", "do not publish", "bob@", "Carol"):
                self.assertNotIn(private, text)
                self.assertNotIn(private, p.stdout + p.stderr)
            log = load(path)
            before, after = raw["runs"][0], log["runs"][0]
            self.assertEqual(after["tool"], before["tool"])
            self.assertEqual(after["results"][0]["partialFingerprints"], {"commitSha": "c" * 40})
            self.assertEqual(results.summarize(after["results"][0]), results.summarize(before["results"][0]))
            # a baseline written before metadata was removed still matches
            self.assertEqual(results.compare(after["results"], before["results"]), [])

    def test_failure_leaves_no_output(self):
        for bad in ("{", {"runs": [{"results": None}]}, self._raw(partialFingerprints=["Alice Author"]),
                    self._raw(partialFingerprints={"commitSha": ["Alice Author"]})):
            with tempfile.TemporaryDirectory() as d:
                write(os.path.join(d, "out.sarif"), "stale")
                p, path = self._clean(d, bad)
                self.assertEqual(p.returncode, 1)
                self.assertFalse(os.path.exists(path))
                self.assertNotIn("Alice", p.stdout + p.stderr)
                self.assertNotIn("Traceback", p.stderr)


class Summary(unittest.TestCase):
    def test_broken_inputs_are_errors_not_crashes(self):
        ok = {"hygiene": {"result": "success", "outputs": {"status": "ran"}}}
        good = {"job": "hygiene", "mode": "fast", "status": "ran", "total": 0, "new_count": 0, "new": [], "errors": []}
        needs_cases = ["", "{", "[]", "null", '{"hygiene": 1}', '{"hygiene": {}}', '{"hygiene": {"result": []}}',
                       '{"hygiene": {"result": "success", "outputs": [1]}}']
        report_cases = ["{", "[]", "null"] + [dict(good, **{k: v}) for k, v in (
            ("new", {}), ("new", [1]), ("new", [{"level": []}]), ("new", [{"uri": 1}]), ("new", [{"line": "1"}]),
            ("errors", "x"), ("errors", [1]), ("notes", 3), ("total", "1"), ("new_count", []), ("job", []),
            ("mode", 1), ("status", {}))]
        for needs, report in [(n, good) for n in needs_cases] + [(json.dumps(ok), r) for r in report_cases]:
            with self.subTest(needs=needs, report=report), tempfile.TemporaryDirectory() as d:
                write(os.path.join(d, "all/new-findings-hygiene.json"), report)
                env = {"MODE": "fast", "EVENT_NAME": "push", "FAIL_ON": "none", "SCAN_ERROR": "fail",
                       "NEEDS_JSON": needs}
                p, _ = run(["summary", "--dir", "all"], d, env)
                self.assertEqual(p.returncode, 1)
                self.assertNotIn("Traceback", p.stderr)
                self.assertIn("### Scan errors", p.stdout)
                p, _ = run(["summary", "--dir", "all"], d, dict(env, SCAN_ERROR="warn"))
                self.assertEqual(p.returncode, 0)

    def test_null_fields_and_unencodable_text(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "all/new-findings-hygiene.json"),
                  {"job": "hygiene", "mode": "fast", "status": "ran", "total": None, "new_count": 1, "notes": None,
                   "errors": None, "new": [{"ruleId": "\ud800", "level": None, "uri": None, "line": None}]})
            env = {"GITHUB_STEP_SUMMARY": os.path.join(d, "s.md"), "SCAN_ERROR": "fail", "FAIL_ON": "none",
                   "NEEDS_JSON": json.dumps({"hygiene": {"result": "success", "outputs": None}})}
            p, _ = run(["summary", "--dir", "all"], d, env)
            self.assertEqual((p.returncode, p.stderr), (0, ""))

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

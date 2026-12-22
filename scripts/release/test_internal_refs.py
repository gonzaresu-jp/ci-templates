#!/usr/bin/env python3
"""Unit tests for internal_refs.py, run against temporary repositories.

Run: python3 scripts/release/test_internal_refs.py   (needs git)
"""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "internal_refs.py")
sys.path.insert(0, HERE)
import internal_refs  # noqa: E402

ENTRY = ".github/workflows/security.yml"
OTHER = ".github/workflows/hygiene.yml"
MARKED = "      REF: 'v1' " + internal_refs.MARKER + "\n"
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@example.invalid", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")


class InternalRefs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.git("init", "-q", "-b", "main")
        self.write(ENTRY, "env:\n" + MARKED)
        self.write(OTHER, "env:\n" + MARKED)
        self.write("scripts/a.sh", "echo a\n")
        self.write("CHANGELOG.md", "# Changelog\n\n## [Unreleased]\n\n## [1.2.3] - 2026-01-01\n")
        self.commit("base")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, env=ENV, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def path(self, name):
        return os.path.join(self.root, name)

    def write(self, name, text):
        os.makedirs(os.path.dirname(self.path(name)) or self.root, exist_ok=True)
        internal_refs.write(self.path(name), text)

    def replace(self, name, old, new):
        self.write(name, internal_refs.read(self.path(name)).replace(old, new))

    def run_cli(self, *args):
        p = subprocess.run([sys.executable, SCRIPT, *args], cwd=self.root, env=ENV, capture_output=True, text=True)
        self.assertNotIn("Traceback", p.stderr)
        return p.returncode, p.stdout + p.stderr

    def assert_fails(self, text, *args):
        rc, out = self.run_cli(*args)
        self.assertEqual(rc, 1, out)
        self.assertIn(text, out)

    def release(self):
        self.assertEqual(self.run_cli("pin")[0], 0)
        self.commit("release")

    def test_development_form(self):
        rc, out = self.run_cli("check")
        self.assertEqual(rc, 0, out)
        self.assertIn("development form", out)
        self.assert_fails("release form requires", "check", "--release")
        self.assert_fails("release form requires", "check", "--tag", "v1.2.3")
        self.assert_fails("release form requires", "check", "--tag", "v1")

    def test_release_form(self):
        self.release()
        for args in (["check"], ["check", "--release"], ["check", "--tag", "v1.2.3"], ["check", "--tag", "v1"]):
            rc, out = self.run_cli(*args)
            self.assertEqual(rc, 0, out)
            self.assertIn("release form", out)
        self.assert_fails("!= expected", "check", "--release", "--expect", "0" * 40)
        self.assertEqual(self.run_cli("unpin")[0], 0)
        self.assertIn("development form", self.run_cli("check")[1])

    def test_tag_and_changelog(self):
        self.release()
        for tag in ("v1.2.4", "v1.2.30", "v11.2.3"):
            self.assert_fails("CHANGELOG.md has no", "check", "--tag", tag)
        for tag in ("", "1.2.3", "v1.2", "v1.2.3-rc1", "v1.2.3\n", "vnext"):
            self.assert_fails("neither a release tag", "check", "--tag", tag)
        self.write("CHANGELOG.md", "see ## [1.2.3]\n### [1.2.3]\n## [1.2.3]x\n")
        self.assert_fails("CHANGELOG.md has no", "check", "--tag", "v1.2.3")
        os.remove(self.path("CHANGELOG.md"))
        self.assert_fails("CHANGELOG.md has no", "check", "--tag", "v1.2.3")
        self.assertEqual(self.run_cli("check", "--tag", "v1")[0], 0)

    def test_shared_files_must_match_the_pinned_commit(self):
        self.release()
        self.write("scripts/a.sh", "echo b\n")
        self.commit("late change")
        self.assert_fails("differ between the pinned SHA", "check", "--release")

    def test_pinned_commit_must_be_a_known_ancestor(self):
        self.replace(ENTRY, "'v1'", "'" + "a" * 40 + "'")
        self.replace(OTHER, "'v1'", "'" + "a" * 40 + "'")
        self.assert_fails("is not a commit", "check", "--release")
        self.git("checkout", "-q", "-f", "-b", "side")
        self.write("side.txt", "x\n")
        side = self.commit("side")
        self.git("checkout", "-q", "main")
        self.assert_fails("not an ancestor", "pin", side)

    def test_disagreeing_or_invalid_values(self):
        self.replace(OTHER, "'v1'", "'" + "a" * 40 + "'")
        self.assert_fails("marked refs disagree", "check")
        self.replace(OTHER, "a" * 40, "main")
        self.assert_fails("neither 'v1' nor a full commit SHA", "check")
        self.write(OTHER, internal_refs.MARKER + "\n")
        self.assert_fails("marker without a quoted value", "check")
        self.write(ENTRY, "env: {}\n")
        self.assert_fails("the entry workflow must resolve", "check")

    def test_forbidden_references(self):
        self.write(OTHER, "steps:\n  - uses: gonzaresu-jp/ci-templates/actions/x@v1\n")
        self.assert_fails("resolves a moving ref", "check")
        self.write(OTHER, "steps:\n  - with:\n      ref: v1\n")
        self.assert_fails("literal tag ref", "check")

    def test_pin_refuses_uncommitted_shared_changes(self):
        self.write("scripts/a.sh", "echo b\n")
        self.assert_fails("refusing to pin", "pin")


if __name__ == "__main__":
    unittest.main(verbosity=1)

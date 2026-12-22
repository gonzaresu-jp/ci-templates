#!/usr/bin/env python3
"""Tests for run-semgrep.sh and lib/tool-venv.sh with stub commands.

Run: python3 scripts/ci/test_shell_scripts.py   (Linux/WSL; needs bash)
"""
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
OK_SARIF = '{"runs": [{"results": []}]}'


def script(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("#!/usr/bin/env bash\n" + text)
    os.chmod(path, 0o755)


@unittest.skipIf(os.name == "nt", "needs a POSIX system")
class ShellTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.bin = os.path.join(self.dir, "stub-bin")
        os.makedirs(self.bin)

    def run_bash(self, *args, **env):
        base = {k: v for k, v in os.environ.items() if k not in ("GITHUB_PATH", "GITHUB_OUTPUT")}
        return subprocess.run(["bash", *args], cwd=self.dir, capture_output=True, text=True,
                              env=dict(base, PATH=self.bin + os.pathsep + os.environ["PATH"], **env))

    def read(self, name):
        path = os.path.join(self.dir, name)
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as fh:
            return fh.read()


class RunSemgrep(ShellTest):
    def semgrep(self, rc=0, sarif=OK_SARIF, **env):
        script(os.path.join(self.bin, "semgrep"),
               f"printf '%s\\n' \"$@\" > args\necho '{sarif}' > out/x.sarif\nexit {rc}\n")
        p = self.run_bash(os.path.join(HERE, "run-semgrep.sh"), "x", "out/x.sarif", "p/a", "p/b", **env)
        self.assertEqual(p.returncode, 0, p.stderr)
        return self.read("args").splitlines()

    BASE = ["scan", "--metrics=off", "--sarif", "--output", "out/x.sarif", "--config", "p/a", "--config", "p/b"]

    def test_arguments(self):
        self.assertEqual(self.semgrep(), self.BASE + ["."])
        self.assertEqual(
            self.semgrep(MODE="fast", EVENT_NAME="pull_request", BASE_SHA="abc", CONFIG_EXTRA="my rules.yml",
                         PATHS_IGNORE=" dist, gen/** ,"),
            self.BASE + ["--config", "my rules.yml", "--exclude", "dist", "--exclude", "gen/**",
                         "--baseline-commit", "abc", "."])

    def test_baseline_only_for_fast_pull_requests(self):
        for env in ({"MODE": "deep", "EVENT_NAME": "pull_request", "BASE_SHA": "abc"},
                    {"MODE": "fast", "EVENT_NAME": "push", "BASE_SHA": "abc"},
                    {"MODE": "fast", "EVENT_NAME": "pull_request", "BASE_SHA": ""}):
            self.assertNotIn("--baseline-commit", self.semgrep(**env))

    def test_failures_are_scan_errors(self):
        self.semgrep()
        self.assertIsNone(self.read("sarif-out/scan-errors-x.txt"))
        self.semgrep(rc=2)
        self.semgrep(sarif="{")
        errors = self.read("sarif-out/scan-errors-x.txt").splitlines()
        self.assertEqual(len(errors), 2)
        self.assertIn("exited with code 2", errors[0])
        self.assertIn("invalid SARIF", errors[1])


class ToolVenv(ShellTest):
    # stands in for `python3 -m venv --clear DIR`
    VENV = 'dir="${@: -1}"; rm -rf "$dir"; mkdir -p "$dir/bin"; for c in python3 pip ruff; do ' \
           'printf "#!/bin/sh\\n" > "$dir/bin/$c"; chmod +x "$dir/bin/$c"; done\n'

    def venv(self, commands):
        lib = os.path.join(HERE, "lib", "tool-venv.sh")
        return self.run_bash("-euo", "pipefail", "-c", f'. "{lib}"; ct_add_path; {commands}',
                             RUNNER_TEMP=os.path.join(self.dir, "rt"), GITHUB_PATH=os.path.join(self.dir, "gp"))

    def test_only_the_tool_command_goes_on_path(self):
        script(os.path.join(self.bin, "python3"), self.VENV)
        p = self.venv("ct_new_venv ruff; ct_link_commands ruff; ct_new_venv ruff; ct_link_commands ruff; "
                      "command -v ruff; command -v python3")
        self.assertEqual(p.returncode, 0, p.stderr)
        bin_dir = os.path.join(self.dir, "rt", "ci-templates-bin")
        self.assertEqual(p.stdout.splitlines(), [os.path.join(bin_dir, "ruff"), os.path.join(self.bin, "python3")])
        self.assertEqual(os.listdir(bin_dir), ["ruff"])
        self.assertEqual(self.read("gp"), bin_dir + "\n")

    def test_no_fallback_without_venv(self):
        script(os.path.join(self.bin, "python3"), "exit 1\n")
        p = self.venv("ct_new_venv ruff; echo continued")
        self.assertEqual((p.returncode, p.stdout), (1, ""))
        self.assertIn("::error::could not create a Python virtual environment for ruff", p.stderr)

    def test_missing_command_is_an_error(self):
        script(os.path.join(self.bin, "python3"), self.VENV)
        p = self.venv("ct_new_venv zizmor; ct_link_commands zizmor; echo continued")
        self.assertEqual((p.returncode, p.stdout), (1, ""))


if __name__ == "__main__":
    unittest.main(verbosity=1)

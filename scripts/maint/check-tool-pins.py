#!/usr/bin/env python3
"""Keep scanner tool pins in one place (run by selftest).

Checks:
  1. configs/requirements.txt (Dependabot-watched registry) and the
     hash locks in configs/locks/<tool>.txt pin the same version, and
     every lock line carries at least one sha256 hash.
  2. configs/tools/binaries.lock is well formed (64-hex sha256, URL that
     contains the version).
  3. No workflow or composite action hard-codes a tool version or a
     release download URL: installs must go through
     scripts/ci/install-tools.sh (or the setup-semgrep action, which
     reads the same lock).
  4. The DevSkim-Action pin in security-csharp.yml is the commit whose
     Dockerfile installs a fixed DevSkim CLI version. Bumping it (e.g. a
     Dependabot PR) requires checking the new commit's Dockerfile first
     and updating DEVSKIM_ACTION_SHA / the recorded CLI version.
  5. The legacy configs/gitleaks.toml (read only by v1.0.x workflows,
     which run gitleaks without --redact) keeps its v1.0.2 content, so
     those workflows keep not running gitleaks instead of starting to
     print secrets. See docs/MAINTAINING.md.

Exit status: 0 = OK, 1 = drift found.
"""
from __future__ import annotations

import glob
import hashlib
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PIN_RE = re.compile(r"^([A-Za-z0-9_.-]+)==([^\s;\\]+)")


def rel(path: str) -> str:
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


def registry() -> dict[str, str]:
    pins = {}
    with open(os.path.join(ROOT, "configs", "requirements.txt"), encoding="utf-8") as fh:
        for line in fh:
            m = PIN_RE.match(line.strip())
            if m:
                pins[m.group(1).lower()] = m.group(2)
    return pins


def check_locks(problems: list[str]) -> None:
    pins = registry()
    if not pins:
        problems.append("configs/requirements.txt: no pins found")
    for name, version in pins.items():
        path = os.path.join(ROOT, "configs", "locks", f"{name}.txt")
        if not os.path.isfile(path):
            problems.append(f"configs/locks/{name}.txt missing (run scripts/maint/lock-python-tools.sh)")
            continue
        text = open(path, encoding="utf-8").read()
        locked = {m.group(1).lower(): m.group(2) for m in
                  (PIN_RE.match(line) for line in text.splitlines()) if m}
        if locked.get(name) != version:
            problems.append(
                f"configs/locks/{name}.txt pins {name}=={locked.get(name)} but "
                f"configs/requirements.txt says {version}; regenerate with "
                "scripts/maint/lock-python-tools.sh")
        # every requirement block must have hashes
        blocks = re.split(r"\n(?=[A-Za-z0-9_.-]+==)", text)
        for block in blocks:
            m = PIN_RE.match(block)
            if m and "--hash=sha256:" not in block:
                problems.append(f"configs/locks/{name}.txt: {m.group(1)} has no hash")
    for path in glob.glob(os.path.join(ROOT, "configs", "locks", "*.txt")):
        name = os.path.splitext(os.path.basename(path))[0].lower()
        if name not in pins:
            problems.append(f"{rel(path)}: no matching pin in configs/requirements.txt")


def check_binaries(problems: list[str]) -> None:
    path = os.path.join(ROOT, "configs", "tools", "binaries.lock")
    with open(path, encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            cols = line.split()
            if len(cols) != 5:
                problems.append(f"{rel(path)}:{n}: expected 5 columns, got {len(cols)}")
                continue
            name, version, sha, member, url = cols
            if not re.fullmatch(r"[0-9a-f]{64}", sha):
                problems.append(f"{rel(path)}:{n}: {name}: sha256 is not 64 hex characters")
            if not url.startswith("https://github.com/") or version not in url:
                problems.append(f"{rel(path)}:{n}: {name}: URL must be a GitHub release URL containing {version}")


HARDCODED = [
    (re.compile(r"\b(semgrep|zizmor|ruff|pip-audit)==\d"), "hard-coded Python tool version"),
    (re.compile(r"releases/download/"), "hard-coded release download URL"),
]


def check_hardcoded(problems: list[str]) -> None:
    files = glob.glob(os.path.join(ROOT, ".github", "workflows", "*.y*ml"))
    files += glob.glob(os.path.join(ROOT, "actions", "**", "action.yml"), recursive=True)
    for path in sorted(files):
        for n, line in enumerate(open(path, encoding="utf-8"), 1):
            if line.lstrip().startswith("#"):
                continue
            for rx, what in HARDCODED:
                if rx.search(line):
                    problems.append(f"{rel(path)}:{n}: {what}; install via scripts/ci/install-tools.sh")


# microsoft/DevSkim-Action commit (upstream v1 tag) whose Dockerfile runs
# `dotnet tool install Microsoft.CST.DevSkim.Cli --version 1.0.90`.
# Earlier pins installed the CLI unpinned, so the rule set could change
# between runs without any change here.
DEVSKIM_ACTION_SHA = "734c6ed89671b1c7a5211ed334c79db261e3f221"
DEVSKIM_CLI_VERSION = "1.0.90"


def check_devskim(problems: list[str]) -> None:
    path = os.path.join(ROOT, ".github", "workflows", "security-csharp.yml")
    text = open(path, encoding="utf-8").read()
    if f"microsoft/DevSkim-Action@{DEVSKIM_ACTION_SHA}" not in text:
        problems.append(
            "security-csharp.yml: DevSkim-Action pin changed. Verify the new "
            "commit's Dockerfile pins the DevSkim CLI version, then update "
            "DEVSKIM_ACTION_SHA / DEVSKIM_CLI_VERSION in check-tool-pins.py "
            "and the version recorded in docs/MAINTAINING.md / CHANGELOG.md")


# sha256 of the non-comment lines of configs/gitleaks.toml as shipped in
# v1.0.2 (joined with "\n"). Comments may change; the TOML must not.
LEGACY_GITLEAKS_SHA256 = "c4b1db9dcf4df6ac55af0d7be71401bffb99eb159d349ee754832de4daa9867a"


def check_legacy_gitleaks(problems: list[str]) -> None:
    path = os.path.join(ROOT, "configs", "gitleaks.toml")
    if not os.path.isfile(path):
        problems.append("configs/gitleaks.toml missing (legacy path read by v1.0.x workflows)")
        return
    with open(path, encoding="utf-8") as fh:
        lines = [line for line in fh.read().splitlines() if not line.lstrip().startswith("#")]
    if hashlib.sha256("\n".join(lines).encode()).hexdigest() != LEGACY_GITLEAKS_SHA256:
        problems.append(
            "configs/gitleaks.toml: TOML content changed. This legacy file must stay as "
            "shipped in v1.0.2 (see docs/MAINTAINING.md); edit configs/gitleaks/gitleaks.toml")


def main() -> int:
    problems: list[str] = []
    check_locks(problems)
    check_binaries(problems)
    check_hardcoded(problems)
    check_devskim(problems)
    check_legacy_gitleaks(problems)
    for p in problems:
        print(f"tool-pins: {p}", file=sys.stderr)
    if problems:
        return 1
    print(f"tool-pins: OK ({', '.join(f'{k}=={v}' for k, v in registry().items())}; binaries.lock valid)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

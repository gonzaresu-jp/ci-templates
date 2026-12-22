#!/usr/bin/env python3
"""Check and pin ci-templates' internal references to itself.

Background (see docs/MAINTAINING.md, "Internal references"):
callers run `security.yml` at a tag (`@v1`, `@v1.2.3`) or a commit SHA.
The local reusable workflows it calls (`./.github/workflows/...`) come
from the same commit automatically, but everything else that ci-templates
fetches from itself at run time does not. Since the first release after
v1.0.2 there is exactly one such reference: the `templates-ref` that
decides which commit the jobs fetch `scripts/` and `configs/` from. It is written on lines marked
with the comment `# ci-templates:release-ref`.

  development form (main):  'v1'
  release form (tag commit): the full 40-hex SHA of the released tree

Subcommands:
  check              Verify the repository is in a consistent state
                     (default; run by selftest on every PR and push).
  check --release    Additionally require the release form and verify the
                     pinned SHA exists, is an ancestor of HEAD and has the
                     same scripts/, configs/ and actions/ as HEAD.
  check --tag TAG    `check --release` for the commit that TAG names or
                     will name (run by release-check.yml on every pushed
                     release tag). For vX.Y.Z, CHANGELOG.md must also have
                     a "## [X.Y.Z]" section; a major tag (vX) only needs
                     the release form. Other tag names are rejected.
  pin [SHA]          Rewrite every marked ref to SHA (default: HEAD) and
                     run `check --release` against the working tree.
  unpin              Rewrite every marked ref back to 'v1'.

Exit status: 0 = OK, 1 = problems found, 2 = usage error.
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import subprocess
import sys

REPO = "gonzaresu-jp/ci-templates"
MARKER = "# ci-templates:release-ref"
DEV_REF = "v1"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
# A quoted value immediately followed (after optional spaces) by the marker.
MARKED_VALUE_RE = re.compile(r"""(['"])([^'"]*)\1(\s*)""" + re.escape(MARKER))
# Cross-repository `uses:` back into ci-templates (actions or workflows).
SELF_USES_RE = re.compile(r"^\s*-?\s*uses:\s*" + re.escape(REPO) + r"/", re.MULTILINE)
# A checkout/fetch of ci-templates at a literal tag such as `ref: v1`.
LITERAL_TAG_REF_RE = re.compile(r"^\s*ref:\s*['\"]?v\d+(\.\d+)*['\"]?\s*(#.*)?$", re.MULTILINE)
RELEASE_TAG_RE = re.compile(r"v(\d+\.\d+\.\d+)")
MAJOR_TAG_RE = re.compile(r"v\d+")
# The released tree must be identical to the working tree here.
SHARED_PATHS = ["scripts", "configs", "actions"]


def repo_root() -> str:
    out = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True, check=True)
    return out.stdout.strip()


def scanned_files(root: str) -> list[str]:
    files = sorted(glob.glob(os.path.join(root, ".github", "workflows", "*.yml")))
    files += sorted(glob.glob(os.path.join(root, ".github", "workflows", "*.yaml")))
    files += sorted(glob.glob(os.path.join(root, "actions", "**", "action.yml"), recursive=True))
    return files


def read(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def markers(root: str) -> list[tuple[str, int, str]]:
    found = []
    for path in scanned_files(root):
        for lineno, line in enumerate(read(path).splitlines(), 1):
            if MARKER in line:
                m = MARKED_VALUE_RE.search(line)
                value = m.group(2) if m else None
                found.append((os.path.relpath(path, root), lineno, value))
    return found


def git(*args: str, root: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)


def check(root: str, release: bool, expect: str | None) -> list[str]:
    problems: list[str] = []
    for path in scanned_files(root):
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        text = read(path)
        for m in SELF_USES_RE.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            problems.append(
                f"{rel}:{line}: `uses: {REPO}/...` inside ci-templates resolves a moving "
                "ref at run time; use a local ./ reusable workflow or the shared "
                "scripts fetched via templates-ref instead")
        for m in LITERAL_TAG_REF_RE.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            problems.append(
                f"{rel}:{line}: literal tag ref `{m.group(0).strip()}`; internal refs must "
                f"use a value marked with `{MARKER}`")

    found = markers(root)
    if not any(p.replace(os.sep, "/") == ".github/workflows/security.yml" for p, _, _ in found):
        problems.append(f".github/workflows/security.yml: no `{MARKER}` line found "
                        "(the entry workflow must resolve templates-ref)")
    values = set()
    for path, lineno, value in found:
        where = f"{path.replace(os.sep, '/')}:{lineno}"
        if value is None:
            problems.append(f"{where}: marker without a quoted value before it")
            continue
        if value != DEV_REF and not SHA_RE.match(value):
            problems.append(f"{where}: value '{value}' is neither '{DEV_REF}' nor a full commit SHA")
        values.add(value)
    if len(values) > 1:
        problems.append("marked refs disagree: " + ", ".join(sorted(values)))

    if release:
        if len(values) != 1 or not SHA_RE.match(next(iter(values))):
            problems.append("release form requires every marked ref to be the same full commit SHA")
        else:
            sha = next(iter(values))
            if expect and sha != expect:
                problems.append(f"pinned SHA {sha} != expected {expect}")
            if git("cat-file", "-e", f"{sha}^{{commit}}", root=root).returncode != 0:
                problems.append(f"pinned SHA {sha} is not a commit in this repository")
            else:
                if git("merge-base", "--is-ancestor", sha, "HEAD", root=root).returncode != 0:
                    problems.append(f"pinned SHA {sha} is not an ancestor of HEAD")
                diff = git("diff", "--name-only", sha, "--", *SHARED_PATHS, root=root)
                if diff.returncode != 0:
                    problems.append(f"git diff against {sha} failed: {diff.stderr.strip()}")
                elif diff.stdout.strip():
                    problems.append(
                        f"{', '.join(SHARED_PATHS)} differ between the pinned SHA and the working "
                        "tree; callers would fetch different scripts/configs than the ones "
                        "released:\n  " + "\n  ".join(diff.stdout.split()))
    return problems


def check_tag(root: str, tag: str) -> list[str]:
    """Problems with TAG as the name of the release in the working tree."""
    if MAJOR_TAG_RE.fullmatch(tag):
        return []
    m = RELEASE_TAG_RE.fullmatch(tag)
    if not m:
        return [f"tag '{tag}' is neither a release tag (vX.Y.Z) nor a major tag (vX)"]
    path = os.path.join(root, "CHANGELOG.md")
    heading = f"## [{m.group(1)}]"
    lines = read(path).splitlines() if os.path.isfile(path) else []
    if not any(line == heading or line.startswith(heading + " ") for line in lines):
        return [f"CHANGELOG.md has no '{heading}' section for tag {tag}"]
    return []


def rewrite(root: str, new_value: str) -> int:
    changed = 0
    for path in scanned_files(root):
        text = read(path)
        if MARKER not in text:
            continue
        new_text = MARKED_VALUE_RE.sub(
            lambda m: f"{m.group(1)}{new_value}{m.group(1)}{m.group(3)}{MARKER}", text)
        if new_text != text:
            write(path, new_text)
            changed += 1
    return changed


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    c = sub.add_parser("check")
    c.add_argument("--release", action="store_true")
    c.add_argument("--expect", help="expected pinned SHA (release form)")
    c.add_argument("--tag", help="release or major tag to check for; implies --release")
    p = sub.add_parser("pin")
    p.add_argument("sha", nargs="?")
    sub.add_parser("unpin")
    args = ap.parse_args()
    root = repo_root()

    if args.cmd in (None, "check"):
        tag = getattr(args, "tag", None)
        release = getattr(args, "release", False) or tag is not None
        problems = check(root, release, getattr(args, "expect", None))
        if tag is not None:
            problems += check_tag(root, tag)
    elif args.cmd == "pin":
        if git("status", "--porcelain", "--", *SHARED_PATHS, root=root).stdout.strip():
            print(f"refusing to pin: uncommitted changes under {', '.join(SHARED_PATHS)}", file=sys.stderr)
            return 1
        sha = args.sha or git("rev-parse", "HEAD", root=root).stdout.strip()
        if not SHA_RE.match(sha):
            print(f"not a full commit SHA: {sha}", file=sys.stderr)
            return 2
        n = rewrite(root, sha)
        print(f"pinned internal refs to {sha} in {n} file(s)")
        problems = check(root, release=True, expect=sha)
    elif args.cmd == "unpin":
        n = rewrite(root, DEV_REF)
        print(f"reset internal refs to '{DEV_REF}' in {n} file(s)")
        problems = check(root, release=False, expect=None)
    else:
        ap.print_help()
        return 2

    for problem in problems:
        print(f"internal-refs: {problem}", file=sys.stderr)
    if problems:
        return 1
    form = "release" if all(v and SHA_RE.match(v) for _, _, v in markers(root)) else "development"
    print(f"internal-refs: OK ({form} form, {len(markers(root))} marked ref(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())

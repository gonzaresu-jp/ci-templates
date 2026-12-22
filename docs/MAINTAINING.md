# Maintaining ci-templates

For people (and coding agents, see `AGENTS.md`) who change, update or
release this repository. Callers do not need this file.

## Repository layout

| Path | What it is | Who uses it at run time |
|---|---|---|
| `.github/workflows/security.yml` | Entry reusable workflow (the only file callers reference) | callers |
| `.github/workflows/security-{js-ts,csharp,java,python}.yml`, `hygiene.yml`, `deps.yml` | Jobs called by `security.yml` via `./` | `security.yml` (same commit) |
| `.github/workflows/selftest.yml` | This repository's own CI | this repository |
| `scripts/ci/` | `install-tools.sh` (with `lib/tool-venv.sh`, shared with `actions/setup-semgrep`), `run-semgrep.sh` (the Semgrep step of all language profiles), `results.py` (result checks, collect, summary), `fetch-baseline.sh`; `test_results.py`, `test_shell_scripts.py` (unit tests) | the jobs, fetched at `templates-ref` |
| `.github/workflows/release-check.yml` | Checks every pushed release and major tag | this repository |
| `scripts/release/` | `internal_refs.py` checks / pins the internal reference (see below); `test_internal_refs.py` (unit tests) | maintainers, selftest, release-check |
| `scripts/maint/` | `check-tool-pins.py`, `lock-python-tools.sh` | maintainers, selftest |
| `configs/` | Shared scanner configs, tool registry (`requirements.txt`), hash locks (`locks/`), binary pins (`tools/binaries.lock`), caller templates | the jobs, fetched at `templates-ref` |
| `actions/` | Composite actions kept for v1.0.x workflows and direct users | v1.0.x callers; `sarif-baseline/scripts/compare_sarif.py` is also imported by `results.py` |
| `examples/` | Caller stubs | callers (copied) |

### v1.0.x compatibility constraint

Callers pinned to v1.0.0–v1.0.2 run workflows that reference
`gonzaresu-jp/ci-templates/actions/<name>@v1` and fetch `configs/...` at
`v1`. As long as `v1` is moved forward, those old workflows execute the
**newest** `actions/*` and `configs/*`. Therefore, within major version 1:

- do not rename or remove `actions/setup-semgrep`,
  `actions/upload-sarif-artifact`, `actions/sarif-baseline`, their
  inputs, or the paths `configs/semgrep/`, `configs/gitleaks.toml`,
  `configs/zizmor.yml`, `configs/requirements.txt`;
- keep new inputs optional with backwards-compatible defaults;
- do **not** "fix" `configs/gitleaks.toml`. It is the legacy path read
  only by v1.0.x workflows, which run gitleaks without `--redact`. As
  shipped it does not load, so those workflows never run gitleaks; a
  loading config would make them print detected secrets into logs and
  artifacts. The maintained config is `configs/gitleaks/gitleaks.toml`.

## Internal references

A caller runs `security.yml` at whatever it references (`@v1`, a release
tag, or a SHA). GitHub resolves `uses: ./.github/workflows/...` from the
**same commit**, so the sibling workflows are automatically consistent.
Everything else ci-templates loads from itself at run time (the
`scripts/` and `configs/` trees) is fetched by the jobs at
`templates-ref`, which `security.yml` computes from one value:

```yaml
RELEASE_REF: 'v1' # ci-templates:release-ref
```

- On `main` (development form) it is `'v1'`.
- On a release commit (release form) it is the full SHA of the commit
  whose tree is released, so a caller pinned to that release gets
  exactly that release's scripts and configs.
- When the workflow runs inside ci-templates itself (selftest), the
  commit under test (`GITHUB_SHA`) is used instead, so PRs here test
  their own scripts.

Rules enforced by `python3 scripts/release/internal_refs.py check` (run by
selftest): every marked value is the same and is `'v1'` or a 40-hex SHA;
no workflow uses `uses: gonzaresu-jp/ci-templates/...` (use `./` or the
fetched scripts instead); no literal `ref: v1`-style tag reference.

### What the profile workflows still repeat

The Semgrep step is shared (`scripts/ci/run-semgrep.sh`); a profile only
passes its job name, output file and rule packs. These parts are repeated
in every workflow on purpose:

- **Fetch ci-templates scripts and configs**: it is what makes `scripts/`
  available, so it cannot be a script itself. A composite action is no
  way out either: `./` resolves in the caller's checkout, and
  `uses: gonzaresu-jp/ci-templates/...` would need a fixed reference.
- **Gate, checkout, artifact upload**: `if:` conditions, `uses:` steps and
  job outputs can only be written in the workflow.
- **Collect results**: already one `results.py collect` call; what differs
  is the list of SARIF files.

When you change one of these, change all of them.

## Release procedure

Prerequisites: `main` is green (selftest), CHANGELOG `[Unreleased]` is
complete, and you have decided the version (SemVer; breaking changes
need a new major version and a new major tag).

```bash
git switch main && git pull --ff-only
git switch -c release/vX.Y.Z
python3 scripts/release/internal_refs.py pin          # pins RELEASE_REF to HEAD (= the main commit)
# Move the CHANGELOG [Unreleased] entries under "## [X.Y.Z] - <date>"
git commit -am "Release vX.Y.Z"
python3 scripts/release/internal_refs.py check --tag vX.Y.Z   # same check as release-check.yml
git tag -s vX.Y.Z -m "vX.Y.Z"                          # signed tag
git push origin vX.Y.Z
# Wait until the release-check run for vX.Y.Z has succeeded. Do not move
# v1 to a release whose check failed.
git tag -f -s v1 -m "v1 -> vX.Y.Z" vX.Y.Z^{}           # move the major tag
git push origin v1 --force
# Confirm that the release-check run for v1 succeeds as well.
```

Then, on `main` (normal PR): record the release and the tag move in
`CHANGELOG.md` (`### Tag moves`). The release commit itself is **not**
merged into `main`; `main` stays in the development form.

`check --release` verifies that the pinned SHA exists, is an ancestor of
the release commit, and has identical `scripts/`, `configs/` and
`actions/` — i.e. the release only changes the marker lines (and the
CHANGELOG).

`check --tag` does the same and also requires a `## [X.Y.Z]` section in
the CHANGELOG for a `vX.Y.Z` tag. A major tag (`vX`) only has to be in
release form.

### What release-check does and does not do

`release-check.yml` runs `check --tag` whenever a `vX.Y.Z` or `vX` tag is
pushed, so a release that skipped `pin` or its CHANGELOG section shows up
as a failed run.

- It **cannot stop a tag push**: it runs after the tag exists, and
  callers of `@v1` use a moved tag at once. Only a tag ruleset can
  prevent pushes (see "Tag protection"). If the run for a tag fails, move
  `v1` back (README "Rollback") and fix the release under a new version.
- A tag push runs the workflow file of the *tagged* commit. When `v1` is
  **rolled back to a release that predates this workflow, nothing runs**.
  Check such a tag by hand: Actions → release-check → *Run workflow* on
  `main` with the tag name as input. That uses `main`'s script on the
  tagged tree.

Rollback: README "Rollback". A rollback moves `v1` to an older release
commit, which is already in release form.

### Tag protection (recommended repository settings)

- A tag ruleset for `v*` that blocks deletion and non-fast-forward
  updates, with a bypass only for the maintainers who move `v1`.
- Signed release tags (`git tag -s`); verify with `git tag -v`.
- Two-factor authentication required for everyone with write access.

## Tool versions — single source of truth

| Tool | Version pinned in | Integrity | Updated by |
|---|---|---|---|
| semgrep, zizmor, ruff | `configs/requirements.txt` → `configs/locks/<tool>.txt` | `pip --require-hashes --only-binary=:all:` | Dependabot pip PR **+ regenerate the lock** |
| gitleaks, actionlint, osv-scanner | `configs/tools/binaries.lock` | SHA-256 of the release asset | by hand (Dependabot does not watch this file) |
| third-party actions | `uses: …@<sha> # vX` in workflows and `actions/*` | commit SHA | Dependabot github-actions PR |
| DevSkim CLI 1.0.90 | `microsoft/DevSkim-Action@734c6ed…` in `security-csharp.yml` (its Dockerfile pins `--version 1.0.90`); guarded by `check-tool-pins.py` | commit SHA | by hand: verify the new commit's Dockerfile pins the CLI, then update the guard constants |

`python3 scripts/maint/check-tool-pins.py` (selftest) fails when the
registry and a lock disagree, when `binaries.lock` is malformed, or when
a workflow/action hard-codes a tool version or a release download URL.
All installs go through `scripts/ci/install-tools.sh` (or the
`setup-semgrep` action, which reads the same lock).

Python tools are installed into one virtual environment per tool under
`$RUNNER_TEMP`, not with `pip install --user`, so they do not depend on
whether the runner's Python accepts such installs (PEP 668). Only the
tools' own commands are linked into the directory that goes on `PATH`.
Never put an environment's `bin` directory on `PATH`: it would replace
`python3` and `pip` for all later steps, and v1.0.x workflows run
`pip install --user` after `setup-semgrep@v1`. If an environment cannot
be created, the install fails; there is no fallback.

### Dependabot pip PR

Dependabot only edits `configs/requirements.txt`; the hash locks are
excluded from its scan (`exclude-paths` in `.github/dependabot.yml`),
because bumping a transitive pin in isolation breaks the tool's own
version constraints. On the PR branch:

```bash
scripts/maint/lock-python-tools.sh   # needs uv
git add configs/locks && git commit -m "Regenerate hash locks"
```

Review the lock diff (new transitive dependencies deserve a look), then
merge once selftest is green.

### Updating a pinned binary

1. Read the upstream release notes.
2. Download the linux x86_64 asset **and** the project's own checksum
   file for the new version from the GitHub release page.
3. Confirm three values agree: the checksum file entry, the release
   asset's `digest` field in the REST API
   (`GET /repos/{owner}/{repo}/releases/tags/{tag}`), and
   `sha256sum` of your download.
4. Update the line in `configs/tools/binaries.lock` (version, sha256,
   URL) and the verification date in its header.
5. Run the local checks below and note the bump in CHANGELOG.

Never copy a checksum from anything other than the upstream release
itself, and never write a version or checksum you have not verified.

## What selftest covers

Covered on every PR and push to `main`:

- actionlint over all workflows (including shellcheck of `run:`
  scripts when shellcheck is available on the runner);
- zizmor over workflows, composite actions and the Dependabot config;
- tool pin consistency, internal reference contract, unit tests of the
  result logic, the shared shell scripts and the release checks;
- installation of every pinned Python tool from its hash lock
  (semgrep, zizmor, ruff), so an unresolvable lock fails here;
- the composite actions, used through `./actions/...`: `setup-semgrep`
  puts a working `semgrep` on `PATH` without replacing the job's Python;
  `run-semgrep.sh` scans this repository with a local test rule;
  `sarif-baseline` compares the result (without a baseline, because
  selftest has no scheduled runs); `upload-sarif-artifact` stores it for
  one day. The job also logs what a `contents: read` token can read from
  the REST API; that part is information only and never fails;
- smoke: `security.yml` of the commit under test runs against this
  repository, using this commit's scripts and configs. It exercises
  detect, hygiene (gitleaks, actionlint, zizmor), the summary and the
  artifact path.

**Not** covered:

- Semgrep with registry rule packs, ruff and DevSkim *scanning*: this
  repository is public, so the profile jobs skip SAST (installing
  semgrep/ruff from their locks is covered, above). Test changes to those paths in a private test repository
  before releasing. An unpinned branch commit still resolves
  `templates-ref` to `v1` for other repositories, so first create a
  temporary pinned commit (`scripts/release/internal_refs.py pin
  <branch-commit-sha>`) and call the workflow at that pinned commit.
- deps (OSV-Scanner) and deep-mode baselines: they only run on the
  caller's `schedule` event.
- release-check itself: it only runs for tags and by hand; its rules are
  unit-tested.
- v1.0.x callers running the newest `actions/*` and `configs/*`.

## Writing rules for this public repository

- No project names, hostnames, internal URLs, people's data or secrets.
- Describe security problems at the level of *conditions and impact*.
  Do not commit reproduction steps or payloads for unfixed problems.
- Do not state versions, checksums or upstream behaviour you have not
  verified; mark open questions as such.

## Local checks

Run before opening a PR (Linux or WSL; Python ≥ 3.12):

```bash
bash scripts/ci/install-tools.sh actionlint zizmor   # or use your own copies of the pinned versions
python3 scripts/maint/check-tool-pins.py
python3 scripts/ci/test_results.py
python3 scripts/ci/test_shell_scripts.py
python3 scripts/release/test_internal_refs.py
python3 scripts/release/internal_refs.py check
actionlint
zizmor --persona=regular --config configs/zizmor.yml --collect=workflows,actions,dependabot .
shellcheck -x scripts/ci/*.sh scripts/ci/lib/*.sh scripts/maint/*.sh
```

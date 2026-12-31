# Changelog

All notable changes to ci-templates are recorded here.
Format: SemVer. The `v1` major tag is moved to the newest v1.x on each
release; every tag move (including rollbacks) is recorded here.

## [Unreleased]

### Changed

- Semgrep 1.189.0 → 1.190.0, with its hash lock regenerated (#30, Refs #21).

## [1.2.0] - 2026-12-23

### Security

- `gitleaks.sarif` no longer contains commit metadata. gitleaks adds the
  author name, e-mail address, date and full commit message to every
  finding, and `--redact` does not cover them, so a commit message that
  repeated a secret was stored unredacted in the artifact. Rule, file,
  line and commit SHA are kept. If the metadata cannot be removed, the
  report is discarded and recorded as a scan error (Refs #20).

### Added

- `runs-on` input on `security.yml`: one runner label for every job.
  Empty (the default) uses the caller repository variable `CI_RUNS_ON`
  when set and `ubuntu-latest` otherwise, so existing callers are
  unchanged unless they set the variable. This lets a caller run the
  scans on a self-hosted runner; see `docs/ADOPTION.md`.

- `release-check.yml`: every pushed `vX.Y.Z` and `vX` tag is checked for
  the release form (internal references pinned to the released tree), and
  `vX.Y.Z` also for its CHANGELOG section. It reports a bad tag but
  cannot prevent the push. New option `internal_refs.py check --tag`
  (Refs #19).
- `docs/ADOPTION.md` section 7: why and how to move a stub off v1.0.x,
  and what to do about old artifacts (Refs #19).
- selftest uses the composite actions on a real runner (Refs #21).

### Changed

- Python tools (semgrep, zizmor, ruff) are installed into one virtual
  environment per tool instead of with `pip install --user`, so they no
  longer depend on the runner's Python accepting such installs (PEP 668).
  Hash checking and wheels-only are unchanged. `actions/setup-semgrep`
  does the same; its inputs and the `semgrep` command on `PATH` are
  unchanged, but the `semgrep` Python package can no longer be imported
  from the job's own `python3`, and `~/.local/bin` is no longer added to
  `PATH` (Refs #21).
- The Semgrep step of the four language profiles is one shared script,
  `scripts/ci/run-semgrep.sh`. No change in behaviour (Refs #21).
- The detect job logs the caller's workflow reference (Refs #21).

### Fixed

- Deep runs count findings with the same fingerprint instead of treating
  every further one as existing. This mainly affected gitleaks: a second
  secret of the same rule in the same file was never shown as new. Also
  applies to `actions/sarif-baseline` (Refs #20).
- SARIF files, actionlint output, new-findings reports and job results
  with an unexpected structure are reported as scan errors instead of
  crashing the job or counting as 0 findings. This includes a SARIF run
  whose `results` is absent or null (Refs #20).

### Compatibility

- Tools that read author, e-mail, date or commit message from
  `gitleaks.sarif` must get them from the commit SHA instead.
- A Python installation without the `venv` module can no longer run the
  installs; GitHub-hosted Ubuntu runners have it.
- Deep runs and `actions/sarif-baseline` can report more new findings than
  before for the same results, because duplicates are now counted.

### Tag moves

- `v1` moved from `v1.1.1` (679b49b) to `v1.2.0` (eeb306c) on 2026-12-23.

## [1.1.1] - 2026-12-21

### Security

- gitleaks findings are counted as SARIF `error` (= high) when ci-templates
  aggregates results, so `fail-on: high` now gates a newly committed
  secret. gitleaks itself reports them at `warning` (= medium); the SARIF
  artifact is unchanged.
- DevSkim CLI is pinned: `microsoft/DevSkim-Action` is updated to the
  upstream commit (v1 tag) whose Dockerfile installs DevSkim CLI 1.0.90
  with a fixed `--version`. Previously the CLI was installed unpinned and
  the rule set could change between runs. `check-tool-pins.py` guards the
  pin.

### Compatibility

- Callers with `fail-on: high` (or `critical`) will now fail pull requests
  that introduce a gitleaks finding; previously only `fail-on: medium`
  gated secrets.

### Tag moves

- `v1` moved from `v1.1.0` (daa5ef4) to `v1.1.1` (679b49b) on 2026-12-21.

## [1.1.0] - 2026-12-21

Fixes for the review of 2026-12-21 (Refs #7–#12, #22).

### Security

- Pinning a release tag or commit SHA now pins the whole template:
  sibling workflows, scripts and configs all come from the referenced
  release instead of the moving `v1` tag (internal reference contract,
  `scripts/release/internal_refs.py`).
- gitleaks runs with `--redact`; secrets no longer appear in job logs or
  in the `gitleaks.sarif` artifact.
- pip-audit is removed from the python profile: it resolved and could
  build the scanned project's own requirements. Dependency auditing is
  done by OSV-Scanner (weekly) and Dependabot alerts.
- Release binaries (gitleaks, actionlint, osv-scanner) are verified by
  SHA-256 before use; Python tools (semgrep, zizmor, ruff) are installed
  from hash-locked, wheel-only requirement files.
- `actions/sarif-baseline` no longer expands expressions inside `run:`
  scripts; zizmor now audits composite actions as well as workflows,
  both here and in callers' repositories.
- ruff runs with `--isolated`, so a pull request cannot disable the
  security rules through `pyproject.toml`/`ruff.toml`.

### Fixed

- Scanner failures were treated as "0 findings" (`|| true`). Every
  scanner's exit code and SARIF output are now checked; failures are
  reported as *scan errors* and fail the run unless `scan-error: warn`.
- gitleaks never ran successfully since v1.0.0: the shared
  `configs/gitleaks.toml` did not load in gitleaks 8.30.1 (new, loading
  config: `configs/gitleaks/gitleaks.toml`). zizmor never
  produced SARIF since v1.0.0 (unsupported option). Both fixed.
- Repository visibility is determined from the event payload, then the
  REST API, and otherwise assumed private (SAST runs) instead of being
  treated as public.
- Fast pull-request runs count findings of full-scan tools (ruff, DevSkim,
  zizmor, actionlint) as new only in files the pull request changed, so
  pre-existing findings no longer trip `fail-on`.
- Deep runs compare every SARIF file (all tools) with the previous
  scheduled run and report `n/a` with a reason when no baseline is
  available, instead of 0.
- Language detection searches subdirectories; unknown profile names are
  reported. `paths-ignore` items are trimmed and also applied to DevSkim.
- actionlint results are SARIF and count towards totals and `fail-on`.
- Dependabot no longer proposes isolated bumps of the transitive pins
  in `configs/locks/` (they break the tools' own version constraints);
  selftest now installs semgrep and ruff from their hash locks, so an
  unresolvable lock fails CI.

### Added

- Input `scan-error` (`fail` | `warn`, default `fail`).
- `docs/MAINTAINING.md`, `AGENTS.md`, `examples/caller-private-python.yml`.
- Dependabot cooldown (7 days) for this repository.

### Changed

- README, ADOPTION and TRIAGE rewritten to match the actual behaviour
  (inputs, pinning options, per-tool "new" rules, suppressions, scan
  errors, CODEOWNERS for scan-steering files). The documentation no
  longer refers to the design specification kept outside this repository.
- Tool versions: unchanged (Semgrep 1.189.0, zizmor 1.33.1, ruff 0.17.7,
  gitleaks 8.30.1, actionlint 1.7.9, OSV-Scanner 2.7.1).

### Compatibility

- Runs that used to pass can now fail: scan errors fail by default, and
  gitleaks and zizmor (previously never producing results) now report
  findings; actionlint findings now also produce SARIF and count
  towards `fail-on`. Callers can set `scan-error: warn` temporarily.
- The python profile no longer produces `pip-audit.json`.
- The maintained gitleaks config moved to `configs/gitleaks/gitleaks.toml`.
  `configs/gitleaks.toml` stays as shipped in v1.0.2 for callers pinned
  to v1.0.0–v1.0.2 (their workflows fetch `configs/*` through `v1` and
  run gitleaks without `--redact`); gitleaks therefore keeps not running
  for them. Move such callers to the new release to get secret scanning.

### Tag moves

- `v1` moved from `v1.0.2` (96e57d8) to `v1.1.0` (daa5ef4) on 2026-12-21.

## [1.0.2] - 2026-12-14

### Changed

- Dependency updates from the first weekly Dependabot run:
  actions/checkout 4.4.0 → 7.0.1 (#2), actions/download-artifact
  4.3.0 → 8.0.2 (#3), Semgrep 1.188.0 → 1.189.0 (#4), and
  ruff 0.17.6 → 0.17.7 (#5).
- The composite actions' own pins, which Dependabot did not cover:
  actions/upload-artifact 4.6.2 → 7.0.2 (upload-sarif-artifact) and
  actions/cache v4 → 6.1.0 (setup-semgrep), SHA-pinned as before.

### Fixed

- The Semgrep and ruff bumps in #4/#5 only updated the version registry
  (`configs/requirements.txt`); the pins that actually run
  (`setup-semgrep` default and `security-python.yml`) are now in sync.
- Dependabot's github-actions coverage now includes
  `actions/setup-semgrep` and `actions/upload-sarif-artifact`, so
  composite-action pins get update PRs instead of silently ageing.

### Tag moves

- `v1` moved from `v1.0.1` (856beb8) to `v1.0.2` on 2026-12-14.

## [1.0.1] - 2026-12-14

### Fixed

- Tool-install steps in `hygiene.yml`, `deps.yml`, and the
  `setup-semgrep` action checked the installed tool's version in the
  same step that added its directory to `GITHUB_PATH`. Those additions
  only apply from the next step, so the version check failed with
  "command not found" (exit 127) and the hygiene job never ran its
  scans. Each install step now also extends `PATH` for itself.
  Found by the first real adopter (FilesBackup PR #1); the same failure
  had been present in this repository's own selftest since v1.0.0.

### Tag moves

- `v1` moved from `v1.0.0` (d9ad2d4) to `v1.0.1` on 2026-12-14.

## [1.0.0] - 2026-12-08

Initial release, implementing the design specification v0.2 (kept by
the repository owner outside this repository; not needed to use or
maintain ci-templates).

### Added

- Entry reusable workflow `security.yml`: detect (profiles / visibility /
  mode) → profile jobs → hygiene → deps (deep only) → summary with
  fail-on policy for new findings in fast PR runs.
- Language profiles for private repositories (Semgrep CE):
  - js-ts: `p/javascript`, `p/typescript`, `p/security-audit`
  - csharp: `p/csharp` + Microsoft DevSkim (SHA-pinned action)
  - java: `p/java`
  - python: `p/python` + ruff (`S` rules) + pip-audit
  - Public repositories skip SAST; CodeQL default setup covers them.
- `hygiene.yml`: gitleaks (pinned binary), actionlint (pinned binary),
  zizmor (pinned, shared config from this repository).
- `deps.yml`: OSV-Scanner (pinned binary), weekly deep runs only.
- Composite actions: `setup-semgrep`, `upload-sarif-artifact`,
  `sarif-baseline` (fingerprint diff against the previous deep SARIF).
- Shared configs: `configs/semgrep/`, `configs/gitleaks.toml`,
  `configs/zizmor.yml`, `configs/dependabot.template.yml`,
  `configs/requirements.txt` (pinned Python tool versions).
- Caller stub examples, adoption/triage docs, Dependabot for this
  repository, and `selftest.yml` (own-workflow lint + dogfooding smoke
  job).

### Notes

- All third-party GitHub Actions are pinned by commit SHAs verified on
  2026-12-08 (checkout v4.4.0, upload-artifact v4.6.2,
  download-artifact v4.3.0, cache v4, DevSkim-Action v1.0.16).
  ci-templates' own actions are referenced at `@v1` by design.
- Tool pins: Semgrep 1.188.0, zizmor 1.33.1, ruff 0.17.6,
  pip-audit 2.10.1, gitleaks 8.30.1, actionlint 1.7.9,
  OSV-Scanner 2.7.1.
- Open pilot items: real Actions consumption
  measurement, and whether cross-run artifact download needs
  `actions: read` on the caller stub.

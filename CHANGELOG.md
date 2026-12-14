# Changelog

All notable changes to ci-templates are recorded here.
Format: SemVer. The `v1` major tag is moved to the newest v1.x on each
release; every tag move (including rollbacks) is recorded here.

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

Initial release, implementing the approved spec v0.2 (maintained by the repository owner outside this repository).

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
- Open pilot items (spec 12-4, 12-8): real Actions consumption
  measurement, and whether cross-run artifact download needs
  `actions: read` on the caller stub.

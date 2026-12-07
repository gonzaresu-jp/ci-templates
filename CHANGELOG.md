# Changelog

All notable changes to ci-templates are recorded here.
Format: SemVer. The `v1` major tag is moved to the newest v1.x on each
release; every tag move (including rollbacks) is recorded here.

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

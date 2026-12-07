# ci-templates

Shared CI security and hygiene workflows for personal projects on GitHub,
distributed as reusable workflows from one central repository.

- **Public repositories**: SAST is provided by GitHub's CodeQL *default
  setup* (enabled per repository, outside this template). ci-templates
  adds secret scanning, workflow lint/security audits and weekly
  dependency audits on top.
- **Private repositories**: CodeQL requires a paid GitHub Code Security
  licence, so ci-templates runs a free OSS alternative stack instead —
  Semgrep CE, Microsoft DevSkim, ruff, pip-audit, gitleaks, zizmor and
  OSV-Scanner — and reports results as SARIF artifacts plus a job
  summary (the GitHub Security tab is a paid gate for private repos).

The design specification (v0.2, approved 2026-12-08) is maintained by the repository owner outside this repository, because it references private projects by name. This repository contains only generic templates and documentation.
Adoption steps: [`docs/ADOPTION.md`](docs/ADOPTION.md).
Reading results: [`docs/TRIAGE.md`](docs/TRIAGE.md).

## Usage

Add `.github/workflows/security.yml` to your repository:

```yaml
name: security
on:
  pull_request:
  push:
    branches: [main]
  schedule:
    - cron: '36 18 * * 0' # weekly deep run; stagger per project
permissions:
  contents: read
jobs:
  security:
    uses: gonzaresu-jp/ci-templates/.github/workflows/security.yml@v1
    with:
      profile: auto # auto | none | js-ts,csharp,java,python (comma-separated)
      fail-on: none # none | medium | high | critical
    permissions:
      contents: read
```

Ready-made stubs are in [`examples/`](examples/). No secrets are required
anywhere, and `pull_request_target` is never used.

Inputs (kept deliberately small; see spec section 5):

| Input | Default | Meaning |
|---|---|---|
| `profile` | `auto` | Language profiles to run; `auto` detects from manifests |
| `fail-on` | `none` | Fail PRs on new findings at/above this severity (fast mode only) |
| `paths-ignore` | (empty) | Comma-separated paths/globs to exclude |
| `semgrep-config-extra` | (empty) | Extra Semgrep config for the project |

## How it works

`security.yml` (detect) → per-language profile workflows (private repos
only; skipped on public) + `hygiene.yml` (always) + `deps.yml` (weekly
deep only) → `summary` job that aggregates SARIF artifacts and applies
the fail-on policy to new findings in fast PR runs only. Deep runs never
fail. See spec sections 4–8.

## Versioning

- Callers pin the **major tag** `@v1`. Referencing `@main` is prohibited.
- Releases follow SemVer (`v1.0.0`, `v1.1.0`, …). The `v1` tag is moved
  to the newest v1.x on each release; moves are recorded in
  [`CHANGELOG.md`](CHANGELOG.md).
- Breaking changes raise the major version.
- Third-party actions inside the workflows are pinned by commit SHA and
  updated via Dependabot PRs with human review. The only tag references
  are to ci-templates' own actions/workflows (`@v1`), which is the
  release contract itself; this exception is recorded in
  `configs/zizmor.yml`.

## Rollback

If a release breaks caller CI:

1. Identify the last good version tag (e.g. `v1.0.0`) from
   `CHANGELOG.md`.
2. Move the major tag back:
   ```bash
   git tag -f v1 v1.0.0
   git push origin v1 --force
   ```
3. Record the rollback and the reason in `CHANGELOG.md`.
4. Callers pick up the rolled-back `v1` on their next run; no caller
   change is needed. A caller that needs an immediate, individual
   workaround can pin its stub to a specific version tag instead.

## Security notes

- This repository is public by design: reusable workflows in a private
  repository cannot be called from public repositories. It therefore
  contains **no** project-specific data, hostnames, or secrets — only
  generic workflow/tooling code. Reviews check for this (spec section 9).
- All workflows run on `ubuntu-latest` with minimal permissions
  (`contents: read` unless documented otherwise).

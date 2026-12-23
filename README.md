# ci-templates

Shared CI security and hygiene workflows for personal projects on GitHub,
distributed as reusable workflows from one central repository.

- **Public repositories**: SAST is provided by GitHub's CodeQL *default
  setup* (enabled per repository, outside this template). ci-templates
  adds secret scanning, workflow lint/security audits and weekly
  dependency audits on top.
- **Private repositories**: CodeQL requires a paid GitHub Code Security
  licence, so ci-templates runs a free OSS alternative stack instead —
  Semgrep CE, Microsoft DevSkim, ruff, gitleaks, zizmor and
  OSV-Scanner — and reports results as SARIF artifacts plus a job
  summary (the GitHub Security tab is a paid gate for private repos).

Documentation (everything needed is in this repository):

| Read this | When |
|---|---|
| [`docs/ADOPTION.md`](docs/ADOPTION.md) | Adding ci-templates to a project |
| [`docs/TRIAGE.md`](docs/TRIAGE.md) | Reading results, "new" vs existing, false positives, scan errors |
| [`configs/semgrep/README.md`](configs/semgrep/README.md) | Semgrep rule packs, exclusions, extra configs |
| [`docs/MAINTAINING.md`](docs/MAINTAINING.md) / [`AGENTS.md`](AGENTS.md) | Changing or releasing ci-templates itself |

## Usage

Add `.github/workflows/security.yml` to your repository (any file name
works; ready-made stubs are in [`examples/`](examples/)):

```yaml
name: security
on:
  pull_request:
  push:
    branches: [main]
  schedule:
    - cron: '36 18 * * 0' # weekly deep run; pick your own minute/hour
permissions:
  contents: read
jobs:
  security:
    uses: gonzaresu-jp/ci-templates/.github/workflows/security.yml@v1
    with:
      profile: auto
      fail-on: none
    permissions:
      contents: read
```

No secrets are required anywhere, and `pull_request_target` is never used.

### Inputs

| Input | Default | Allowed values / format | Notes |
|---|---|---|---|
| `profile` | `auto` | `auto`, `none`, or a comma-separated subset of `js-ts,csharp,java,python` | `auto` searches the whole repository (not only the root) for `package.json` → js-ts, `*.csproj` → csharp, `build.gradle(.kts)`/`pom.xml` → java, `pyproject.toml`/`requirements.txt`/`setup.py` → python; `node_modules`, `bin`, `obj`, `.venv`, `venv`, `.tox`, `.git` are skipped. Unknown names are ignored and listed in the summary. |
| `fail-on` | `none` | `none`, `medium`, `high`, `critical` | Fails a **pull request** run in fast mode when a **new** finding is at/above the level. `critical` behaves exactly like `high` (SARIF has a single `error` level). Never applies to push or deep runs. |
| `paths-ignore` | (empty) | comma-separated paths/globs, e.g. `dist,generated/**` | Applied to Semgrep (`--exclude`), ruff (`--extend-exclude`) and DevSkim (ignore globs). **Not** applied to gitleaks, zizmor, actionlint or OSV-Scanner. Spaces around commas are trimmed; an item containing a space is ignored and reported. |
| `semgrep-config-extra` | (empty) | ONE Semgrep config: registry pack (`p/secrets`), URL, or path in your repository | Passed to every enabled language profile. Not comma-split. See `configs/semgrep/README.md` for the trade-offs. |
| `scan-error` | `fail` | `fail`, `warn` | A scanner that errors, crashes or writes no/invalid SARIF is a *scan error*: its findings are unknown. `fail` fails the run (in every mode); `warn` only reports it. Use `warn` temporarily, e.g. during a registry outage. |
| `runs-on` | (empty) | one runner label | Runner label for every job. Empty = the caller repository variable `CI_RUNS_ON` when set, otherwise `ubuntu-latest`. Set it (or the variable) to a self-hosted runner label to run the scans there; see `docs/ADOPTION.md`. |

## How it works

`security.yml` runs:

1. **detect** — profiles, visibility (event payload → REST API → assume
   private), mode (`deep` for the caller's `schedule` event, `fast`
   otherwise) and the ci-templates commit to fetch shared scripts/configs
   from (see [Pinning](#pinning)).
2. **profile jobs** (js-ts / csharp / java / python) for the detected
   profiles. On a **public** repository these jobs still start but skip
   all SAST steps (CodeQL default setup covers public repositories); the
   summary shows them as *skipped*.
3. **hygiene** (always): gitleaks, actionlint, zizmor.
   **deps** (deep only): OSV-Scanner over the repository's lockfiles.
4. **summary**: one job summary with per-job totals, new findings,
   per-SARIF severity counts, baseline notes and scan errors; applies
   `fail-on` and `scan-error`.

Every scanner is installed from a pinned version with an integrity check
(SHA-256 for release binaries, hash-locked `pip` installs into separate
virtual environments for Python tools), and nothing builds or runs the caller's code. Results are kept as
artifacts `security-sarif-<job>-<sha>` (7 days for fast runs, 30 days for
deep runs); gitleaks' report is stored without secret values and without
commit author data or messages. How "new" is decided per tool and mode: [`docs/TRIAGE.md`](docs/TRIAGE.md).

## Pinning

Choose how your stub references ci-templates:

| Reference | Updates | Immutability |
|---|---|---|
| `@v1` (default) | Automatic: every v1.x release | Moving tag. You trust every future v1 release. |
| `@v1.2.3` | Manual | Fixed as long as the release tag is not moved. |
| `@<full commit SHA> # v1.2.3` | Via Dependabot (`github-actions` ecosystem, see `configs/dependabot.template.yml`) or manually | Fixed. Recommended for important repositories. |

Since the release that introduced this section, everything a pinned
release fetches from ci-templates at run time — the sibling workflows,
the shared scripts and configs — comes from that release's own commit,
so pinning a tag or SHA really pins the whole template. (Releases up to
v1.0.2 resolved their internal parts through the moving `v1` tag; if your
stub pins one of those, see
[Moving off v1.0.x](docs/ADOPTION.md#7-moving-off-v10x-re-pinning).) Referencing `@main` is prohibited.

## Versioning and releases

- Releases follow SemVer (`v1.0.0`, `v1.1.0`, …). The `v1` tag is moved
  to the newest v1.x on each release; moves are recorded in
  [`CHANGELOG.md`](CHANGELOG.md). Breaking changes raise the major version.
- Third-party actions are pinned by commit SHA and updated via
  Dependabot PRs with human review. The release procedure (including how
  internal references are pinned to the release commit) is in
  [`docs/MAINTAINING.md`](docs/MAINTAINING.md).

## Rollback

If a release breaks caller CI:

1. Identify the last good version tag (e.g. `v1.1.0`) from
   `CHANGELOG.md`.
2. Move the major tag back:
   ```bash
   git tag -f v1 'v1.1.0^{}'
   git push origin v1 --force
   ```
3. Record the rollback and the reason in `CHANGELOG.md`.
4. Callers on `@v1` pick up the rolled-back release on their next run.
   A caller that needs an immediate, individual workaround can pin its
   stub to a specific release tag or commit SHA instead (see
   [Pinning](#pinning)).

## Security notes

- This repository is public by design: reusable workflows in a private
  repository cannot be called from public repositories. It therefore
  contains **no** project-specific data, hostnames, or secrets — only
  generic workflow/tooling code. Reviews check for this.
- All workflows run on `ubuntu-latest` with `permissions: contents: read`.
  No job builds, installs or executes code from the scanned repository.

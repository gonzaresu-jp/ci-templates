# Adoption guide — adding ci-templates to a project

Work through the checklist in order; the items marked **mandatory** close
real coverage gaps if skipped.

## 1. Pre-checks

- [ ] **(mandatory, public repositories)** Confirm CodeQL **default setup**
      is enabled: Repository → Settings → Code security → *CodeQL
      analysis* → Default.
      ci-templates never runs CodeQL. For a public repository, SAST
      coverage comes *only* from default setup; if it is off, there is no
      SAST at all. If it is off, enable it before adding the stub.
- [ ] **(mandatory, private repositories)** Enable **Dependabot alerts**:
      Repository → Settings → Code security → *Dependabot alerts*.
      This is free for private repositories and is the primary dependency
      alerting channel (OSV-Scanner in ci-templates runs weekly only).
- [ ] Copy `configs/dependabot.template.yml` to `.github/dependabot.yml`
      in your repository, keeping only the ecosystems you use.
- [ ] Note your default branch. Scheduled (deep) runs always run on the
      default branch; the examples use `push: branches: [main]` — change
      that filter if your default branch has another name.

## 2. Add the caller stub

Copy the matching file from `examples/` into `.github/workflows/` of your
repository:

| Your project | Example |
|---|---|
| Public (any language) | `examples/caller-public-js.yml` |
| Private, C# (+ Java) | `examples/caller-private-csharp-java.yml` |
| Private, Python, with exclusions / extra rules | `examples/caller-private-python.yml` |
| Anything else / unsure | `examples/caller-minimal.yml` |

Rules for the stub:

- **File name**: any name works, but `security.yml` is recommended. The
  deep-run baseline lookup searches previous runs of the caller's
  workflow file and falls back to `security.yml` if it cannot determine
  the name.
- **Reference**: `@v1` (moving major tag), a release tag, or a full
  commit SHA with a version comment — see README "Pinning" for the
  trade-offs. Pinning a SHA and letting Dependabot's `github-actions`
  ecosystem propose updates is recommended for important repositories.
  Never `@main`.
- **Cron**: pick your own minute and hour; do not copy the example's
  schedule unchanged into every repository. A minute other than `0`/`30`
  and an hour outside your team's working hours keeps runs from queueing
  at the same time as other projects (GitHub may delay scheduled runs at
  busy times such as the top of the hour).
- **Permissions**: keep `permissions: contents: read` both at workflow
  and job level. Do not add `security-events: write` (ci-templates never
  uploads to the Security tab) and never use `pull_request_target`.
  Adding `actions: read` to the stub has **no effect** in v1: a called
  workflow can only reduce the permissions it receives, and v1's jobs
  request `contents: read` only (see §4).
- **fail-on**: start with `none`. Raise it to `high` (or `medium`) only
  after roughly two weeks of false-positive cleanup.
- **scan-error**: leave at `fail` (default). Set `warn` only temporarily,
  e.g. during an outage of the Semgrep registry, and revert afterwards.

## 3. Protect the files that steer the scan

Several files in **your** repository change what ci-templates reports.
Any pull request can edit them, so a pull request could also hide its
own findings. Add them to `CODEOWNERS` (with "Require review from Code
Owners" in the branch protection or ruleset of the default branch) so a
change to them needs an owner's review:

```text
# CODEOWNERS (adjust the owner)
/.github/workflows/      @your-org/security-owners
/.github/actions/        @your-org/security-owners
/.github/actionlint.yaml @your-org/security-owners
/.github/dependabot.yml  @your-org/security-owners
/.gitleaksignore         @your-org/security-owners
/.semgrepignore          @your-org/security-owners
/osv-scanner.toml        @your-org/security-owners
# plus any local Semgrep config used via semgrep-config-extra
```

The `paths-ignore` and `semgrep-config-extra` inputs live in the stub
under `.github/workflows/`, which the first line covers.

## Choosing the runner (self-hosted)

Every job runs on `ubuntu-latest` by default. To run them on another
runner, either pass the `runs-on` input in the stub or set the
repository variable `CI_RUNS_ON` in the caller repository (the input
wins when both are set). One label only; label sets are not supported.

```yaml
    with:
      runs-on: my-self-hosted-label
```

Deleting both the input and the variable returns the jobs to
`ubuntu-latest`; deleting only the input falls back to the variable.

Self-hosted notes:

- The jobs check out the scanned repository and run pinned scanner
  binaries and Python tools on the runner; they never build or execute
  the scanned code. Still, treat the runner as exposed to untrusted
  input on pull requests: use an ephemeral or otherwise isolated
  runner, and do not register a self-hosted runner on a public
  repository.
- The variable is not a gate. On a `pull_request` from a fork, the stub
  comes from the pull request itself, so its author can set the
  `runs-on` input to any label your runner group allows and send the
  jobs to that runner. The actual controls are on the GitHub side:
  restrict the runner group to the repositories that should use it,
  require approval before workflows run for fork pull requests, or use
  ephemeral runners.
- A label with no online runner leaves the jobs queued (and the run
  without a summary) until a runner with that label appears or the run
  is cancelled.
- The runner needs `git`, `python3` with the `venv` module, and
  network access to fetch ci-templates and the pinned tools, like a
  GitHub-hosted Ubuntu runner.

## 4. First runs

1. Open a small pull request and confirm the `security` workflow
   finishes. Check the job summary of the `summary` job: per-job totals,
   new findings, per-SARIF severity table, notes, scan errors.
2. **Deep mode** is selected only for the caller's `schedule` event; a
   manual (`workflow_dispatch`) run is fast mode. Verify deep mode with
   the first real scheduled run after the stub is on the default branch.
   For an earlier check, temporarily set the cron a few minutes ahead,
   wait for the run, then restore your normal schedule.
3. The *new* count of a deep run is `n/a` (not 0) whenever no previous
   deep result could be read. This is always the case for the first deep
   run. In v1 it is also expected afterwards in private repositories:
   reading another run's artifacts needs `actions: read`, which v1's jobs
   do not request (enabling it changes the permission contract and is
   left to a major version). The deep run's findings themselves are
   complete; the summary's *Notes* section shows the reason.
4. Download a `security-sarif-*` artifact and confirm SARIF files are
   present (fast retention 7 days, deep 30 days).

## 5. Reading results

See `docs/TRIAGE.md`.

## 6. Rollback

If a ci-templates release breaks your CI:

- If your stub uses `@v1`, the maintainers move `v1` back (README
  "Rollback"). As an immediate per-project workaround, pin the stub to
  the last good release tag or its commit SHA.
- If your stub pins a SHA or release tag, nothing changes for you until
  you update the pin.

## 7. Moving off v1.0.x (re-pinning)

This applies to you if your stub references `v1.0.0`, `v1.0.1`, `v1.0.2`
or one of their commits. A stub that uses `@v1` already runs the newest
release and needs no change.

Why a v1.0.x pin should not stay:

- **It is not a real pin.** v1.0.x workflows load their composite actions
  and configs through the moving `v1` tag. Your runs combine old
  workflows with code from later releases.
- **There is no secret scanning.** gitleaks does not start with the config
  those workflows load, and the run still looks clean.
- **Failures are invisible.** Scanner errors are discarded (`|| true`) and
  count as "0 findings".
- **Python projects:** pip-audit resolves the project's own requirements,
  which can run build code of the scanned project in the CI job.
- **Output is not masked.** The old workflows call gitleaks without
  redaction. That is why the config they load is left as it is: making it
  work would put secret values into logs and artifacts.

All of this is in the old workflow files themselves, so later releases of
ci-templates cannot repair it. Only changing your reference does.

Steps:

- [ ] Find the newest v1.x release in [`CHANGELOG.md`](../CHANGELOG.md)
      and read the *Compatibility* notes of every release after yours.
      Expect new findings and possibly failing runs: scanners that never
      worked now report, and scan errors fail the run by default.
- [ ] Update the `uses:` line of your stub to that release: either its tag
      or, for important repositories, its full commit SHA with a version
      comment.
      ```yaml
      uses: gonzaresu-jp/ci-templates/.github/workflows/security.yml@<full commit SHA> # v1.x.y
      ```
      Use the SHA of the commit, not of the tag object:
      `git ls-remote https://github.com/gonzaresu-jp/ci-templates 'v1.x.y^{}'`.
- [ ] Enable Dependabot for the `github-actions` ecosystem
      (`configs/dependabot.template.yml`), so the reference does not fall
      behind again.
- [ ] Open a pull request with the change and read the summary of its
      `security` run:
  - [ ] `hygiene` has the status *ran*;
  - [ ] `gitleaks.sarif`, `actionlint.sarif` and `zizmor.sarif` are listed
        under *Findings per SARIF file*;
  - [ ] there is no *Scan errors* section. If there is one, see
        `docs/TRIAGE.md`; do not switch to `scan-error: warn` for good.

Old artifacts: re-pinning does not change what earlier runs stored.
Artifacts expire after 7 days (fast runs) or 30 days (deep runs). Until
then they can contain secret values, for example in code excerpts of a
finding, or, up to v1.1.1, in commit messages copied into
`gitleaks.sarif`. If that is possible in your repository, delete the
`security-sarif-*` artifacts of the affected runs instead of waiting, and
rotate the secrets: anyone who could read the runs may have downloaded
them.

## Known exceptions (v1)

- OSV-Scanner is run as a pinned binary rather than via
  `google/osv-scanner-action`'s reusable workflow, because that workflow
  uploads SARIF to the Security tab (paid gate for private repos). See
  the header comment in `.github/workflows/deps.yml`.
- DevSkim (csharp profile) runs via `microsoft/DevSkim-Action`, pinned by
  commit SHA to a commit whose Dockerfile installs a fixed DevSkim CLI
  version (1.0.90), so the rule set only changes with ci-templates
  releases. The action's base image tag is not digest-pinned upstream.

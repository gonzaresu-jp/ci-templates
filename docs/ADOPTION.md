# Adoption guide — adding ci-templates to a project

This is the detailed version of spec section 10. Work through the
checklist in order; the items marked **mandatory** close real coverage
gaps if skipped.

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
- [ ] Confirm the repository's default branch is `main` (the caller stub
      and the baseline logic assume it; adjust the stub if yours differs).

## 2. Add the caller stub

Copy the matching file from `examples/` to `.github/workflows/security.yml`
in your repository:

| Your project | Example |
|---|---|
| Public, JS/TS | `examples/caller-public-js.yml` |
| Private, C# (+ Java) | `examples/caller-private-csharp-java.yml` |
| Anything else / unsure | `examples/caller-minimal.yml` |

Rules for the stub:

- Reference is always `@v1` (major tag). Never `@main`.
- Stagger the weekly cron per project; do not copy `36 18 * * 0` into
  every repository unchanged.
- Keep `permissions: contents: read`. Do not add `security-events: write`
  (ci-templates never uploads to the Security tab) and never use
  `pull_request_target`.
- Start with `fail-on: none`. Raise it to `high` only after roughly two
  weeks of false-positive cleanup (spec section 8).

> Pilot item (spec 12-8): the deep-run baseline comparison downloads the
> previous run's artifact with the `gh` CLI, which may require
> `actions: read`. In v1 the stub does **not** grant it; the baseline step
> degrades gracefully (all findings treated as existing). If the pilot
> shows the permission is required and wanted, add one line to the stub:
> `actions: read` under the job's `permissions:`.

## 3. First runs

1. Open a small pull request and confirm the `security` workflow finishes
   (target: under 5 minutes in fast mode).
2. Check the job summary of the `summary` job: per-job totals, new vs
   existing, severity table.
3. Trigger the weekly deep run once by hand to verify it completes
   (target: under 15 minutes). Note: deep mode is selected when the
   caller's event is `schedule`. To test it before the first scheduled
   run, temporarily add `workflow_dispatch` handling is *not* supported —
   instead, verify via the first real scheduled run, or temporarily set
   the cron to a few minutes in the future on a test branch merged to the
   default branch. (This constraint is a known v1 limitation; see
   docs/TRIAGE.md for how results are read.)
4. Download a `security-sarif-*` artifact and confirm SARIF files are
   present (fast retention 7 days, deep 30 days).

## 4. Reading results

See `docs/TRIAGE.md`.

## 5. Rollback

If a ci-templates release breaks caller CI, follow the rollback procedure
in the top-level `README.md` (move the `v1` tag back to the previous
v1.x). As a per-project emergency measure, a caller can pin its stub to a
specific version tag (e.g. `@v1.0.0`) instead of `@v1`.

## Known exceptions (v1)

- Third-party actions are pinned by verified commit SHAs, except
  ci-templates' own composite actions, which are referenced at `@v1`
  (release-tag contract; allowed in `configs/zizmor.yml`).
- OSV-Scanner is run as a pinned binary rather than via
  `google/osv-scanner-action`'s reusable workflow, because that workflow
  uploads SARIF to the Security tab (paid gate for private repos). See
  the header comment in `.github/workflows/deps.yml`.

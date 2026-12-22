# Triage guide — reading ci-templates results

## Where results live

- **Job summary** of the `summary` job in the `security` workflow run.
  This is the primary reading surface. Sections:
  - *Findings per job*: status (`ran`, `skipped`, `not run`, or a failure),
    total findings, **new** findings and scan errors per job.
  - *Findings per SARIF file*: counts by SARIF level for every tool.
    The job totals and this table add up to the same numbers (every tool,
    including actionlint, writes SARIF).
  - *New findings*: the findings that count for `fail-on` (rule, file,
    line; up to 50 rows).
  - *Notes*: input problems (e.g. an unknown profile name), deep-run
    baseline problems.
  - *Scan errors*: scanners that failed (see below).
- **Artifacts** named `security-sarif-<job>-<commit SHA>` on the same run,
  each containing:
  - the raw SARIF files (`semgrep-<profile>.sarif`, `ruff.sarif`,
    `devskim.sarif`, `gitleaks.sarif`, `actionlint.sarif`, `zizmor.sarif`,
    `osv.sarif`);
  - `new-findings-<job>.json`: the job's new findings and how they were
    decided;
  - `scan-errors-<job>.txt` when a scanner failed.

  Retention: fast runs 7 days, deep runs 30 days. `gitleaks.sarif` says
  *which rule matched where*, never the secret, and not who committed it:
  gitleaks' own report also carries the author name, e-mail address,
  date and full commit message, which ci-templates removes before the
  file is stored. Rule, file, line and commit SHA are kept; look up the
  rest with `git show <SHA>`.
- There is deliberately **no** upload to the GitHub Security tab:
  public repositories get CodeQL alerts there from default setup, and
  the Security tab is a paid gate for private repositories.

## Modes

| Event of the caller | Mode |
|---|---|
| `pull_request` | fast, gated by `fail-on` |
| `push` (and anything else that is not `schedule`) | fast, never gated |
| `schedule` | deep, never fails on findings |

A deep run cannot be started by hand in v1 (`workflow_dispatch` runs are
fast mode).

## What is scanned and what counts as "new"

| Tool (job) | fast, pull request | fast, push | deep (weekly) |
|---|---|---|---|
| Semgrep (profiles) | Changes vs the PR base only (`--baseline-commit`) → all **new** | Whole repository → none new | Whole repository → diff vs previous deep run |
| ruff, DevSkim (profiles) | Whole repository → **new only if in a file changed by the PR** | Whole repository → none new | Whole repository → diff vs previous deep run |
| gitleaks (hygiene) | PR commit range → all **new** | Pushed range (last 50 commits if the range is unavailable) → none new | Full history → diff vs previous deep run |
| actionlint, zizmor (hygiene) | All workflows / composite actions → **new only if in a file changed by the PR** | All → none new | All → diff vs previous deep run |
| OSV-Scanner (deps) | not run | not run | All lockfiles → diff vs previous deep run |

Notes:

- "Changed by the PR" = `git diff base...head` of the pull request. A
  pre-existing finding in a file the PR touches therefore counts as new;
  fix it or suppress it (see below) when you touch that file.
- Deep-run diff: each SARIF file is compared with the file of the same
  name in the artifact of the previous *successful scheduled* run, using
  a fingerprint of rule ID + file + snippet hash (line numbers are not
  used, so moving code does not create new findings). Findings with the
  same fingerprint are **counted**: one before and two now means one new
  finding. All gitleaks findings of one rule in one file share a
  fingerprint, because the redacted snippet is always the same. If one
  finding was fixed and an identical one added since the previous run,
  the count is unchanged and nothing is shown as new.
- **No usable baseline → `n/a`, not 0.** The summary's *Notes* say why:
  - `missing`: first deep run, artifact expired (30 days), or a tool was
    newly added — expected;
  - `error`: the lookup failed. With v1's permissions (`contents: read`)
    reading another run's artifacts typically fails in private
    repositories, because that needs `actions: read`, which v1 cannot
    request without breaking existing caller stubs. Deep results are still
    complete; only the new/existing split is unavailable.
  - `partial`: some files had a previous version, some did not.

## fail-on

- Applies **only** to new findings, **only** in fast mode, **only** on
  pull requests. Deep runs never fail on findings; push runs neither.
- Severity labels are the tools' own. In SARIF terms: `error` ≈
  high/critical, `warning` ≈ medium, `note` ≈ low/info.
  `fail-on: high` fails when a new finding has SARIF level `error`;
  `fail-on: medium` also fails on `warning`. `fail-on: critical` is the
  same as `high` (SARIF has no separate critical level).
- Tool levels worth knowing: gitleaks itself reports findings at
  `warning`, but ci-templates counts them as `error` when aggregating,
  so `fail-on: high` gates a newly committed secret (the SARIF artifact
  keeps gitleaks' own level). actionlint findings are reported at
  `warning`.
- Default is `none` (report only). Raise per project after the
  false-positive cleanup period.

## Scan errors

A *scan error* means a scanner did not complete: it exited with an error
code, its SARIF file is missing or not valid SARIF (including a file that
does not state its results at all), its job failed, or the run's
artifacts or job results could not be read. Its findings are unknown, so
the run is **not** clean. With `scan-error: fail` (default) the summary
job fails in every mode; with `warn` the error is only reported.

Typical causes and what to do:

| Symptom in *Scan errors* | Likely cause |
|---|---|
| `semgrep: exited with code 2/7` | Registry unreachable, or `semgrep-config-extra` points to a missing/invalid config |
| `gitleaks: pull request range … is not available` | Checkout problem; re-run the job |
| `…: produced no X.sarif` / `not valid SARIF` | The tool crashed; check that job's log |
| `gitleaks: personal metadata could not be removed …` | gitleaks wrote an unexpected report. It is discarded rather than uploaded; the reason is in the hygiene job's log |
| `job X finished with result 'failure'` | An install step failed (e.g. a checksum mismatch — treat as a supply-chain alarm, do not bypass) |

In v1.0.x, all of these were silently treated as "0 findings".

## False positives

Suppress centrally and with a reason, so it can be audited later. Every
suppression file below lives in **your** repository and can be changed by
any pull request — protect them with `CODEOWNERS` (docs/ADOPTION.md) and
review changes to them like code.

| Tool | Allowed suppression | Not effective |
|---|---|---|
| gitleaks | `.gitleaksignore` (finding fingerprints) with a comment line explaining each entry; a generic, project-independent false positive may go into `configs/gitleaks/gitleaks.toml` here (see its header) | your own `.gitleaks.toml` (ci-templates always passes its shared config) |
| Semgrep | `paths-ignore` for whole directories; `nosemgrep: <rule-id>` with a reason for a single line (Semgrep has no central allowlist); `.semgrepignore` | — |
| ruff | `paths-ignore`; `# noqa: S<nnn>` with a reason on the line | `pyproject.toml` / `ruff.toml` settings (ruff runs with `--isolated`) |
| DevSkim | `paths-ignore`; DevSkim's own inline suppression comment | — |
| zizmor | fix the workflow; otherwise an inline `# zizmor: ignore[<rule>] -- <reason>` on the reported line | `configs/zizmor.yml` here (shared by all callers; no project-specific entries) |
| actionlint | fix the workflow; otherwise actionlint's own config file `.github/actionlint.yaml` in your repository | `configs/zizmor.yml` (actionlint does not read it) |
| OSV-Scanner | update the dependency (Dependabot alerts track this); an `osv-scanner.toml` ignore entry with a reason and expiry only if unavoidable | — |

When reporting CI results to the project owner, group findings by count
and common pattern rather than reporting each finding as a separate
incident.

## If a scan looks wrong

- *No SAST results on a public repo*: expected — check CodeQL default
  setup in the repository settings instead (see ADOPTION.md §1).
- *Deep run shows `n/a` new findings*: no usable baseline; the *Notes*
  section says why (see above).
- *A language profile was not run*: check the `detect` job log — no
  matching manifest was found anywhere in the repository, or the
  `profile` input excluded it (unknown names are listed in *Notes*).
- *Visibility looks wrong*: the summary shows where it came from (event
  payload, REST API, or "assumed private").
- *Everything is red after a ci-templates release*: use the rollback
  procedure in README.md.

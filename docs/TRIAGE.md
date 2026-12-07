# Triage guide — reading ci-templates results

## Where results live

- **Job summary** of the `summary` job in the `security` workflow run:
  per-job totals, new vs existing counts, and a per-SARIF-file severity
  table. This is the primary reading surface.
- **Artifacts** named `security-sarif-<profile>-<commit SHA>` on the same
  run: the raw SARIF files (plus `pip-audit.json` for Python and
  `actionlint.txt` for hygiene). Retention: fast runs 7 days, deep runs
  30 days.
- There is deliberately **no** upload to the GitHub Security tab:
  public repositories get CodeQL alerts there from default setup, and
  the Security tab is a paid gate for private repositories.

## New vs existing

| Mode | How "new" is decided |
|---|---|
| fast, pull request | Semgrep runs with `--baseline-commit <PR base>`, so its SARIF contains only new findings. gitleaks scans only the PR commit range. Everything reported is "new". |
| fast, push | Full scan, but findings are treated as **existing** (pushes to main must not be blocked by pre-existing findings). |
| deep (weekly schedule) | Current SARIF is fingerprinted (rule ID + file + snippet hash) and compared with the previous deep run's SARIF artifact (`actions/sarif-baseline`). Findings absent from the baseline are "new". |
| deep, no baseline | If no previous artifact exists (first run, expired, or missing `actions: read` permission), **all** findings are treated as existing and the summary says so (spec 7.1-3). |

## fail-on

- Applies **only** to new findings, **only** in fast mode, **only** on
  pull requests. Deep runs never fail.
- Severity labels are the tools' own. In SARIF terms: `error` ≈
  high/critical, `warning` ≈ medium, `note` ≈ low/info.
  `fail-on: high` therefore fails when a new finding has SARIF level
  `error`; `fail-on: medium` also fails on `warning`.
- Default is `none` (report only). Raise per project after the
  false-positive cleanup period.

## False positives

Do NOT scatter suppression comments through the code. Suppression is
centralised, with reasons, so it can be audited later (spec section 8):

1. **gitleaks**: add the entry to the allowlist in
   `configs/gitleaks.toml` (in ci-templates) **only** if it is generic.
   Project-specific cases belong in the project's own gitleaks config /
   `.gitleaksignore`. Every entry needs a comment stating what the string
   is and why it is not a secret.
2. **Semgrep**: prefer the project's `paths-ignore` input for whole
   directories. For a single false-positive line, the project may use a
   `nosemgrep` comment with a reason — this is the one exception to the
   "no code comments" rule, because Semgrep has no central allowlist.
3. **zizmor / actionlint**: fix the workflow if the finding is real;
   otherwise record the exception in `configs/zizmor.yml` with a comment.
4. **OSV-Scanner / pip-audit**: a vulnerable dependency is fixed by
   updating it (Dependabot alerts track this), not by allowlisting.

When reporting CI results to the project owner, group findings by count
and common pattern rather than reporting each finding as a separate
incident.

## If a scan looks wrong

- *No SAST results on a public repo*: expected — check CodeQL default
  setup in the repository settings instead (see ADOPTION.md §1).
- *Deep run shows 0 new findings right after adoption*: expected when no
  baseline artifact existed; the note in the summary confirms it.
- *A whole job was skipped*: check the `detect` job output — the profile
  was not detected (manifest missing) or was excluded by the `profile`
  input.
- *Everything is red after a ci-templates release*: use the rollback
  procedure in README.md.

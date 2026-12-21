# Semgrep configuration (shared)

ci-templates uses Semgrep CE with registry rule packs only. No local rules
are shipped in v1; projects that need extra rules pass them through the
`semgrep-config-extra` input of the caller stub (a registry pack, a URL,
or a path inside their own repository).

## Rule packs per profile

| Profile | Packs | Notes |
|---|---|---|
| js-ts | `p/javascript`, `p/typescript`, `p/security-audit` | |
| csharp | `p/csharp` | Plus Microsoft DevSkim (separate step, not Semgrep) |
| java | `p/java` | Minimal configuration in v1 |
| python | `p/python` | Plus ruff `S` rules (separate step) |

## Exclusions

Project-specific exclusions are NOT added here. They are passed per project
via the `paths-ignore` input (comma-separated; spaces around commas are
trimmed). It is forwarded to Semgrep as `--exclude`, to ruff as
`--extend-exclude` and to DevSkim as ignore globs, so this repository stays
free of project-specific data.

`semgrep-config-extra` takes ONE extra config (a registry pack such as
`p/secrets`, a URL, or a path inside the caller repository) and is passed
to every enabled language profile. Prefer a registry pack or a path in your
own repository: a URL is fetched at run time and can change under you, and
a path in the repository can be edited by any pull request (protect it
with CODEOWNERS, see docs/ADOPTION.md).

A `.semgrepignore` file in the caller repository is also honoured by
Semgrep; treat it like any other suppression file (CODEOWNERS).

Common candidates for `paths-ignore` in caller repositories:

- generated code directories
- vendored dependencies not covered by the default Semgrep exclusions
  (`node_modules/`, `.git/` etc. are already skipped by Semgrep)

## Limitations

Semgrep CE performs limited cross-file data-flow analysis compared with
CodeQL. That is accepted for private repositories; public repositories use
CodeQL default setup instead. If Semgrep's licence or terms change,
OpenGrep (a Semgrep fork) is the designated fallback candidate.

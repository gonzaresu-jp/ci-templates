# Semgrep configuration (shared)

ci-templates uses Semgrep CE with registry rule packs only. No local rules
are shipped in v1; projects that need extra rules pass them through the
`semgrep-config-extra` input of the caller stub (a registry pack, a URL,
or a path inside their own repository).

## Rule packs per profile

| Profile | Packs | Notes |
|---|---|---|
| js-ts | `p/javascript`, `p/typescript`, `p/security-audit` | Per spec section 6.2 |
| csharp | `p/csharp` | Plus Microsoft DevSkim (separate step, not Semgrep) |
| java | `p/java` | Minimal configuration in v1 |
| python | `p/python` | Plus ruff `S` rules and pip-audit (separate steps) |

## Exclusions

Project-specific exclusions are NOT added here. They are passed per project
via the `paths-ignore` input (comma-separated, forwarded to Semgrep as
`--exclude`), so this repository stays free of project-specific data.

Common candidates for `paths-ignore` in caller repositories:

- generated code directories
- vendored dependencies not covered by the default Semgrep exclusions
  (`node_modules/`, `.git/` etc. are already skipped by Semgrep)

## Limitations

Semgrep CE performs limited cross-file data-flow analysis compared with
CodeQL. That is accepted for private repositories (spec section 6.2);
public repositories use CodeQL default setup instead. If Semgrep's
licence or terms change, OpenGrep (a Semgrep fork) is the designated
fallback candidate (spec section 13).

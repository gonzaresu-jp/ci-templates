# Instructions for coding agents

This repository is **public** and is executed by other repositories' CI.
Read `docs/MAINTAINING.md` before changing anything; it is the
authoritative maintainer guide. The essentials:

## Never

- Push, merge, create or move tags (including `v1`), or publish releases
  unless the human maintainer explicitly asks for that specific action.
- Add project-specific names, hostnames, internal URLs, personal data or
  secrets to any file. Describe security problems only at the level of
  conditions and impact — no reproduction steps or payloads.
- Write a version number, checksum or upstream behaviour you have not
  verified from the upstream release, official documentation or an
  actual run. Leave it as an open item instead.
- Reference this repository from its own workflows with
  `uses: gonzaresu-jp/ci-templates/...` or a literal `ref: v1`; use `./`
  for sibling workflows and the fetched `scripts/`/`configs/` for the rest
  (see "Internal references").
- Hard-code tool versions or download URLs in workflows; installs go
  through `scripts/ci/install-tools.sh` and the pin files.
- Weaken a scanner's failure handling (e.g. `|| true`, ignoring exit
  codes) — a scanner that fails must surface as a scan error.
- Rename/remove `actions/*`, their inputs, or the `configs/*` paths
  listed in "v1.0.x compatibility constraint", or edit the legacy
  `configs/gitleaks.toml` (see the same section for why).

## Always

- Keep `permissions: contents: read` (or less) and never use
  `pull_request_target`, caller secrets, or steps that build or execute
  the scanned repository's code.
- Pass untrusted values (inputs, event fields, file names) to `run:`
  scripts through `env:`, never by `${{ }}` inside the script.
- Pin third-party actions by full commit SHA with a version comment.
- Run the local checks from `docs/MAINTAINING.md` ("Local checks") and
  report which ones you ran and their results; say plainly what you could
  not run.
- Add user-visible changes to `CHANGELOG.md` under `[Unreleased]`.

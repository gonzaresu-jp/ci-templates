#!/usr/bin/env bash
# Download the previous deep-run SARIF artifact of one job as a baseline.
#
# Usage: fetch-baseline.sh <artifact-name-prefix> <dest-dir>
#
# Looks up the latest *successful* scheduled run of the caller's workflow
# on the default branch and downloads its artifact(s) whose name starts
# with <artifact-name-prefix> into <dest-dir>/files/.
#
# The outcome is never silent. It is written to:
#   <dest-dir>/status  one of: found | missing | error
#   <dest-dir>/reason  one line, human readable
# "missing" = there is legitimately nothing to compare with (first deep
# run, previous artifact expired). "error" = the lookup itself failed
# (typically: the token cannot read Actions data). Callers must not treat
# "error" as "no new findings".
#
# Environment:
#   GH_TOKEN             token for the gh CLI (github.token)
#   GITHUB_REPOSITORY    owner/repo (set by the runner)
#   GITHUB_WORKFLOW_REF  caller workflow ref (set by the runner); the
#                        workflow file name is taken from it
#   WORKFLOW_FILE        optional override of the workflow file name
#   DEFAULT_BRANCH       optional; looked up via the API when empty
#
# The script always exits 0 so the scan job can continue and report.
set -u

prefix="${1:?artifact name prefix required}"
dest="${2:?destination directory required}"

# The composite action documents being called once per SARIF file in the
# same job, always with the same destination. Clear any previous call's
# download and status so stale files cannot be mistaken for this call's
# baseline (and so `gh run download` does not refuse to overwrite).
case "$dest" in
  ""|"/") echo "fetch-baseline: refusing unsafe destination '$dest'" >&2; exit 0 ;;
esac
rm -rf "$dest/files" "$dest/status" "$dest/reason" "$dest"/*.err
mkdir -p "$dest/files"
status_file="$dest/status"
reason_file="$dest/reason"

finish() {
  printf '%s\n' "$1" > "$status_file"
  printf '%s\n' "$2" > "$reason_file"
  if [ "$1" = "error" ]; then
    echo "::warning title=ci-templates baseline unavailable::$2"
  else
    echo "baseline: $1 - $2"
  fi
  exit 0
}

workflow_file="${WORKFLOW_FILE:-}"
if [ -z "$workflow_file" ]; then
  # owner/repo/.github/workflows/<file>@<ref>  ->  <file>
  wf_ref="${GITHUB_WORKFLOW_REF:-}"
  wf_path="${wf_ref%%@*}"
  workflow_file="${wf_path##*/}"
fi
if [ -z "$workflow_file" ]; then
  workflow_file="security.yml"
fi

branch="${DEFAULT_BRANCH:-}"
if [ -z "$branch" ]; then
  if ! branch="$(gh api "repos/${GITHUB_REPOSITORY}" --jq '.default_branch' 2>"$dest/gh-api.err")" || [ -z "$branch" ]; then
    finish error "could not determine the default branch: $(head -n 1 "$dest/gh-api.err" 2>/dev/null)"
  fi
fi

if ! run_id="$(gh run list \
      --repo "$GITHUB_REPOSITORY" \
      --workflow "$workflow_file" \
      --branch "$branch" \
      --event schedule \
      --status success \
      --limit 1 \
      --json databaseId \
      --jq '.[0].databaseId // empty' 2>"$dest/gh-list.err")"; then
  finish error "could not list previous runs of ${workflow_file} (does the token have actions: read?): $(head -n 1 "$dest/gh-list.err" 2>/dev/null)"
fi

if [ -z "$run_id" ]; then
  finish missing "no previous successful scheduled run of ${workflow_file} on ${branch}"
fi

if ! gh run download "$run_id" --repo "$GITHUB_REPOSITORY" --pattern "${prefix}*" --dir "$dest/files" 2>"$dest/gh-download.err"; then
  if grep -qi 'no valid artifacts' "$dest/gh-download.err" 2>/dev/null; then
    finish missing "run ${run_id} has no artifact matching ${prefix}* (expired or not produced)"
  fi
  finish error "could not download artifacts of run ${run_id}: $(head -n 1 "$dest/gh-download.err" 2>/dev/null)"
fi

if [ -z "$(find "$dest/files" -type f -name '*.sarif' -print -quit)" ]; then
  finish missing "run ${run_id} artifact ${prefix}* contains no SARIF file"
fi

finish found "run ${run_id} (${workflow_file} on ${branch})"

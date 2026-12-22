#!/usr/bin/env bash
# Run Semgrep for one language profile and record the result.
#
# Usage: run-semgrep.sh <job> <output.sarif> <config>...
#   run in the root of the caller's checkout; <config> is a registry pack
#   (p/python), a URL or a path.
#
# Environment (set by the profile workflows, never expanded in `run:`):
#   MODE          fast | deep
#   EVENT_NAME    the caller's event
#   BASE_SHA      pull request base commit; empty for other events
#   PATHS_IGNORE  comma-separated paths/globs, passed as --exclude
#   CONFIG_EXTRA  one additional config; may be empty
#
# Findings do not fail the script. An error is recorded as a scan error by
# `results.py check`, so the remaining steps of the job still run.
set -euo pipefail

if [ "$#" -lt 3 ]; then
  echo "usage: run-semgrep.sh <job> <output.sarif> <config>..." >&2
  exit 2
fi
job="$1"
output="$2"
shift 2

results="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/results.py"
mkdir -p "$(dirname "$output")"

args=(--metrics=off --sarif --output "$output")
for config in "$@"; do
  args+=(--config "$config")
done
if [ -n "${CONFIG_EXTRA:-}" ]; then
  args+=(--config "$CONFIG_EXTRA")
fi
mapfile -t ignores < <(python3 "$results" paths "${PATHS_IGNORE:-}")
for item in "${ignores[@]}"; do
  args+=(--exclude "$item")
done
# Fast mode on a pull request: only findings that are new relative to the
# PR base are reported.
if [ "${MODE:-}" = "fast" ] && [ "${EVENT_NAME:-}" = "pull_request" ] && [ -n "${BASE_SHA:-}" ]; then
  args+=(--baseline-commit "$BASE_SHA")
fi

# Without --error, Semgrep exits 0 with or without findings; any other
# exit code is an error (it may still write a SARIF file).
rc=0
semgrep scan "${args[@]}" . || rc=$?
python3 "$results" check --job "$job" --tool semgrep --rc "$rc" --ok 0 --sarif "$output"

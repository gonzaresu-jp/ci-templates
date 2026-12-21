#!/usr/bin/env bash
# Regenerate the hash-locked requirement files in configs/locks/ from the
# top-level pins in configs/requirements.txt.
#
# Usage: scripts/maint/lock-python-tools.sh      (needs `uv` on PATH)
#
# One lock per tool, so each job installs only what it runs. The locks
# are "universal" (resolved for every platform/Python >= 3.12 with
# environment markers) and carry the hashes of every published file of
# each pinned version, so they install on the Ubuntu runners regardless
# of where this script was run. Commit the result together with the
# registry change; selftest (scripts/maint/check-tool-pins.py) verifies
# that both agree.
set -euo pipefail

root="$(git rev-parse --show-toplevel)"
registry="$root/configs/requirements.txt"
out_dir="$root/configs/locks"
mkdir -p "$out_dir"

command -v uv >/dev/null 2>&1 || { echo "uv is required (https://docs.astral.sh/uv/)" >&2; exit 1; }

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

grep -E '^[A-Za-z0-9_.-]+==[^[:space:]]+' "$registry" | while read -r pin; do
  name="${pin%%==*}"
  printf '%s\n' "$pin" > "$tmp/$name.in"
  uv pip compile "$tmp/$name.in" \
    --universal \
    --python-version 3.12 \
    --generate-hashes \
    --no-annotate \
    --custom-compile-command "scripts/maint/lock-python-tools.sh" \
    --quiet \
    --output-file "$out_dir/$name.txt"
  echo "locked $pin -> configs/locks/$name.txt"
done

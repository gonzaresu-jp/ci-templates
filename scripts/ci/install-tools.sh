#!/usr/bin/env bash
# Install pinned scanner tools with integrity checks.
#
# Usage: install-tools.sh <tool>...
#   binaries : gitleaks actionlint osv-scanner  (configs/tools/binaries.lock)
#   python   : semgrep zizmor ruff              (configs/locks/<tool>.txt)
#
# - Binaries are downloaded to a file and verified with `sha256sum -c`
#   against the digest in binaries.lock BEFORE anything is extracted or
#   executed. A mismatch fails the step (and therefore the job).
# - Python tools are installed from hash-locked requirement files with
#   `--require-hashes --only-binary=:all:`: every package, including
#   transitive dependencies, must match a recorded hash, and no source
#   distribution is ever built. Each tool gets its own virtual environment
#   (see lib/tool-venv.sh); if one cannot be created the step fails.
# - All commands go to $RUNNER_TEMP/ci-templates-bin, which is added to
#   GITHUB_PATH for later steps and to PATH for this one, and the
#   installed versions are printed.
set -euo pipefail

if [ "$#" -eq 0 ]; then
  echo "usage: install-tools.sh <tool>..." >&2
  exit 2
fi

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
lock="$root/configs/tools/binaries.lock"
dl_dir="${RUNNER_TEMP:-/tmp}/ci-templates-dl"
mkdir -p "$dl_dir"

# shellcheck source=scripts/ci/lib/tool-venv.sh
. "$root/scripts/ci/lib/tool-venv.sh"
bin_dir="$ct_bin_dir"
ct_add_path

install_binary() {
  local name="$1" line version sha member url file
  line="$(awk -v n="$name" '$1 == n { print; exit }' "$lock")"
  if [ -z "$line" ]; then
    echo "::error::$name is not listed in configs/tools/binaries.lock" >&2
    return 1
  fi
  read -r _ version sha member url <<< "$line"
  file="$dl_dir/${url##*/}"
  curl -fsSL --retry 3 -o "$file" "$url"
  if ! echo "$sha  $file" | sha256sum -c --quiet -; then
    echo "::error::SHA-256 mismatch for $name $version ($url); refusing to install" >&2
    return 1
  fi
  if [ "$member" = "-" ]; then
    install -m 0755 "$file" "$bin_dir/$name"
  else
    tar -xzf "$file" -C "$bin_dir" "$member"
    chmod 0755 "$bin_dir/$member"
  fi
  echo "installed $name $version (sha256 verified)"
}

install_python() {
  local name="$1" req="$root/configs/locks/$1.txt"
  if [ ! -f "$req" ]; then
    echo "::error::missing hash lock configs/locks/$name.txt" >&2
    return 1
  fi
  ct_new_venv "$name"
  ct_pip_install "$name" --quiet --require-hashes --only-binary=:all: -r "$req"
  ct_link_commands "$name"
  echo "installed $name from configs/locks/$name.txt (hashes verified)"
}

for tool in "$@"; do
  case "$tool" in
    gitleaks|actionlint|osv-scanner) install_binary "$tool" ;;
    semgrep|zizmor|ruff) install_python "$tool" ;;
    *) echo "::error::unknown tool '$tool'" >&2; exit 2 ;;
  esac
done

for tool in "$@"; do
  case "$tool" in
    gitleaks) gitleaks version ;;
    actionlint) actionlint -version | head -n 1 ;;
    osv-scanner) osv-scanner --version | head -n 1 ;;
    semgrep) semgrep --version ;;
    zizmor) zizmor --version ;;
    ruff) ruff --version ;;
  esac
done

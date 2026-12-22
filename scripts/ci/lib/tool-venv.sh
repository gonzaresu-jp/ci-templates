# shellcheck shell=bash
# Virtual environments for the Python scanner tools. Sourced by
# scripts/ci/install-tools.sh and actions/setup-semgrep; not executable.
#
# Why virtual environments: the runner's Python is managed by the
# distribution, which may refuse `pip install --user` (PEP 668). Packages
# in a virtual environment are independent of the system Python and need
# no --break-system-packages.
#
# Layout under $RUNNER_TEMP:
#   ci-templates-venv/<tool>/   one environment per tool, because every
#                               tool has its own lock and two locks may pin
#                               different versions of the same dependency
#   ci-templates-bin/           links to the tools' own commands; the only
#                               directory that goes on PATH
#
# The environments' bin directories are deliberately NOT put on PATH: they
# also contain python3 and pip and would replace the job's own for every
# later step. v1.0.x workflows run `python3 -m pip install --user ...`
# after setup-semgrep, which fails inside a virtual environment.

ct_bin_dir="${RUNNER_TEMP:-/tmp}/ci-templates-bin"
ct_venv_root="${RUNNER_TEMP:-/tmp}/ci-templates-venv"

# Put ct_bin_dir on PATH for this step and, via GITHUB_PATH, later steps.
ct_add_path() {
  mkdir -p "$ct_bin_dir"
  export PATH="$ct_bin_dir:$PATH"
  if [ -n "${GITHUB_PATH:-}" ]; then
    echo "$ct_bin_dir" >> "$GITHUB_PATH"
  fi
}

# ct_new_venv <tool>: create an empty environment.
#
# An existing one is wiped (--clear), not reused: pip does not verify the
# hashes of packages that are already installed, so only a fresh
# environment is known to match the lock. Calling twice for one tool costs
# a second install; environments of other tools are not touched.
ct_new_venv() {
  if ! python3 -m venv --clear "$ct_venv_root/$1"; then
    rm -rf "${ct_venv_root:?}/$1"
    echo "::error::could not create a Python virtual environment for $1 (is the python3-venv package installed?); there is no fallback to a system-wide or --user install" >&2
    return 1
  fi
}

# ct_pip_install <tool> <pip install arguments>...
ct_pip_install() {
  local tool="$1"
  shift
  "$ct_venv_root/$tool/bin/python" -m pip install --disable-pip-version-check "$@"
}

# ct_link_commands <tool>: expose the tool's own command in ct_bin_dir.
ct_link_commands() {
  local bin="$ct_venv_root/$1/bin"
  if [ ! -x "$bin/$1" ]; then
    echo "::error::$1 was installed but provides no '$1' command" >&2
    return 1
  fi
  ln -sfn "$bin/$1" "$ct_bin_dir/$1"
  # semgrep-core refers to semgrep's Python part by this second command
  if [ "$1" = "semgrep" ] && [ -x "$bin/pysemgrep" ]; then
    ln -sfn "$bin/pysemgrep" "$ct_bin_dir/pysemgrep"
  fi
}

#!/usr/bin/env bash
set -Eeuo pipefail

project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
toolchain_root="${project_root}/.local/toolchains"
source_root="${toolchain_root}/src"
python_version="2.7.18"
archive="${source_root}/Python-${python_version}.tgz"
source_dir="${source_root}/Python-${python_version}"
python2="${source_dir}/python.exe"

if [[ "$(id -u)" -eq 0 ]]; then
  sudo_cmd=()
elif command -v sudo >/dev/null 2>&1; then
  sudo_cmd=(sudo)
else
  echo "sudo is required to install Ubuntu build dependencies." >&2
  exit 2
fi

echo "[install] Installing Ubuntu/WSL build dependencies"
"${sudo_cmd[@]}" apt-get update
DEBIAN_FRONTEND=noninteractive "${sudo_cmd[@]}" apt-get install -y \
  build-essential ca-certificates curl git pkg-config \
  libbz2-dev libffi-dev libgdbm-dev liblzma-dev libncurses5-dev \
  libreadline-dev libsqlite3-dev libssl-dev libxml2-dev libgsl-dev \
  tk-dev uuid-dev zlib1g-dev

if [[ ! -x "${python2}" ]]; then
  echo "[install] Building the legacy Python ${python_version} required by ns-3.23 waf"
  mkdir -p "${source_root}"
  if [[ ! -f "${archive}" ]]; then
    curl --fail --location --retry 3 \
      "https://www.python.org/ftp/python/${python_version}/Python-${python_version}.tgz" \
      --output "${archive}"
  fi
  if [[ ! -d "${source_dir}" ]]; then
    tar -xzf "${archive}" -C "${source_root}"
  fi
  cd "${source_dir}"
  # Do not run `make install`: Python 2.7's install Makefile cannot safely
  # handle a Windows-mounted prefix containing spaces. waf only needs the
  # in-tree interpreter, which is fully usable and path-independent here.
  ./configure --with-ensurepip=no
  make -j"$(nproc 2>/dev/null || printf '2')"
else
  echo "[install] Reusing ${python2}"
fi

bash "${project_root}/scripts/build_simulator.sh"

check_dir="${project_root}/.install-test"
rm -rf -- "${check_dir}"
echo "[install] Running a six-second smoke test"
bash "${project_root}/scripts/run_simulation.sh" \
  --run-dir "${check_dir}" \
  --simTime=6 \
  --nPairs=2

[[ -s "${check_dir}/events.csv" ]] || { echo "Smoke test did not create events.csv" >&2; exit 3; }
[[ -s "${check_dir}/tt_compliance.csv" ]] || { echo "Smoke test did not create tt_compliance.csv" >&2; exit 3; }

echo "[install] Installation verified successfully"
echo "[install] Smoke-test log: ${check_dir}/smoke.log"


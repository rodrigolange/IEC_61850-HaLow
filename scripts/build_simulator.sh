#!/usr/bin/env bash
set -Eeuo pipefail

project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
simulator_dir="${project_root}/simulator"
local_python="${project_root}/.local/toolchains/src/Python-2.7.18/python.exe"
legacy_python="${project_root}/toolchains/src/Python-2.7.18/python.exe"

if [[ -x "${local_python}" ]]; then
  python2="${local_python}"
elif [[ -x "${legacy_python}" ]]; then
  python2="${legacy_python}"
elif command -v python2 >/dev/null 2>&1; then
  python2="$(command -v python2)"
else
  echo "Python 2.7 is missing. Run scripts/install_wsl.sh first." >&2
  exit 2
fi

if [[ ! -f "${simulator_dir}/waf" ]]; then
  echo "Simulator source is missing: ${simulator_dir}/waf" >&2
  exit 2
fi

jobs="${BUILD_JOBS:-$(nproc 2>/dev/null || printf '2')}"
cd "${simulator_dir}"

echo "[build] Configuring minimal Layer-2 ns-3 modules"
CXXFLAGS="-std=c++11 -Wno-error" "${python2}" ./waf configure \
  --disable-examples \
  --disable-tests \
  --disable-python \
  --enable-modules=core,network,mobility,propagation,stats,wifi

echo "[build] Compiling with ${jobs} job(s)"
JOBS="${jobs}" CXXFLAGS="-std=c++11 -Wno-error" "${python2}" ./waf build

binary="${simulator_dir}/build/scratch/iec61850-goose-edca"
if [[ ! -x "${binary}" ]]; then
  echo "Build completed without the expected executable: ${binary}" >&2
  exit 3
fi

echo "[build] Ready: ${binary}"


#!/usr/bin/env bash
set -u

project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
binary="${project_root}/simulator/build/scratch/iec61850-goose-edca"
python2="${project_root}/.local/toolchains/src/Python-2.7.18/python.exe"
status=0

check() {
  local label="$1"
  local path="$2"
  if [[ -e "${path}" ]]; then
    printf 'OK   %-20s %s\n' "${label}" "${path}"
  else
    printf 'MISS %-20s %s\n' "${label}" "${path}"
    status=1
  fi
}

check "simulator source" "${project_root}/simulator/waf"
check "scenario source" "${project_root}/simulator/scratch/iec61850-goose-edca.cc"
check "traffic model" "${project_root}/simulator/scratch/iec61850-traffic-model.h"
check "Python 2.7" "${python2}"
check "simulator binary" "${binary}"

if [[ -x "${binary}" ]]; then
  linked="$(LD_LIBRARY_PATH="${project_root}/simulator/build" ldd "${binary}" 2>/dev/null | grep 'libns3' || true)"
  if grep -q 'internet' <<<"${linked}"; then
    echo "FAIL linked ns-3 Internet module detected"
    status=1
  else
    echo "OK   Layer-2-only linkage (no ns-3 Internet module)"
  fi
fi

exit "${status}"


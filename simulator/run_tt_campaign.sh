#!/usr/bin/env bash
set -euo pipefail

# Reproducible all-HaLow, pure-EDCA/no-RAW TT campaign.
# Run from WSL after building scratch/iec61850-goose-edca.cc.

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
binary="${project_dir}/build/scratch/iec61850-goose-edca"
result_dir="${project_dir}/results/tt_campaign/final"
result_rel="results/tt_campaign/final"
max_jobs="${MAX_JOBS:-3}"
export LD_LIBRARY_PATH="${project_dir}/build${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"

if [[ ! -x "${binary}" ]]; then
  echo "Missing executable: ${binary}" >&2
  exit 1
fi

mkdir -p "${result_dir}"
cd "${project_dir}"

run_case() {
  local pairs="$1"
  local seed="$2"
  if ! "${binary}" \
    --simTime=650 \
    --nPairs="${pairs}" \
    --seed="${seed}" \
    --csvOut="${result_rel}/events_n${pairs}_s${seed}.csv" \
    --ttCsvOut="${result_rel}/tt_n${pairs}_s${seed}.csv" \
    > "${result_dir}/run_n${pairs}_s${seed}.log" 2>&1; then
    echo "failed nPairs=${pairs}, seed=${seed}" >&2
    return 1
  fi
  echo "completed nPairs=${pairs}, seed=${seed}"
}

export -f run_case
export binary result_dir result_rel

for pairs in 5 10 20 40; do
  for seed in 1 2 3; do
    printf '%s %s\n' "${pairs}" "${seed}"
  done
done | xargs -n2 -P "${max_jobs}" bash -c 'run_case "$1" "$2"' _

echo "Campaign results: ${result_dir}"

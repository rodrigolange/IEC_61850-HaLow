#!/usr/bin/env bash
set -Eeuo pipefail

project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
scenario_dir=""
runs=1

usage() {
  cat <<'EOF'
Usage: scripts/run_scenario.sh --scenario-dir PATH [--runs=N] [ns-3 options]

Runs the same configured scenario N times. Random seeds are assigned
automatically (1..N), recorded in results.csv, and are not user inputs.
EOF
}

common_args=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --scenario-dir) scenario_dir="${2:-}"; shift 2 ;;
    --scenario-dir=*) scenario_dir="${1#*=}"; shift ;;
    --runs=*) runs="${1#*=}"; shift ;;
    --help|-h) usage; exit 0 ;;
    --seed|--seed=*)
      echo "Random seeds are assigned automatically; do not pass --seed." >&2
      exit 2
      ;;
    *) common_args+=("$1"); shift ;;
  esac
done

[[ -n "${scenario_dir}" ]] || { echo "--scenario-dir is required" >&2; exit 2; }
[[ "${runs}" =~ ^[0-9]+$ ]] && (( runs > 0 && runs <= 10000 )) || {
  echo "--runs must be an integer from 1 through 10000" >&2
  exit 2
}
if [[ "${scenario_dir}" != /* ]]; then
  scenario_dir="${project_root}/${scenario_dir}"
fi
mkdir -p "${scenario_dir}"
scenario_dir="$(cd "${scenario_dir}" && pwd)"
log_file="${scenario_dir}/scenario.log"
exec > >(tee "${log_file}") 2>&1

stars='************************************************************************'
dashes='------------------------------------------------------------------------'
echo "${stars}"
echo "SCENARIO CAMPAIGN"
echo "Runs: ${runs}"
echo "Output: ${scenario_dir}"
echo "Automatic random seeds: 1 through ${runs}"
echo "${stars}"

for (( run_number=1; run_number<=runs; run_number++ )); do
  seed="${run_number}"
  printf -v run_label '%03d' "${run_number}"
  run_dir="${scenario_dir}/run_${run_label}"
  echo
  echo "${dashes}"
  echo "RUN ${run_number} OF ${runs} | RANDOM SEED ${seed}"
  echo "Output: ${run_dir}"
  echo "${dashes}"
  bash "${project_root}/scripts/run_simulation.sh" \
    --run-dir "${run_dir}" --seed="${seed}" "${common_args[@]}"
  echo "${dashes}"
  echo "COMPLETED RUN ${run_number} OF ${runs}"
  echo "${dashes}"
done

python3 "${project_root}/scripts/aggregate_results.py" \
  --campaign-dir "${scenario_dir}" --mode scenario
echo
echo "${stars}"
echo "SCENARIO CAMPAIGN COMPLETED | ${runs} RUNS"
echo "Excel-ready results: ${scenario_dir}/results.csv"
echo "Complete log: ${log_file}"
echo "${stars}"

#!/usr/bin/env bash
set -Eeuo pipefail

project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
sweep_dir=""
start_pairs=2
pair_step=2
max_pairs=100
tt_class="TT3"
runs=3
confirm_levels=2

usage() {
  cat <<'EOF'
Usage: scripts/run_capacity_campaign.sh --sweep-dir PATH [options] [ns-3 options]

Options:
  --start-pairs=N       Initial publisher/subscriber pair count (default: 2)
  --pair-step=N         Pair-count increment (default: 2)
  --max-pairs=N         Safety limit (default: 100)
  --tt-class=TT1..TT6  Cumulative transfer-time requirement (default: TT3)
  --runs=N              Repeated runs at every pair count (default: 3)
  --confirm-levels=N    Consecutive all-run zero levels required (default: 2)

Pair count and random seed are controlled internally. Seeds 1..N are recorded
for reproducibility but are not user inputs.
EOF
}

common_args=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --sweep-dir) sweep_dir="${2:-}"; shift 2 ;;
    --sweep-dir=*) sweep_dir="${1#*=}"; shift ;;
    --start-pairs=*) start_pairs="${1#*=}"; shift ;;
    --pair-step=*) pair_step="${1#*=}"; shift ;;
    --max-pairs=*) max_pairs="${1#*=}"; shift ;;
    --tt-class=*) tt_class="${1#*=}"; shift ;;
    --runs=*) runs="${1#*=}"; shift ;;
    --confirm-levels=*) confirm_levels="${1#*=}"; shift ;;
    --help|-h) usage; exit 0 ;;
    --nPairs=*|--seed=*|--seed)
      echo "Pair count and random seed are controlled by the capacity campaign" >&2
      exit 2
      ;;
    *) common_args+=("$1"); shift ;;
  esac
done

[[ -n "${sweep_dir}" ]] || { echo "--sweep-dir is required" >&2; exit 2; }
for value in "${start_pairs}" "${pair_step}" "${max_pairs}" "${runs}" "${confirm_levels}"; do
  [[ "${value}" =~ ^[0-9]+$ ]] && (( value > 0 )) || {
    echo "Capacity counts must be positive integers" >&2
    exit 2
  }
done
(( start_pairs <= max_pairs )) || { echo "start-pairs must not exceed max-pairs" >&2; exit 2; }
(( runs <= 10000 )) || { echo "runs must not exceed 10000" >&2; exit 2; }
[[ "${tt_class}" =~ ^TT[1-6]$ ]] || { echo "tt-class must be TT1 through TT6" >&2; exit 2; }

if [[ "${sweep_dir}" != /* ]]; then
  sweep_dir="${project_root}/${sweep_dir}"
fi
mkdir -p "${sweep_dir}"
sweep_dir="$(cd "${sweep_dir}" && pwd)"
summary_csv="${sweep_dir}/sweep_summary.csv"
levels_csv="${sweep_dir}/sweep_levels.csv"
result_file="${sweep_dir}/sweep_result.txt"
log_file="${sweep_dir}/sweep.log"

printf '%s\n' 'pair_count,total_ieds,run_number,random_seed,tt_class,event_total,event_compliant,event_compliance_percent,zero_compliance,run_directory' > "${summary_csv}"
printf '%s\n' 'pair_count,total_ieds,runs,event_total,event_compliant,event_compliance_percent,all_runs_zero,confirmed_zero_levels' > "${levels_csv}"
exec > >(tee "${log_file}") 2>&1

stars='************************************************************************'
dashes='------------------------------------------------------------------------'
echo "${stars}"
echo "CAPACITY SWEEP"
echo "Pair counts: ${start_pairs} through ${max_pairs}, step ${pair_step}"
echo "Runs per pair count: ${runs}"
echo "GOOSE requirement: ${tt_class}"
echo "Zero levels required for confirmation: ${confirm_levels}"
echo "Output: ${sweep_dir}"
echo "${stars}"

zero_streak=0
stop_reason="maximum_reached"
stop_pairs=""
for (( pairs=start_pairs; pairs<=max_pairs; pairs+=pair_step )); do
  level_total=0
  level_compliant=0
  all_runs_zero=1
  echo
  echo "${stars}"
  echo "CAPACITY TEST: ${pairs} PAIRS ($((pairs * 2)) TOTAL IEDS)"
  echo "RUNS AT THIS LEVEL: ${runs} | REQUIREMENT: ${tt_class}"
  echo "${stars}"
  for (( run_number=1; run_number<=runs; run_number++ )); do
    seed="${run_number}"
    printf -v run_label '%03d' "${run_number}"
    run_dir="${sweep_dir}/n${pairs}_run_${run_label}"
    echo
    echo "${dashes}"
    echo "RUN ${run_number} OF ${runs} | ${pairs} PAIRS | RANDOM SEED ${seed}"
    echo "Output: ${run_dir}"
    echo "${dashes}"
    bash "${project_root}/scripts/run_simulation.sh" \
      --run-dir "${run_dir}" --nPairs="${pairs}" --seed="${seed}" "${common_args[@]}"

    row="$(awk -F, -v wanted="${tt_class}" '$1 == wanted { print $4 "," $5 "," $6; exit }' "${run_dir}/tt_compliance.csv")"
    [[ -n "${row}" ]] || { echo "Selected TT class is missing from ${run_dir}/tt_compliance.csv" >&2; exit 3; }
    IFS=, read -r event_total event_compliant compliance_percent <<< "${row}"
    [[ "${event_total}" =~ ^[0-9]+$ && "${event_compliant}" =~ ^[0-9]+$ ]] || {
      echo "Invalid compliance counts in ${run_dir}/tt_compliance.csv" >&2
      exit 3
    }
    zero=0
    if (( event_total > 0 && event_compliant == 0 )); then
      zero=1
    else
      all_runs_zero=0
    fi
    level_total=$((level_total + event_total))
    level_compliant=$((level_compliant + event_compliant))
    printf '%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n' \
      "${pairs}" "$((pairs * 2))" "${run_number}" "${seed}" "${tt_class}" \
      "${event_total}" "${event_compliant}" "${compliance_percent}" "${zero}" \
      "$(basename "${run_dir}")" >> "${summary_csv}"
    echo "${dashes}"
    echo "COMPLETED RUN ${run_number} OF ${runs} | ${event_compliant}/${event_total} ${tt_class}-COMPLIANT (${compliance_percent}%)"
    echo "${dashes}"
  done

  level_percent="$(awk -v pass="${level_compliant}" -v total="${level_total}" 'BEGIN { printf "%.6f", total ? 100.0 * pass / total : 0 }')"
  if (( all_runs_zero )); then
    zero_streak=$((zero_streak + 1))
  else
    zero_streak=0
  fi
  printf '%s,%s,%s,%s,%s,%s,%s,%s\n' \
    "${pairs}" "$((pairs * 2))" "${runs}" "${level_total}" "${level_compliant}" \
    "${level_percent}" "${all_runs_zero}" "${zero_streak}" >> "${levels_csv}"
  echo
  echo "${stars}"
  echo "COMPLETED CAPACITY TEST: ${pairs} PAIRS"
  echo "${tt_class} COMPLIANCE: ${level_compliant}/${level_total} (${level_percent}%)"
  echo "ZERO-COMPLIANCE STREAK: ${zero_streak}/${confirm_levels}"
  echo "${stars}"

  if (( zero_streak >= confirm_levels )); then
    stop_reason="confirmed_zero"
    stop_pairs="${pairs}"
    break
  fi
done

{
  echo "stop_reason=${stop_reason}"
  echo "stop_pairs=${stop_pairs}"
  echo "tt_class=${tt_class}"
  echo "confirm_levels=${confirm_levels}"
  echo "runs_per_pair_count=${runs}"
} > "${result_file}"

python3 "${project_root}/scripts/aggregate_results.py" \
  --campaign-dir "${sweep_dir}" --mode capacity
echo
echo "${stars}"
if [[ "${stop_reason}" == "confirmed_zero" ]]; then
  echo "SWEEP COMPLETED: CONFIRMED ZERO ${tt_class} COMPLIANCE AT ${stop_pairs} PAIRS"
else
  echo "SWEEP COMPLETED: MAXIMUM PAIR COUNT REACHED WITHOUT CONFIRMED ZERO COMPLIANCE"
fi
echo "Excel-ready results: ${sweep_dir}/results.csv"
echo "Complete log: ${log_file}"
echo "${stars}"

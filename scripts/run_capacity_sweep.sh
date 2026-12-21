#!/usr/bin/env bash
set -Eeuo pipefail

project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
sweep_dir=""
start_pairs=2
pair_step=2
max_pairs=100
tt_class="TT3"
seeds=3
first_seed=1
confirm_levels=2

usage() {
  cat <<'EOF'
Usage: scripts/run_capacity_sweep.sh --sweep-dir PATH [sweep options] [ns-3 options]

Sweep options:
  --start-pairs=N       Initial publisher/subscriber pair count (default: 2)
  --pair-step=N         Pair-count increment (default: 2)
  --max-pairs=N         Safety limit (default: 100)
  --tt-class=TT1..TT6  Cumulative transfer-time requirement (default: TT3)
  --seeds=N             Consecutive seeds tested at each size (default: 3)
  --first-seed=N        First ns-3 seed (default: 1)
  --confirm-levels=N    Consecutive all-seed zero levels required (default: 2)

All remaining options are forwarded to run_simulation.sh. Do not pass nPairs or
seed: the sweep controls those values. A zero-compliance level is valid only
when every seed generated at least one event and none met the selected TT class.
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
    --seeds=*) seeds="${1#*=}"; shift ;;
    --first-seed=*) first_seed="${1#*=}"; shift ;;
    --confirm-levels=*) confirm_levels="${1#*=}"; shift ;;
    --help|-h) usage; exit 0 ;;
    --nPairs=*|--seed=*)
      echo "nPairs and seed are controlled by the sweep" >&2
      exit 2
      ;;
    *) common_args+=("$1"); shift ;;
  esac
done

[[ -n "${sweep_dir}" ]] || { echo "--sweep-dir is required" >&2; exit 2; }
for value in "${start_pairs}" "${pair_step}" "${max_pairs}" "${seeds}" "${first_seed}" "${confirm_levels}"; do
  [[ "${value}" =~ ^[0-9]+$ ]] || { echo "Sweep counts must be positive integers" >&2; exit 2; }
  (( value > 0 )) || { echo "Sweep counts must be positive integers" >&2; exit 2; }
done
(( start_pairs <= max_pairs )) || { echo "start-pairs must not exceed max-pairs" >&2; exit 2; }
(( first_seed + seeds - 1 <= 4294967295 )) || { echo "Seed range exceeds ns-3's limit" >&2; exit 2; }
[[ "${tt_class}" =~ ^TT[1-6]$ ]] || { echo "tt-class must be TT1 through TT6" >&2; exit 2; }

if [[ "${sweep_dir}" != /* ]]; then
  sweep_dir="${project_root}/${sweep_dir}"
fi
mkdir -p "${sweep_dir}"
sweep_dir="$(cd "${sweep_dir}" && pwd)"
summary_csv="${sweep_dir}/sweep_summary.csv"
levels_csv="${sweep_dir}/sweep_levels.csv"
result_file="${sweep_dir}/sweep_result.txt"

printf '%s\n' 'pair_count,total_ieds,seed,tt_class,event_total,event_compliant,event_compliance_percent,zero_compliance' > "${summary_csv}"
printf '%s\n' 'pair_count,total_ieds,seeds,event_total,event_compliant,event_compliance_percent,all_seeds_zero,confirmed_zero_levels' > "${levels_csv}"

echo "[sweep] Output directory: ${sweep_dir}"
echo "[sweep] Requirement: ${tt_class}; pairs ${start_pairs}..${max_pairs} step ${pair_step}; seeds ${seeds}"

zero_streak=0
stop_reason="maximum_reached"
stop_pairs=""
for (( pairs=start_pairs; pairs<=max_pairs; pairs+=pair_step )); do
  level_total=0
  level_compliant=0
  all_seeds_zero=1
  echo "[sweep] Testing ${pairs} pairs (${pairs} publishers + ${pairs} subscribers)"
  for (( offset=0; offset<seeds; offset++ )); do
    seed=$((first_seed + offset))
    run_dir="${sweep_dir}/n${pairs}_seed${seed}"
    bash "${project_root}/scripts/run_simulation.sh" \
      --run-dir "${run_dir}" --nPairs="${pairs}" --seed="${seed}" "${common_args[@]}"

    row="$(awk -F, -v wanted="${tt_class}" '$1 == wanted { print $4 "," $5 "," $6; exit }' "${run_dir}/tt_compliance.csv")"
    [[ -n "${row}" ]] || { echo "Selected TT class is missing from ${run_dir}/tt_compliance.csv" >&2; exit 3; }
    IFS=, read -r event_total event_compliant compliance_percent <<< "${row}"
    [[ "${event_total}" =~ ^[0-9]+$ && "${event_compliant}" =~ ^[0-9]+$ ]] || {
      echo "Invalid compliance counts in ${run_dir}/tt_compliance.csv" >&2; exit 3;
    }
    zero=0
    if (( event_total > 0 && event_compliant == 0 )); then
      zero=1
    else
      all_seeds_zero=0
    fi
    level_total=$((level_total + event_total))
    level_compliant=$((level_compliant + event_compliant))
    printf '%s,%s,%s,%s,%s,%s,%s,%s\n' \
      "${pairs}" "$((pairs * 2))" "${seed}" "${tt_class}" "${event_total}" \
      "${event_compliant}" "${compliance_percent}" "${zero}" >> "${summary_csv}"
  done

  level_percent="$(awk -v pass="${level_compliant}" -v total="${level_total}" 'BEGIN { printf "%.6f", total ? 100.0 * pass / total : 0 }')"
  if (( all_seeds_zero )); then
    zero_streak=$((zero_streak + 1))
  else
    zero_streak=0
  fi
  printf '%s,%s,%s,%s,%s,%s,%s,%s\n' \
    "${pairs}" "$((pairs * 2))" "${seeds}" "${level_total}" "${level_compliant}" \
    "${level_percent}" "${all_seeds_zero}" "${zero_streak}" >> "${levels_csv}"
  echo "[sweep] ${tt_class}: ${level_compliant}/${level_total} compliant (${level_percent}%), zero streak ${zero_streak}/${confirm_levels}"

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
} > "${result_file}"

if [[ "${stop_reason}" == "confirmed_zero" ]]; then
  echo "[sweep] Stopped at ${stop_pairs} pairs after ${confirm_levels} consecutive zero-compliance levels"
else
  echo "[sweep] Maximum pair count reached without confirmed zero compliance"
fi
echo "[sweep] Level summary: ${levels_csv}"

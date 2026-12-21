#!/usr/bin/env bash
set -Eeuo pipefail

project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
simulator_dir="${project_root}/simulator"
binary="${simulator_dir}/build/scratch/iec61850-goose-edca"
run_dir=""

usage() {
  cat <<'EOF'
Usage: scripts/run_simulation.sh --run-dir PATH [ns-3 options]

Example:
  scripts/run_simulation.sh --run-dir runs/baseline \
    --simTime=650 --nPairs=10 --rho=100 --seed=1

The script creates events.csv, tt_compliance.csv, stream_metrics.csv, and run.log in PATH.
EOF
}

args=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --run-dir)
      [[ $# -ge 2 ]] || { echo "--run-dir requires a path" >&2; exit 2; }
      run_dir="$2"
      shift 2
      ;;
    --run-dir=*)
      run_dir="${1#*=}"
      shift
      ;;
    --help|-h)
      usage
      exit 0
      ;;
    *)
      args+=("$1")
      shift
      ;;
  esac
done

if [[ -z "${run_dir}" ]]; then
  echo "--run-dir is required" >&2
  usage >&2
  exit 2
fi

if [[ "${run_dir}" != /* ]]; then
  run_dir="${project_root}/${run_dir}"
fi
mkdir -p "${run_dir}"
run_dir="$(cd "${run_dir}" && pwd)"

if [[ ! -x "${binary}" ]]; then
  echo "[run] Simulator is not built; building it now"
  bash "${project_root}/scripts/build_simulator.sh"
fi

events_csv="${run_dir}/events.csv"
tt_csv="${run_dir}/tt_compliance.csv"
stream_csv="${run_dir}/stream_metrics.csv"
log_file="${run_dir}/run.log"

# ns-3.23's legacy CommandLine implementation truncates option values at a
# whitespace character even when the shell passes the value as one argv item.
# Windows repositories commonly live below paths such as "OneDrive/My Work".
# Write the simulator CSVs to a private, whitespace-free Linux temporary
# directory, validate them, and then move them into the requested run folder.
tmp_dir="$(mktemp -d /tmp/halow-goose-run.XXXXXX)"
tmp_events_csv="${tmp_dir}/events.csv"
tmp_tt_csv="${tmp_dir}/tt_compliance.csv"
tmp_stream_csv="${tmp_dir}/stream_metrics.csv"
cleanup() {
  rm -rf -- "${tmp_dir}"
}
trap cleanup EXIT

echo "[run] Output directory: ${run_dir}"
echo "[run] Starting simulation"
cd "${simulator_dir}"
set +e
LD_LIBRARY_PATH="${simulator_dir}/build${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}" \
  "${binary}" "${args[@]}" \
  --csvOut="${tmp_events_csv}" \
  --ttCsvOut="${tmp_tt_csv}" \
  --streamCsvOut="${tmp_stream_csv}" 2>&1 | tee "${log_file}"
status=${PIPESTATUS[0]}
set -e

if [[ ${status} -ne 0 ]]; then
  echo "[run] Simulation failed with exit code ${status}" >&2
  exit "${status}"
fi

if [[ ! -s "${tmp_events_csv}" || ! -s "${tmp_tt_csv}" || ! -s "${tmp_stream_csv}" ]]; then
  echo "[run] Simulation returned success but did not produce all three CSV files" >&2
  exit 3
fi

mv -f -- "${tmp_events_csv}" "${events_csv}"
mv -f -- "${tmp_tt_csv}" "${tt_csv}"
mv -f -- "${tmp_stream_csv}" "${stream_csv}"
echo "[run] Completed successfully"
echo "[run] Events: ${events_csv}"
echo "[run] TT compliance: ${tt_csv}"
echo "[run] Stream metrics: ${stream_csv}"


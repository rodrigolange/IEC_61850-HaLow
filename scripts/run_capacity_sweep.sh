#!/usr/bin/env bash
set -Eeuo pipefail

# Backward-compatible entry point. New code should call
# run_capacity_campaign.sh and specify repetitions with --runs.
project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
translated=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --seeds=*)
      translated+=("--runs=${1#*=}")
      shift
      ;;
    --seeds)
      translated+=("--runs=${2:-}")
      shift 2
      ;;
    --first-seed=*)
      echo "[compatibility] --first-seed is no longer a user setting and was ignored." >&2
      shift
      ;;
    --first-seed)
      echo "[compatibility] --first-seed is no longer a user setting and was ignored." >&2
      shift 2
      ;;
    *)
      translated+=("$1")
      shift
      ;;
  esac
done

exec bash "${project_root}/scripts/run_capacity_campaign.sh" "${translated[@]}"

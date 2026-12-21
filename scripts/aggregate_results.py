#!/usr/bin/env python3
"""Create Excel-friendly campaign CSVs from completed ns-3 runs."""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable


EVENT_COLUMNS = [
    "pair_id", "st_num", "event_type", "event_start_ns", "delivered",
    "recovered_via_retransmission", "first_sq_num", "first_tx_time_ns",
    "network_rx_time_ns", "rx_time_ns", "latency_ns", "latency_ms",
    "mac_network_latency_ns", "publisher_processing_latency_ns",
    "retransmission_wait_ns", "subscriber_processing_latency_ns",
    "tt6_pass", "tt5_pass", "tt4_pass", "tt3_pass", "tt2_pass",
    "tt1_pass", "tt0_late_delivered",
]
TT_COLUMNS = [
    "tt_class", "deadline_ms", "application", "event_total",
    "event_compliant", "event_compliance_percent", "publisher_ieds_tested",
    "publisher_ieds_compliant", "ied_compliance_percent",
]
STREAM_COLUMNS = [
    "message_type", "flow_id", "tid", "frame_size_bytes", "period_ms",
    "frames_sent", "frames_received", "delivery_percent", "min_latency_us",
    "avg_latency_us", "max_latency_us", "max_latency_ms", "tt6_compliant",
]
TT_CLASSES = ("TT6", "TT5", "TT4", "TT3", "TT2", "TT1", "TT0")
STREAM_TYPES = ("GOOSE", "SV", "PTP")


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def number(value: str | None, default: float = 0.0) -> float:
    try:
        return float(value) if value not in (None, "") else default
    except ValueError:
        return default


def integer(value: str | None) -> int:
    return int(number(value))


def clean_value(value: Any) -> str | int | float:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    return value


def flatten_config(data: dict[str, Any], prefix: str = "configuration") -> dict[str, Any]:
    flattened: dict[str, Any] = {}
    for key, value in data.items():
        column = f"{prefix}_{key}"
        if isinstance(value, dict):
            flattened.update(flatten_config(value, column))
        elif isinstance(value, list):
            flattened[column] = json.dumps(value, separators=(",", ":"))
        else:
            flattened[column] = clean_value(value)
    return flattened


def write_csv(path: Path, fieldnames: list[str], rows: Iterable[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def discover_runs(campaign_dir: Path, mode: str) -> list[dict[str, Any]]:
    pattern = re.compile(r"run_(\d+)$") if mode == "scenario" else re.compile(r"n(\d+)_run_(\d+)$")
    legacy_capacity_pattern = re.compile(r"n(\d+)_seed(\d+)$")
    runs: list[dict[str, Any]] = []
    for path in sorted(campaign_dir.iterdir()):
        if not path.is_dir():
            continue
        match = pattern.fullmatch(path.name)
        legacy_match = legacy_capacity_pattern.fullmatch(path.name) if mode == "capacity" else None
        if not match and legacy_match:
            match = legacy_match
        if not match:
            continue
        if mode == "scenario":
            run_number = int(match.group(1))
            pair_count = 0
        else:
            pair_count = int(match.group(1))
            run_number = int(match.group(2))
        if not (path / "events.csv").exists():
            continue
        runs.append({
            "path": path,
            "run_number": run_number,
            "random_seed": run_number,
            "pair_count": pair_count,
        })
    return runs


def load_configuration(campaign_dir: Path, mode: str) -> dict[str, Any]:
    name = "scenario_configuration.json" if mode == "scenario" else "sweep_configuration.json"
    path = campaign_dir / name
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as stream:
        loaded = json.load(stream)
    if mode == "capacity" and isinstance(loaded.get("fixedParameters"), dict):
        fixed = dict(loaded["fixedParameters"])
        fixed["capacitySweep"] = loaded.get("sweep", {})
        return fixed
    return loaded


def nearest_percentile(values: list[float], percentile: float) -> float | str:
    if not values:
        return ""
    ordered = sorted(values)
    index = max(0, math.ceil(percentile * len(ordered)) - 1)
    return ordered[index]


def run_summary(
    metadata: dict[str, Any], config: dict[str, Any], events: list[dict[str, str]],
    tt_rows: list[dict[str, str]], streams: list[dict[str, str]],
) -> dict[str, Any]:
    delivered = [row for row in events if row.get("delivered") == "1"]
    latencies = [number(row.get("latency_ms")) for row in delivered if row.get("latency_ms")]
    recovered = sum(row.get("recovered_via_retransmission") == "1" for row in delivered)
    summary: dict[str, Any] = dict(metadata)
    summary.update(config)
    summary.update({
        "events_total": len(events),
        "events_delivered": len(delivered),
        "events_undelivered": len(events) - len(delivered),
        "event_reliability_percent": 100.0 * len(delivered) / len(events) if events else 0.0,
        "events_recovered_by_retransmission": recovered,
        "event_latency_min_ms": min(latencies) if latencies else "",
        "event_latency_mean_ms": statistics.fmean(latencies) if latencies else "",
        "event_latency_median_ms": statistics.median(latencies) if latencies else "",
        "event_latency_p95_ms": nearest_percentile(latencies, 0.95),
        "event_latency_max_ms": max(latencies) if latencies else "",
        "event_latency_population_stddev_ms": statistics.pstdev(latencies) if latencies else "",
    })
    tt_by_class = {row.get("tt_class", "").upper(): row for row in tt_rows}
    for tt_class in TT_CLASSES:
        row = tt_by_class.get(tt_class, {})
        prefix = tt_class.lower()
        summary[f"{prefix}_event_total"] = row.get("event_total", "")
        summary[f"{prefix}_event_compliant"] = row.get("event_compliant", "")
        summary[f"{prefix}_event_compliance_percent"] = row.get("event_compliance_percent", "")
        summary[f"{prefix}_publisher_ieds_tested"] = row.get("publisher_ieds_tested", "")
        summary[f"{prefix}_publisher_ieds_compliant"] = row.get("publisher_ieds_compliant", "")
        summary[f"{prefix}_ied_compliance_percent"] = row.get("ied_compliance_percent", "")
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in streams:
        grouped[row.get("message_type", "").upper()].append(row)
    for message_type in STREAM_TYPES:
        rows = grouped.get(message_type, [])
        sent = sum(integer(row.get("frames_sent")) for row in rows)
        received = sum(integer(row.get("frames_received")) for row in rows)
        maxima = [number(row.get("max_latency_ms")) for row in rows if row.get("max_latency_ms")]
        prefix = message_type.lower()
        summary[f"{prefix}_flow_count"] = len(rows)
        summary[f"{prefix}_frames_sent"] = sent
        summary[f"{prefix}_frames_received"] = received
        summary[f"{prefix}_frame_delivery_percent"] = 100.0 * received / sent if sent else 0.0
        summary[f"{prefix}_maximum_latency_ms"] = max(maxima) if maxima else ""
        summary[f"{prefix}_all_flows_tt6_compliant"] = (
            1 if rows and all(row.get("tt6_compliant") == "1" for row in rows) else 0
        )
    return summary


def aggregate_tt(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for tt_class in TT_CLASSES:
        selected = [row for row in rows if row.get("tt_class") == tt_class]
        if not selected:
            continue
        total = sum(integer(row.get("event_total")) for row in selected)
        compliant = sum(integer(row.get("event_compliant")) for row in selected)
        tested = sum(integer(row.get("publisher_ieds_tested")) for row in selected)
        compliant_ieds = sum(integer(row.get("publisher_ieds_compliant")) for row in selected)
        result.append({
            "tt_class": tt_class,
            "deadline_ms": selected[0].get("deadline_ms", ""),
            "application": selected[0].get("application", ""),
            "event_total": total,
            "event_compliant": compliant,
            "event_compliance_percent": 100.0 * compliant / total if total else 0.0,
            "publisher_ieds_tested": tested if tested else "",
            "publisher_ieds_compliant": compliant_ieds if tested else "",
            "ied_compliance_percent": 100.0 * compliant_ieds / tested if tested else "",
        })
    return result


def aggregate_streams(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        key = tuple(str(row.get(column, "")) for column in STREAM_COLUMNS[:5])
        groups[key].append(row)
    result: list[dict[str, Any]] = []
    for key, selected in sorted(groups.items()):
        sent = sum(integer(row.get("frames_sent")) for row in selected)
        received = sum(integer(row.get("frames_received")) for row in selected)
        minimums = [number(row.get("min_latency_us")) for row in selected if row.get("min_latency_us")]
        maximums = [number(row.get("max_latency_us")) for row in selected if row.get("max_latency_us")]
        weighted_sum = sum(
            number(row.get("avg_latency_us")) * integer(row.get("frames_received"))
            for row in selected
        )
        result.append({
            "message_type": key[0], "flow_id": key[1], "tid": key[2],
            "frame_size_bytes": key[3], "period_ms": key[4],
            "frames_sent": sent, "frames_received": received,
            "delivery_percent": 100.0 * received / sent if sent else 0.0,
            "min_latency_us": min(minimums) if minimums else "",
            "avg_latency_us": weighted_sum / received if received else "",
            "max_latency_us": max(maximums) if maximums else "",
            "max_latency_ms": max(maximums) / 1000.0 if maximums else "",
            "tt6_compliant": 1 if selected and all(row.get("tt6_compliant") == "1" for row in selected) else 0,
        })
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--campaign-dir", required=True, type=Path)
    parser.add_argument("--mode", required=True, choices=("scenario", "capacity"))
    args = parser.parse_args()
    campaign_dir = args.campaign_dir.resolve()
    base_config = load_configuration(campaign_dir, args.mode)
    runs = discover_runs(campaign_dir, args.mode)
    if not runs:
        raise SystemExit(f"No completed runs found in {campaign_dir}")

    summary_rows: list[dict[str, Any]] = []
    all_events: list[dict[str, Any]] = []
    all_tt: list[dict[str, Any]] = []
    all_streams: list[dict[str, Any]] = []
    all_config_columns: set[str] = set()
    metadata_columns = [
        "campaign_type", "run_number", "random_seed", "run_directory",
        "pair_count", "total_ieds",
    ]
    for run in runs:
        config_data = dict(base_config)
        if args.mode == "capacity":
            config_data["nPairs"] = run["pair_count"]
        pair_count = int(config_data.get("nPairs", run["pair_count"]) or 0)
        config_data.pop("seed", None)
        config = flatten_config(config_data)
        all_config_columns.update(config)
        metadata = {
            "campaign_type": args.mode,
            "run_number": run["run_number"],
            "random_seed": run["random_seed"],
            "run_directory": run["path"].name,
            "pair_count": pair_count,
            "total_ieds": pair_count * 2,
        }
        events = read_csv(run["path"] / "events.csv")
        tt_rows = read_csv(run["path"] / "tt_compliance.csv")
        streams = read_csv(run["path"] / "stream_metrics.csv")
        summary_rows.append(run_summary(metadata, config, events, tt_rows, streams))
        for source, target in ((events, all_events), (tt_rows, all_tt), (streams, all_streams)):
            for row in source:
                target.append({**metadata, **config, **row})

    config_columns = sorted(all_config_columns)
    detail_prefix = metadata_columns + config_columns
    summary_extra: list[str] = []
    seen = set(detail_prefix)
    for row in summary_rows:
        for key in row:
            if key not in seen:
                seen.add(key)
                summary_extra.append(key)
    write_csv(campaign_dir / "results.csv", detail_prefix + summary_extra, summary_rows)
    write_csv(campaign_dir / "events.csv", detail_prefix + EVENT_COLUMNS, all_events)
    write_csv(campaign_dir / "tt_compliance_runs.csv", detail_prefix + TT_COLUMNS, all_tt)
    write_csv(campaign_dir / "stream_metrics_runs.csv", detail_prefix + STREAM_COLUMNS, all_streams)
    write_csv(campaign_dir / "tt_compliance.csv", TT_COLUMNS, aggregate_tt(all_tt))
    write_csv(campaign_dir / "stream_metrics.csv", STREAM_COLUMNS, aggregate_streams(all_streams))
    print(f"[export] Excel-ready run summary: {campaign_dir / 'results.csv'}")
    print(f"[export] Combined event details: {campaign_dir / 'events.csv'}")
    print(f"[export] Per-run TT details: {campaign_dir / 'tt_compliance_runs.csv'}")
    print(f"[export] Per-run stream details: {campaign_dir / 'stream_metrics_runs.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

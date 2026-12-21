# Simulator GUI

`halow_goose_gui.py` is the Windows control panel for configuring, installing,
running, and inspecting the HaLow GOOSE simulation.

From the repository root, start it with:

```powershell
.\launch_gui.ps1
```

The launcher uses the repository-local `.venv`. If that environment is absent,
it installs the packages listed in `requirements.txt` automatically.

Simulation duration is entered in hours. The GUI records both the entered
`simHours` value and its converted ns-3 `simTime` value in each campaign's
configuration. Users choose the number of repeated runs; ns-3 random seeds are
assigned automatically and recorded only as result metadata.

The Configure tab includes mandatory GOOSE parameters, IEC-named MinTime and
MaxTime controls, an exact simultaneous-event publisher count, an optional
physical-event switch, optional periodic SV traffic (pair count, size, rate and
TID), and optional PTP background traffic (size, period and TID). A simultaneous
count of zero disables coincident events. The **Paper T1-1** preset provides the
paper-inspired wireless workload without Ethernet or VLANs.
The general defaults use the ABB SSC600 values of 4 ms MinTime and 10,000 ms
MaxTime; the paper preset retains its scenario-specific 2 ms and 31 ms values.
Completed campaigns include Excel-ready CSVs with configuration, reliability,
latency, TT compliance, and per-flow response-time information.

The campaign root contains `results.csv` (one comprehensive row per run),
combined `events.csv`, detailed `tt_compliance_runs.csv` and
`stream_metrics_runs.csv`, pooled GUI summaries, and a complete campaign log.
The original CSVs and `run.log` remain available in each numbered run folder.

`Configure` remains the fixed-pair workflow. `Capacity Sweep` is a separate tab
that increases the IED-pair count until the selected TT class has zero compliant
messages across every requested run for the configured number of consecutive
loads. It reuses the non-pair simulation parameters from `Configure`.

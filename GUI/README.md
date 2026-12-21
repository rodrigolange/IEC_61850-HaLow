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
`simHours` value and its converted ns-3 `simTime` value in each run's
`configuration.json`.

The Configure tab includes mandatory GOOSE parameters, an optional physical
event switch, optional periodic SV traffic (pair count, size, rate and TID), and
optional PTP background traffic (size, period and TID). The **Paper T1-1**
preset provides the paper-inspired wireless workload without Ethernet or VLANs.
Completed runs include `stream_metrics.csv` with per-flow response times.

`Configure` remains the fixed-pair workflow. `Capacity Sweep` is a separate tab
that increases the IED-pair count until the selected TT class has zero compliant
messages across every requested seed for the configured number of consecutive
loads. It reuses the non-pair simulation parameters from `Configure`.

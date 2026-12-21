# HaLow GOOSE Simulator

A reproducible IEEE 802.11ah/ns-3 environment for studying IEC 61850 GOOSE
latency and reliability over a **HaLow-only, pure-EDCA network**.
The repository includes the complete patched simulator source, experiment,
reference results, installation scripts, and a Windows control panel for
non-specialist users.

## Project description

This project measures whether protection and automation messages exchanged by
substation Intelligent Electronic Devices (IEDs) can meet IEC 61850 transfer-
time requirements when the communication medium is exclusively IEEE 802.11ah.
One HaLow access point forwards traffic between paired publisher and subscriber
stations. There are no wired links, conventional Wi-Fi radios, IP addresses,
UDP sockets, or TCP connections in the simulated data path.

The principal outputs are first-valid-copy event latency, eventual delivery
reliability, recovery by GOOSE retransmission, cumulative compliance with IEC
61850 TT1--TT6 deadlines, and per-flow frame response times. Optional periodic
Sampled Values (SV) and PTP streams support wireless adaptations of the T1-1
process-bus workloads while keeping every data hop on HaLow.

## Definitions

- **IED:** an Intelligent Electronic Device that publishes or subscribes to
  substation automation data. Each configured pair contains one sensor-side
  publisher and one actuator-side subscriber.
- **GOOSE:** Generic Object Oriented Substation Event messaging. A state change
  increments `stNum`; repeated copies of that state increment `sqNum`.
- **TAL:** Time Allowed to Live. A subscriber treats a publication state as
  stale if a valid refresh does not arrive within this announced interval.
- **MinTime / T1:** configured minimum interval before the first event
  retransmission. The simulator doubles subsequent burst intervals.
- **MaxTime / T0:** configured maximum publication interval and stable-state
  GOOSE heartbeat period.
- **SV:** Sampled Values traffic is modeled as a configurable periodic Layer-2
  publisher/subscriber stream. The T1-1 preset uses 140-byte MSDUs at 4800
  frames/s per publisher.
- **PTP:** optional periodic synchronization background load. It is a traffic
  model for contention studies, not a complete clock-synchronization model.
- **IEEE 802.11ah / Wi-Fi HaLow:** a sub-GHz wireless LAN technology intended
  for longer range and larger station populations than higher-frequency WLANs.
  This model uses 868 MHz and a 2 MHz channel.
- **EDCA:** Enhanced Distributed Channel Access. All GOOSE frames use QoS TID 6
  and the voice access category (`AC_VO`).
- **RAW:** Restricted Access Window. RAW is deliberately disabled in every
  baseline experiment; all stations contend through EDCA at all times.
- **First-valid-copy latency:** elapsed time from physical event onset to the
  first valid copy accepted by the paired subscriber. If the original frame is
  lost, this includes the wait for a surviving retransmission.
- **Event compliance:** percentage of generated physical events delivered no
  later than a TT deadline. An undelivered event fails every TT1--TT6 class.
- **IED compliance:** a publisher passes a TT class only when every measured
  event from that publisher meets that class's deadline.
- **TT classes:** cumulative IEC 61850 transfer-time limits used by this study:
  TT6 3 ms, TT5 10 ms, TT4 20 ms, TT3 100 ms, TT2 500 ms, and TT1 1000 ms.
  TT0 is retained only as a descriptive bin for deliveries later than 1 s.

## Simulated scenario

The default GUI configuration uses one central AP, 10 publisher IEDs, and 10
subscriber IEDs distributed within a 100 m radius. After a five-second
association warm-up, publishers use the ABB SSC600 timing profile: 4 ms
MinTime and 10,000 ms MaxTime/steady-state heartbeat. These documented device
values replace synthetic timing defaults while remaining editable in the GUI
([ABB SSC600 Engineering Manual](https://library.e.abb.com/public/93a21ceb03aa4a18bc8d7f55b89ff01b/SSC600_eng_758920_ENh.pdf#page=115)).
Independent state changes occur at uniformly distributed intervals between
five and ten minutes. Additional coincident bursts trigger the GUI-selected
number of publishers at exactly the same simulation time; setting it to zero
disables coincident events.

Every event starts an immediate primary GOOSE publication followed by the
configured exponential retransmission curve. The AP forwards each frame over a
second HaLow hop to the subscriber. The GUI accepts simulation duration in
hours, while the run configuration also records the converted ns-3 duration in
seconds for reproducibility.

The **Paper T1-1** preset instead configures three mandatory GOOSE flows with
160-byte MSDUs and 31 ms heartbeats, disables random physical events, and
enables one SV flow with 140-byte MSDUs at 4800 frames/s. PTP remains optional.
All periodic publishers release their first frame at the same post-association
instant. This is a wireless workload inspired by the paper; it deliberately
does not reproduce Ethernet switches, VLANs, Ethernet IFG, or 802.1Q queues.

## Scope and interpretation

The model is intended for latency, contention, retransmission, scalability,
and transfer-time studies. Its compact state header carries the fields needed
by the GOOSE state machine, while measurement timestamps travel in zero-airtime
ns-3 tags so instrumentation does not change the transmitted frame size.

It is not a BER-encoded, wire-compatible IEC 61850-8-1 implementation. Directly
mapping GOOSE protocol value `0x88B8` onto HaLow is an experimental research
mapping because IEC 61850-8-1 defines an Ethernet SCSM. Consequently, results
support performance analysis of this mapping but must not be presented as
proof of IEC 61850-8-1 interoperability or product conformance.

## What the model does

- Uses IEEE 802.11ah on both sensor-to-AP and AP-to-actuator hops.
- Uses 868 MHz, 2 MHz, fixed MCS 8 data and 650 kbit/s control modes.
- Uses EDCA/AC_VO with TID 6, zero RAW assignments, no TIM sleep, and no cable,
  conventional WLAN, IP, UDP, or TCP network.
- Models GOOSE state changes, `stNum`/`sqNum`, TAL, heartbeat publication,
  exponential retransmission, coincident events, duplicate/out-of-order
  rejection, and first-valid-copy delivery.
- Separates publisher processing, retransmission wait, HaLow network delay,
  subscriber processing, and total event transfer time.
- Reports event and publisher-IED compliance for TT6 through TT1.
- Generates configurable periodic SV and optional PTP traffic over the same
  HaLow BSS and reports sent/received counts plus minimum, average, and maximum
  per-flow response times.

See [`docs/AUDIT_80211AH_IEC61850_GOOSE.md`](docs/AUDIT_80211AH_IEC61850_GOOSE.md)
for the detailed protocol and implementation audit.

## Fastest Linux Installation

On Ubuntu or Debian, open a terminal and run:

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-tk
git clone https://github.com/rodrigolange/IEC_61850-HaLow.git
cd IEC_61850-HaLow
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r GUI/requirements.txt
bash scripts/install_wsl.sh
.venv/bin/python GUI/halow_goose_gui.py
```

Despite its historical name, `install_wsl.sh` is also the native Linux
installer. It installs the remaining build dependencies, builds the local
Python 2.7.18 toolchain required by the legacy ns-3.23 waf scripts, compiles
the simulator, and runs a smoke test. Later, start the application with the
last command only. Use `bash scripts/check_installation.sh` whenever you want
to verify the simulator independently.

## Fastest Windows installation

Prerequisites:

1. Windows 10/11 with WSL2 and an Ubuntu distribution.
2. Python 3.11 or newer from [python.org](https://www.python.org/downloads/),
   with **Add Python to PATH** enabled.

If WSL2 is not installed, run this once in Administrator PowerShell and restart
when Windows requests it:

```powershell
wsl --install -d Ubuntu
```

After cloning or downloading the repository, open PowerShell in its root and
run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\install.ps1
.\launch_gui.ps1
```

The installer creates an isolated `.venv`, installs the two GUI packages,
installs Ubuntu build dependencies, builds an in-tree repository-local Python 2.7.18
for the legacy ns-3.23 waf scripts, compiles the simulator, and performs a
smoke test. Nothing is installed into the repository's Git history.

For later use, double-click **Launch GUI.bat** or run `./launch_gui.ps1`.
The application always includes a visible **Exit** button.

## Using the GUI

1. Choose a preset or edit the topology, GOOSE, SV, and PTP fields in **Configure**.
   Set **Runs per scenario** to repeat the same configuration independently.
   Simulation duration is entered as hours and converted to seconds for ns-3.
2. To find a scalability boundary, open **Capacity Sweep**. Choose the starting
   pair count, increment, maximum, TT requirement, runs per pair count, and required
   consecutive zero-compliance loads. The sweep reuses the duration, radio,
   packet, and processing parameters from **Configure** while varying pair count.
   Random seeds are assigned internally and retained in the exported results;
   they are not GUI inputs.
3. Select **Check installation**. If anything is missing, select
   **Install / Repair**.
   **Manual installation** shows copyable step-by-step commands inside the GUI.
4. Select **Run simulation** or **Run capacity sweep**. Build and simulator
   output is streamed into **Run & Logs**.
5. When a fixed run completes, **Results** shows delivery statistics, the maximum
   and per-event latency plot, TT-class compliance, and the publisher-IED table.
   A completed sweep returns to **Capacity Sweep** and shows the selected TT
   compliance curve, tested loads, and confirmed zero boundary.
6. Use **Open folder** to access the configuration, logs, and CSV files.

Every fixed scenario is stored under `runs/<timestamp>_n<pairs>_runs<count>/`.
Its CSV files use UTF-8 with an Excel-compatible byte-order mark and include:

- `results.csv` — one comprehensive row per run, including the complete
  configuration, automatic random seed, event totals, reliability, latency
  statistics, TT1–TT6/TT0 results, and GOOSE/SV/PTP frame statistics;
- `events.csv` — every physical event from every run, with run and configuration
  columns repeated so the file can be filtered directly in Excel;
- `tt_compliance_runs.csv` and `stream_metrics_runs.csv` — per-run TT and
  per-flow detail;
- `tt_compliance.csv` and `stream_metrics.csv` — pooled campaign summaries used
  when the GUI reloads the campaign;
- `scenario_configuration.json` — exact GUI inputs;
- `scenario.log` — the full campaign console log with clearly separated runs;
- `run_001/`, `run_002/`, and so on — original simulator CSVs and `run.log` for
  each individual run.

A capacity sweep is stored under `runs/<timestamp>_sweep_<tt>/`. It contains
`sweep_configuration.json`, `results.csv`, the combined detailed CSVs,
`sweep_summary.csv` (one row per run), `sweep_levels.csv` (pooled rows per pair
count), `sweep_result.txt`, `sweep.log`, and a subfolder for every individual
run. A load is considered zero-compliance only when every run generated at
least one event and no message met the selected TT deadline. The sweep stops
after the configured number of consecutive such loads or at the maximum pair
count.

## Command-line use

The same workflow works without the GUI:

```powershell
$Repo = (Get-Location).Path
wsl --cd $Repo bash ./scripts/check_installation.sh
wsl --cd $Repo bash ./scripts/run_scenario.sh `
  --scenario-dir runs/example --runs=5 `
  --simTime=650 --nPairs=10 --gooseSize=200 `
  --T0=10000 --T1=4 --BeaconInterval=102400 `
  --rho=100 `
  --publisherProcessingMs=0 --subscriberProcessingMs=0 `
  --enableGooseEvents=true --eventMin=300 --eventMax=600 --coincidentIeds=2 `
  --enableSv=false --nSvPairs=1 --svSize=140 --svRate=4800 --svTid=7 `
  --enablePtp=false --ptpSize=255 --ptpPeriod=1000 --ptpTid=3
```

From an Ubuntu/WSL shell, omit the `wsl --cd $Repo bash` prefix:

```bash
bash scripts/run_scenario.sh --scenario-dir runs/example --runs=5 \
  --simTime=650 --nPairs=10 --rho=100
```

To rebuild explicitly:

```bash
bash scripts/build_simulator.sh
```

## GOOSE, Sampled Values, and PTP traffic

For identical GOOSE IED pairs, set `--nPairs` or use the GUI. The source uses a
vector of `IedPairConfig` records, so heterogeneous pairs can be added without
duplicating application setup. `simulator/scratch/iec61850-traffic-model.h`
contains:

- `TrafficProfile` for protocol, MSDU, priority, and IED delays;
- `IedPairConfig` for publisher/subscriber nodes and devices;
- `LatencyTraceTag` for zero-airtime instrumentation;
- `StreamTraceTag` for per-frame zero-airtime response-time instrumentation;
- periodic SV and PTP publishers/subscribers;
- `TrafficProfile::SampledValues(...)` with protocol value `0x88BA` and
  `TrafficProfile::Ptp(...)` with protocol value `0x88F7`.

The periodic applications consume the same `IedPairConfig` structure and share
the exact HaLow PHY, AP, EDCA queues, propagation model, and channel with GOOSE.
No wired fallback, Ethernet switch, bridge, or VLAN is created.

## Repository layout

```text
HaLow-GOOSE-Simulator/
├── GUI/                        Windows GUI and Python requirements
├── install.ps1                 one-command Windows/WSL installer
├── launch_gui.ps1              GUI launcher
├── config/                     versioned defaults
├── scripts/                    WSL install/build/run/check scripts
├── simulator/                  complete patched imec-idlab/ns-3.23 source
├── docs/                       conformance audit and project memory
└── runs/                       generated, Git-ignored run directories
```

## Publishing the Git repository

The embedded upstream `.git`, machine-specific build products, and local
toolchain are intentionally absent. This folder is already initialized on the
`main` branch and can be committed directly:

```powershell
git add .
git commit -m "Initial HaLow GOOSE simulator"
git remote add origin <your-repository-url>
git push -u origin main
```

The full simulator source is sizeable. GitHub accepts it, but cloning may take
longer than a typical Python-only project. Do not commit `.venv`, `.local`,
`simulator/build`, or generated `runs`; `.gitignore` already excludes them.

## Troubleshooting

- **No WSL distribution:** run `wsl --install -d Ubuntu`, complete the Ubuntu
  first-run username setup, and rerun `install.ps1`.
- **Python not found:** install Python 3.11+ and enable *Add Python to PATH*.
- **Build interrupted:** rerun `install.ps1` or use **Install / Repair**. The
  Python source and completed dependencies are reused.
- **Run produces no physical events:** the default event interval is 300–600 s;
  use at least 650 s for a research run. The quick preset checks operation, not
  event statistics.
- **OneDrive delay:** keep the repository locally available/offline before a
  large build. A short ASCII-only path such as `C:\Research\HaLow-GOOSE` can
  improve performance but is not required.

## Licensing

The simulator preserves the upstream ns-3/imec-idlab license and authorship in
`simulator/LICENSE` and `simulator/AUTHORS`. See [`THIRD_PARTY.md`](THIRD_PARTY.md)
before redistribution.


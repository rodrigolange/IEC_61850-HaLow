# Project Memory — IEC 61850 GOOSE over IEEE 802.11ah

## Purpose

Persistent project context for the ns-3.23 / imec-idlab IEEE 802.11ah simulation. Update this file only after a task or milestone has completed successfully.

## User requirements that always apply

- Keep copies of project files under `C:\Users\lange\OneDrive\UFSC\Simulacoes Fernando`.
- The target simulator is `imec-idlab/IEEE-802.11ah-ns-3` (ns-3.23-based).
- The intended study models direct Layer-2 GOOSE traffic over PacketSocket, without IPv4/UDP/TCP. A 2026-12-20 audit established that the current private PDU is GOOSE-inspired and must not be described as IEC 61850-8-1 conformant.
- Any GUI created or modified must have a clearly visible `Exit` button and follow the iPadOS-inspired dark style of the canonical `solar_harvesting_gui.py` reference.
- Record only completed, successfully verified work below.

## Completed milestones

- 2026-12-19: Initialized this project memory file. Confirmed the project workspace was initially empty and that Ubuntu 24.04 under WSL2 is available.
- 2026-12-19: Cloned `imec-idlab/IEEE-802.11ah-ns-3` and built a project-local CPython 2.7.18 toolchain required by the legacy waf scripts.
- 2026-12-19: Implemented and compiled `scratch/iec61850-goose-edca.cc`. The model uses PacketSocket/EtherType `0x88B8` only, a custom GOOSE header and retransmission state machine, a configurable number of sensor--actuator pairs, independent and coincident events, AC_VO, event/TT CSV output, and the requested command-line controls.
- 2026-12-19: Added legacy-fork compatibility fixes for a genuinely empty RAW parameter set. The verified configuration advertises zero RAW groups and slots, leaves all EDCA queues unrestricted, disables TIM/page-slice sleep, and keeps stations awake. No RAW interval is scheduled.
- 2026-12-19: Completed a deterministic 650 s seed-1 run at 868 MHz, 2 MHz, MCS 8, radius 100 m. It generated 14 events, first-delivered 5 (35.714%), recovered all 5 deliveries by retransmission, and measured an overall maximum first-copy latency of 85.922 s. The CSV and console log are retained in the simulator folder.
- 2026-12-19: Expanded the simulator `README.md` with scenario, build, run, output, and pure-EDCA compatibility documentation.
- 2026-12-19: Created and visually verified the `Report` LaTeX project with IEEEtran conference formatting. `main.pdf` is exactly three pages, has no Introduction or Conclusion section, and includes measured maximum end-to-end latency plots.
- 2026-12-19: Added IEC 61850 cumulative transfer-time evaluation for TT6 (3 ms), TT5 (10 ms), TT4 (20 ms), TT3 (100 ms), TT2 (500 ms), and TT1 (1000 ms). Undelivered events fail every deadline; TT0 is a descriptive late-delivery bin only. Publisher-level compliance requires every event from that IED to pass the chosen deadline.
- 2026-12-19: Completed and pooled a 12-run, three-seed pure-EDCA/no-RAW scalability campaign with 5, 10, 20, and 40 sensor--actuator pairs (10--80 communicating IED endpoints), 650 s per run. Event compliance and publisher compliance were both 0% for TT1--TT6. Eventual delivery was 23.08%, 41.46%, 37.31%, and 23.85%; maximum delivered-event latency was 78.033 s, 122.546 s, 250.531 s, and 216.426 s. These are negative results for the tested legacy HaLow group-forwarding configuration, not a general property of IEEE 802.11ah HaLow.
- 2026-12-19: Rebuilt the ns-3 modules successfully and rebuilt/visually checked the revised IEEE paper. `Report/main.pdf` remains exactly three letter-size pages and now includes the TT compliance table and maximum-latency campaign plot.
- 2026-12-19: Enforced and documented an all-HaLow topology. Both sensor--AP and AP--actuator hops use only IEEE 802.11ah on the same radio channel; no cable, conventional WLAN, second radio technology, or mixed network is simulated. Protocol value `0x88B8` identifies Layer-2 GOOSE inside HaLow frames. Legacy ns-3 `Wifi*` names are API class names only.
- 2026-12-19: Extended each event CSV with `tt6_pass` through `tt1_pass` and `tt0_late_delivered`, added the reproducible `run_tt_campaign.sh`, fixed its handling of the workspace path, rebuilt successfully, and reran all 12 campaign cases. The verified pooled values remained unchanged.
- 2026-12-19: Updated and visually verified the three-page IEEE PDF with a plot that explicitly shows TT6, TT5, TT4, TT3, TT2, TT1, and TT0 for every IED count, plus a separate table explaining each class's typical substation function and transfer-time requirement.
- 2026-12-19: Audited the unexpected zero TT compliance and proved the published campaign result invalid. A 2-pair control with every node at `rho=0` still delivered only 1/4 events with 112.033 s latency, excluding distance and link budget. The legacy `StaWifiMac` pure-EDCA path sets `m_rawStart=false` and wakes the PHY, but then clears `outsideraw`; `SleepIfQueueIsEmpty()` consequently puts RAW-free stations to sleep after their queue drains and they do not wake on later enqueues. The minute-scale values are therefore sleep-state artifacts, not HaLow traversal delays. No explanatory claim was added to the paper; its numerical results must be regenerated after correcting this defect.
- 2026-12-20: Corrected the pure-EDCA sleep defect by adding an explicit `m_pureEdcaAlwaysAwake` state, bypassing queue-triggered power save in that mode, and preserving unrestricted access after beacon processing. The simulator rebuilt successfully. Two-pair controls at 0 m and 100 m both delivered 4/4 events; maximum latency fell from the invalid 112 s result to 32.8 and 33.3 ms.
- 2026-12-20: Reran all 12 campaign cases with the corrected executable. Delivery was 100% for 10, 20, and 40 communicating IEDs and 99.23% for 80 IEDs. Median latency was about 8.6 ms; pooled 95th percentiles were 138.05, 88.81, 112.17, and 138.24 ms, and maxima were 201.85, 143.79, 139.45, and 185.47 ms.
- 2026-12-20: Corrected TT event compliance was: TT6 0% for all sizes; TT5 57.69%, 63.41%, 71.64%, 61.54%; TT4 61.54%, 75.61%, 77.61%, 76.92%; TT3 84.62%, 97.56%, 91.04%, 90.00%; TT2/TT1 100% through 40 IEDs and 99.23% at 80 IEDs. Strict publisher-trial compliance is retained in `tt_ied_compliance_summary.csv`.
- 2026-12-20: Updated the IEEE paper with corrected results and explanatory plots: a logarithmic millisecond latency plot showing median, 95th percentile, maximum, and all TT1--TT6 limits; an all-class event-compliance plot; event and publisher-IED compliance tables; and a concise explanation of the audited defect. The PDF remains three pages after visual inspection.
- 2026-12-20: Completed a source, build, linkage, and standards audit in `AUDIT_80211AH_IEC61850_GOOSE.md`. The all-HaLow/no-IP claim passed: every network device is configured as IEEE 802.11ah, the target rebuilt using only core/mobility/network/propagation/stats/wifi, and the executable links no Internet or alternative network module. Full IEC 61850-8-1 GOOSE conformance failed: the audited model used broadcast addressing and a private 33-byte header rather than the standardized GOOSE fixed header, BER `IECGoosePdu`, configured GoCB/data set/SCL, multicast profile, VLAN semantics, and subscriber validity processing. The later latency-model refactor below corrects several modeling issues but intentionally does not claim wire-format conformance.
- 2026-12-20: Refactored the simulator into a protocol-faithful, extensible IEC 61850 latency model. `scratch/iec61850-traffic-model.h` now provides reusable `TrafficProfile`, `IedPairConfig`, and zero-airtime `LatencyTraceTag` classes plus GOOSE (`0x88B8`) and future Sampled Values (`0x88BA`) profiles. `GooseIedInstaller` consumes a data-driven IED vector, so additional or heterogeneous IED pairs no longer require duplicated application setup.
- 2026-12-20: Removed physical-event and transmission timestamps from the simulated PDU and reduced the private state header to flow ID, `stNum`, `sqNum`, and TAL. Corrected TAL to describe the actual following publication interval; added subscriber TAL expiry and duplicate/out-of-order state/sequence rejection; added configurable `--publisherProcessingMs` and `--subscriberProcessingMs`; and expanded CSV output into publisher processing, retransmission wait, HaLow network, subscriber processing, and total transfer time. These changes improve latency fidelity but intentionally do not add BER/wire-format conformance.
- 2026-12-20: Rebuilt the six-module L2-only target successfully and validated the refactor with deterministic 650 s controls. With 1.5 ms publisher plus 0.5 ms subscriber processing, a 2-pair test delivered 4/4 events and the CSV components summed exactly to total latency. A default zero-processing 10-pair seed-1 test delivered 14/14 events, recovered two via retransmission, and reproduced the expected 143.795 ms maximum. Documentation and the conformance audit were updated to reflect the new model.
- 2026-12-20: Updated the IEEE paper terminology and method description to match the refactored protocol-faithful latency model: the direct HaLow mapping is explicitly experimental, the compact state header and zero-airtime trace tags are distinguished, and TAL/subscriber validation plus configurable IED processing are disclosed. Windows TeX Live rebuilt `Report/main.pdf`; Poppler confirmed three letter-size pages, and all pages were visually inspected without clipping, overlap, or plot/table regressions.
- 2026-12-21: Packaged the project as the standalone Git-ready `HaLow-GOOSE-Simulator/` repository. It contains the full patched ns-3.23/imec-idlab source, report and PDF, audit and memory, versioned defaults, Windows/WSL install-build-run-check scripts, licensing notes, and an iPadOS-inspired dark CustomTkinter control panel with a visible Exit button. The GUI configures all supported simulation inputs, streams installation/run logs, preserves a configuration and CSVs per run, and plots event latency (including the maximum) and TT/IED compliance. A clean WSL build, installer smoke test, isolated Windows GUI install and launch, Layer-2 linkage check, and deterministic 650 s/10-pair run all passed. The verification run delivered 15/15 events, measured 248.118 ms maximum latency, and produced TT6--TT1 compliance CSVs. The run wrapper was hardened for Windows paths containing spaces by using a private whitespace-free Linux output directory before moving validated CSVs to the run folder.
- 2026-12-21: Reorganized the Windows application under `HaLow-GOOSE-Simulator/GUI/`, including its Python requirements and GUI-specific README, and updated the installer, launcher, repository documentation, and contributor commands. The Configure tab now has a text field for simulation duration in hours; it validates the value, records both hours and converted seconds, and passes seconds to the unchanged ns-3 command-line interface. Added a styled, copyable Manual installation window with complete WSL2, Python, GUI-environment, simulator-build, verification, and launch commands plus a visible Exit button. Python compilation, the GUI self-test, a 0.180555556 h to 650.000002 s conversion test, and revised GUI startup all passed; the revised application was left running.

## Current project layout

- `PROJECT_MEMORY.md`: this persistent context and completion log.
- `AUDIT_80211AH_IEC61850_GOOSE.md`: detailed conformance audit, code evidence, standards evidence, and remediation plan.
- `IEEE-802.11ah-ns-3/`: local simulator source and compiled build.
- `IEEE-802.11ah-ns-3/scratch/iec61850-goose-edca.cc`: main GOOSE/EDCA simulation.
- `IEEE-802.11ah-ns-3/scratch/iec61850-traffic-model.h`: reusable IEC 61850 traffic profiles, IED flow configuration, and measurement tag; includes the extension point for Sampled Values.
- `IEEE-802.11ah-ns-3/results/tt_campaign/final/`: corrected 12-run event/TT CSV files and logs plus `tt_campaign_summary.csv`.
- `IEEE-802.11ah-ns-3/results/tt_campaign/final/tt_class_plot_data.csv`: pooled TT0--TT6 percentages used by the all-class plot.
- `IEEE-802.11ah-ns-3/results/tt_campaign/final/tt_ied_compliance_summary.csv`: strict publisher-level passed/tested results by TT class and network size.
- `IEEE-802.11ah-ns-3/results/tt_campaign/audit_controls.csv`: post-fix 0 m and 100 m control results.
- `IEEE-802.11ah-ns-3/run_tt_campaign.sh`: reproducible 12-run WSL campaign driver.
- `IEEE-802.11ah-ns-3/README.md`: upstream documentation plus project-specific scenario and build instructions.
- `Report/main.tex`: IEEE conference paper source.
- `Report/references.bib`: report bibliography.
- `Report/main.pdf`: verified three-page paper.
- `Report/README.md`: Windows TeX Live build instructions.
- `toolchains/src/Python-2.7.18/python.exe`: project-local interpreter used by waf under WSL2.
- `HaLow-GOOSE-Simulator/`: standalone Git repository containing the complete distributable source, installers, GUI, report, documentation, and ignored local build/run products.

## Pending work

- The project now intentionally retains a protocol-faithful latency abstraction rather than implementing BER. Strict IEC 61850-8-1 bearer conformance still cannot be claimed for the direct, HaLow-only mapping because IEC 61850-8-1 specifies ISO/IEC 8802-3 frames.
- Add `SampledValuesPublisher`, subscriber validation/sequence handling, and an installer using the existing `TrafficProfile::SampledValues` and `IedPairConfig` extension points when SV traffic is required.
- If standards-decodable GOOSE is implemented, add configured multicast/APPID, GoCB/data-set/SCL semantics, TAL and state/sequence subscriber checks, Wireshark packet validation, UCA-oriented tests, and independent implementation interoperability tests.
- Run a 3600 s campaign across multiple seeds before treating the 650 s work-in-progress extrema as a mature study result.
- Isolate the corrected 89--138 ms 95th-percentile tail into coincident contention, retransmission, PHY loss, and AP queueing components.
- Sweep radius, MCS/link budget, payload, and competing EDCA traffic while keeping RAW disabled.
- Replace the anonymous review author line when author information is available.

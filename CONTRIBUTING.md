# Contributing

## Ground rules

- Preserve the all-HaLow, pure-EDCA/no-RAW baseline unless a new scenario is
  explicitly identified as a different experiment.
- Do not add `InternetStackHelper`, wired links, UDP, TCP, or a second radio to
  the baseline program.
- Keep simulation-only timestamps in ns-3 tags so instrumentation does not
  change airtime.
- Add new traffic types through `TrafficProfile` and `IedPairConfig` rather than
  duplicating topology code.
- Document whether results are network-only or include configured IED
  processing delay.

## Before committing

```powershell
.\.venv\Scripts\python.exe GUI\halow_goose_gui.py --self-test
$Repo = (Get-Location).Path
wsl --cd $Repo bash ./scripts/check_installation.sh
wsl --cd $Repo bash ./scripts/run_simulation.sh --run-dir runs/smoke --simTime=6 --nPairs=2
```

For changes affecting event behavior, use a 650 s deterministic run and inspect
both CSV outputs. Update the project memory only after the task has built and
passed its relevant checks.


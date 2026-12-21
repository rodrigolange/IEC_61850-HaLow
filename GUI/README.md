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

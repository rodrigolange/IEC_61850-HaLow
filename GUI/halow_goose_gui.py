"""Windows control panel for the IEEE 802.11ah GOOSE latency simulator.

The GUI intentionally launches the simulator through WSL2.  It does not import
or reimplement ns-3: configuration is written to each run directory and the
same repository scripts used from the command line are executed in a worker
thread.  Results are read from the simulator's CSV files.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import queue
import statistics
import subprocess
import sys
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Callable

import customtkinter as ctk
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULTS_FILE = PROJECT_ROOT / "config" / "defaults.json"
RUNS_DIR = PROJECT_ROOT / "runs"
IS_WINDOWS = sys.platform == "win32"

# Canonical iPadOS-inspired dark palette used by the user's HaLow applications.
IPADOS_BACKGROUND = "#000000"
IPADOS_SYSTEM_BACKGROUND = "#1c1c1e"
IPADOS_SECONDARY_BACKGROUND = "#2c2c2e"
IPADOS_TERTIARY_BACKGROUND = "#3a3a3c"
IPADOS_SEPARATOR = "#38383a"
IPADOS_BLUE = "#0a84ff"
IPADOS_BLUE_PRESSED = "#0071e3"
IPADOS_GREEN = "#30d158"
IPADOS_ORANGE = "#ff9f0a"
IPADOS_RED = "#ff453a"
IPADOS_PURPLE = "#bf5af2"
IPADOS_LABEL = "#ffffff"
IPADOS_SECONDARY_LABEL = "#aeaeb2"
IPADOS_TERTIARY_LABEL = "#8e8e93"


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    unit: str
    parser: Callable[[str], float | int]
    minimum: float
    maximum: float
    description: str


FIELD_SPECS = (
    FieldSpec("simHours", "Simulation duration", "hours", float, 0.0014, 168,
              "Total simulated time in hours, including the five-second warm-up."),
    FieldSpec("nPairs", "GOOSE IED pairs", "pairs", int, 1, 1000,
              "Each pair contains one publisher and one subscriber IED."),
    FieldSpec("gooseSize", "GOOSE MSDU", "bytes", int, 16, 4095,
              "Packet size before LLC/SNAP and IEEE 802.11 overhead."),
    FieldSpec("T0", "MaxTime (T0 heartbeat)", "ms", float, 0.001, 60000,
              "Stable heartbeat interval; ABB SSC600 default is 10,000 ms."),
    FieldSpec("T1", "MinTime (T1 retry)", "ms", float, 0.001, 59999,
              "First event retransmission interval; ABB SSC600 uses 4 ms."),
    FieldSpec("BeaconInterval", "Beacon interval", "µs", int, 1000, 10000000,
              "IEEE 802.11ah AP beacon interval."),
    FieldSpec("rho", "Deployment radius", "m", float, 0, 10000,
              "Maximum station distance from the central AP."),
    FieldSpec("runs", "Runs per scenario", "runs", int, 1, 10000,
              "Independent repetitions; random seeds are assigned automatically."),
    FieldSpec("publisherProcessingMs", "Publisher processing", "ms", float, 0, 10000,
              "Physical event to MAC enqueue processing delay."),
    FieldSpec("subscriberProcessingMs", "Subscriber processing", "ms", float, 0, 10000,
              "Network reception to application delivery delay."),
    FieldSpec("eventMin", "Minimum event interval", "s", float, 0.001, 86400,
              "Minimum interval for random GOOSE state changes."),
    FieldSpec("eventMax", "Maximum event interval", "s", float, 0.001, 86400,
              "Maximum interval for random GOOSE state changes."),
    FieldSpec("coincidentIeds", "Simultaneous GOOSE events", "IEDs", int, 0, 1000,
              "Exact publishers triggered together; 0 disables coincident events."),
    FieldSpec("nSvPairs", "SV IED pairs", "pairs", int, 1, 1000,
              "Each pair contains one SV publisher and intended subscriber."),
    FieldSpec("svSize", "SV MSDU", "bytes", int, 12, 4095,
              "Sampled Values frame size before wireless overhead."),
    FieldSpec("svRate", "SV publication rate", "frame/s", float, 0.001, 100000,
              "Periodic frames per second from every SV publisher."),
    FieldSpec("svTid", "SV user priority", "TID", int, 0, 7,
              "IEEE 802.11 user priority; the paper uses priority 7."),
    FieldSpec("ptpSize", "PTP MSDU", "bytes", int, 12, 4095,
              "Optional PTP background frame size."),
    FieldSpec("ptpPeriod", "PTP period", "ms", float, 0.001, 3600000,
              "Interval between optional PTP background frames."),
    FieldSpec("ptpTid", "PTP user priority", "TID", int, 0, 7,
              "IEEE 802.11 user priority for background PTP traffic."),
)

PRESETS = {
    "Quick test": {"simHours": 0.005555556, "nPairs": 2, "rho": 0, "runs": 1},
    "WiP baseline": {"simHours": 0.180555556, "nPairs": 10, "rho": 100, "runs": 1},
    "Paper T1-1": {
        "simHours": 0.005555556, "nPairs": 3, "gooseSize": 160,
        "T0": 31, "T1": 2, "rho": 0, "enableGooseEvents": False,
        "enableSv": True, "nSvPairs": 1, "svSize": 140,
        "svRate": 4800, "svTid": 7, "enablePtp": False,
        "ptpSize": 255, "ptpPeriod": 1000, "ptpTid": 3,
    },
    "One hour": {"simHours": 1, "nPairs": 10, "rho": 100, "runs": 1},
}


def load_defaults() -> dict[str, float | int | bool]:
    with DEFAULTS_FILE.open("r", encoding="utf-8") as stream:
        values = json.load(stream)
    required = [spec.key for spec in FIELD_SPECS]
    required.extend(("enableGooseEvents", "enableSv", "enablePtp"))
    missing = [key for key in required if key not in values]
    if missing:
        raise ValueError(f"Missing defaults: {', '.join(missing)}")
    return values


def format_number(value: float | int) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


class SimulatorGui:
    def __init__(self, root: ctk.CTk):
        self.root = root
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.process: subprocess.Popen[str] | None = None
        self.process_kind = ""
        self.process_dir: Path | None = None
        self.current_run_dir: Path | None = None
        self.current_sweep_dir: Path | None = None
        self.closing = False
        self.fields: dict[str, ctk.StringVar] = {}
        self.sweep_fields: dict[str, ctk.StringVar] = {}
        self.defaults = load_defaults()
        self.enable_goose_events = ctk.BooleanVar(
            value=bool(self.defaults["enableGooseEvents"])
        )
        self.enable_sv = ctk.BooleanVar(value=bool(self.defaults["enableSv"]))
        self.enable_ptp = ctk.BooleanVar(value=bool(self.defaults["enablePtp"]))
        RUNS_DIR.mkdir(parents=True, exist_ok=True)

        root.title("HaLow GOOSE Simulator")
        root.geometry("1480x920+24+24")
        root.minsize(1180, 760)
        root.configure(fg_color=IPADOS_BACKGROUND)
        root.protocol("WM_DELETE_WINDOW", self.close)

        self.status_text = ctk.StringVar(value="READY")
        self.status_color = IPADOS_GREEN
        self.run_path_text = ctk.StringVar(value="No run loaded")
        self.summary_values = {
            "events": ctk.StringVar(value="—"),
            "reliability": ctk.StringVar(value="—"),
            "median": ctk.StringVar(value="—"),
            "maximum": ctk.StringVar(value="—"),
            "recovered": ctk.StringVar(value="—"),
        }

        self._build_header()
        self._build_tabs()
        self.root.after(100, self._process_events)
        self.root.after(500, self.check_installation)

    def _font(self, size: int, weight: str = "normal", display: bool = False):
        family = "Segoe UI Variable Display" if display else "Segoe UI Variable Text"
        return ctk.CTkFont(family=family, size=size, weight=weight)

    def _build_header(self):
        header = ctk.CTkFrame(self.root, fg_color="transparent", corner_radius=0)
        header.pack(fill="x", padx=32, pady=(24, 16))

        heading = ctk.CTkFrame(header, fg_color="transparent")
        heading.pack(side="left")
        ctk.CTkLabel(
            heading, text="HaLow GOOSE Simulator", text_color=IPADOS_LABEL,
            font=self._font(28, "bold", display=True),
        ).pack(anchor="w")
        ctk.CTkLabel(
            heading,
            text="Pure EDCA • IEEE 802.11ah only • IEC 61850 latency model",
            text_color=IPADOS_SECONDARY_LABEL,
            font=self._font(11),
        ).pack(anchor="w", pady=(3, 0))

        actions = ctk.CTkFrame(header, fg_color="transparent")
        actions.pack(side="right", pady=(6, 0))
        self.status_dot = ctk.CTkLabel(
            actions, text="●", text_color=self.status_color, font=self._font(13)
        )
        self.status_dot.pack(side="left")
        ctk.CTkLabel(
            actions, textvariable=self.status_text,
            text_color=IPADOS_SECONDARY_LABEL, font=self._font(10, "bold"),
        ).pack(side="left", padx=(6, 16))
        ctk.CTkButton(
            actions, text="Exit", command=self.close, width=82, height=40,
            fg_color=IPADOS_SECONDARY_BACKGROUND,
            hover_color=IPADOS_TERTIARY_BACKGROUND,
            border_width=1, border_color=IPADOS_SEPARATOR,
            corner_radius=20, text_color=IPADOS_LABEL,
            font=self._font(11, "bold"),
        ).pack(side="left")

    def _build_tabs(self):
        self.tabs = ctk.CTkTabview(
            self.root, fg_color=IPADOS_SYSTEM_BACKGROUND, corner_radius=24,
            border_width=1, border_color=IPADOS_SEPARATOR,
            segmented_button_fg_color=IPADOS_SECONDARY_BACKGROUND,
            segmented_button_selected_color=IPADOS_BLUE,
            segmented_button_selected_hover_color=IPADOS_BLUE_PRESSED,
            segmented_button_unselected_color=IPADOS_SECONDARY_BACKGROUND,
            segmented_button_unselected_hover_color=IPADOS_TERTIARY_BACKGROUND,
            text_color=IPADOS_LABEL,
        )
        self.tabs.pack(fill="both", expand=True, padx=24, pady=(0, 24))
        self.configure_tab = self.tabs.add("Configure")
        self.sweep_tab = self.tabs.add("Capacity Sweep")
        self.run_tab = self.tabs.add("Run & Logs")
        self.results_tab = self.tabs.add("Results")
        self.tabs._segmented_button.configure(
            corner_radius=12, height=40, font=self._font(12, "bold")
        )
        self._build_configure_tab()
        self._build_sweep_tab()
        self._build_run_tab()
        self._build_results_tab()

    def _card(self, parent, **kwargs):
        options = dict(
            fg_color=IPADOS_SECONDARY_BACKGROUND, corner_radius=18,
            border_width=1, border_color=IPADOS_SEPARATOR,
        )
        options.update(kwargs)
        return ctk.CTkFrame(parent, **options)

    def _section_title(self, parent, title: str, subtitle: str = ""):
        ctk.CTkLabel(
            parent, text=title, text_color=IPADOS_LABEL,
            font=self._font(17, "bold", display=True),
        ).pack(anchor="w")
        if subtitle:
            ctk.CTkLabel(
                parent, text=subtitle, text_color=IPADOS_SECONDARY_LABEL,
                font=self._font(10), justify="left",
            ).pack(anchor="w", pady=(2, 12))

    def _build_configure_tab(self):
        container = ctk.CTkScrollableFrame(
            self.configure_tab, fg_color="transparent", corner_radius=0
        )
        container.pack(fill="both", expand=True, padx=16, pady=16)
        container.grid_columnconfigure((0, 1), weight=1, uniform="columns")

        preset_card = self._card(container)
        preset_card.grid(row=0, column=0, columnspan=2, sticky="ew", padx=4, pady=(0, 12))
        preset_card.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            preset_card, text="Preset", text_color=IPADOS_SECONDARY_LABEL,
            font=self._font(10, "bold"),
        ).grid(row=0, column=0, padx=(20, 14), pady=18)
        self.preset = ctk.CTkSegmentedButton(
            preset_card, values=list(PRESETS), command=self.apply_preset,
            fg_color=IPADOS_TERTIARY_BACKGROUND,
            selected_color=IPADOS_BLUE,
            selected_hover_color=IPADOS_BLUE_PRESSED,
            unselected_color=IPADOS_TERTIARY_BACKGROUND,
            unselected_hover_color="#48484a", corner_radius=12,
            font=self._font(11, "bold"), height=38,
        )
        self.preset.grid(row=0, column=1, sticky="ew", padx=(0, 20), pady=12)
        self.preset.set("WiP baseline")

        network = self._card(container)
        network.grid(row=1, column=0, sticky="nsew", padx=(4, 6), pady=0)
        goose = self._card(container)
        goose.grid(row=1, column=1, sticky="nsew", padx=(6, 4), pady=0)
        sv = self._card(container)
        sv.grid(row=2, column=0, sticky="nsew", padx=(4, 6), pady=(12, 0))
        ptp = self._card(container)
        ptp.grid(row=2, column=1, sticky="nsew", padx=(6, 4), pady=(12, 0))
        for card in (network, goose, sv, ptp):
            card.grid_columnconfigure(0, weight=1)

        network_content = ctk.CTkFrame(network, fg_color="transparent")
        network_content.pack(fill="both", expand=True, padx=20, pady=20)
        self._section_title(
            network_content, "Topology & radio",
            "The PHY remains 868 MHz, 2 MHz, MCS 8, pure EDCA and zero RAW."
        )
        goose_content = ctk.CTkFrame(goose, fg_color="transparent")
        goose_content.pack(fill="both", expand=True, padx=20, pady=20)
        self._section_title(
            goose_content, "GOOSE & timing",
            "GOOSE is always present. Configure periodic load and optional state changes."
        )
        self._add_toggle(
            goose_content, "Generate physical GOOSE events",
            "Disable for a paper-style periodic emergency workload.",
            self.enable_goose_events,
        )

        sv_content = ctk.CTkFrame(sv, fg_color="transparent")
        sv_content.pack(fill="both", expand=True, padx=20, pady=20)
        self._section_title(
            sv_content, "Sampled Values",
            "Optional periodic SV traffic sharing the same HaLow BSS."
        )
        self._add_toggle(
            sv_content, "Enable SV traffic",
            "The paper uses 140 bytes at 4,800 frames/s per MU.", self.enable_sv,
        )

        ptp_content = ctk.CTkFrame(ptp, fg_color="transparent")
        ptp_content.pack(fill="both", expand=True, padx=20, pady=20)
        self._section_title(
            ptp_content, "PTP background",
            "Optional periodic synchronization load over HaLow."
        )
        self._add_toggle(
            ptp_content, "Enable PTP traffic",
            "Adds one PTP publisher/subscriber flow.", self.enable_ptp,
        )

        network_keys = {"simHours", "nPairs", "BeaconInterval", "rho", "runs"}
        goose_keys = {
            "gooseSize", "T0", "T1", "publisherProcessingMs",
            "subscriberProcessingMs", "eventMin", "eventMax", "coincidentIeds",
        }
        sv_keys = {"nSvPairs", "svSize", "svRate", "svTid"}
        ptp_keys = {"ptpSize", "ptpPeriod", "ptpTid"}
        for spec in FIELD_SPECS:
            variable = ctk.StringVar(value=format_number(self.defaults[spec.key]))
            self.fields[spec.key] = variable
            if spec.key in network_keys:
                parent = network_content
            elif spec.key in goose_keys:
                parent = goose_content
            elif spec.key in sv_keys:
                parent = sv_content
            elif spec.key in ptp_keys:
                parent = ptp_content
            else:
                raise ValueError(f"No Configure card assigned for {spec.key}")
            self._add_field(parent, 0, spec, variable)

        action_card = self._card(container)
        action_card.grid(row=3, column=0, columnspan=2, sticky="ew", padx=4, pady=(12, 4))
        action_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            action_card,
            text="Install once, then run as many configurations as needed.",
            text_color=IPADOS_SECONDARY_LABEL, font=self._font(10),
        ).grid(row=0, column=0, sticky="w", padx=20, pady=18)
        self.check_button = ctk.CTkButton(
            action_card, text="Check installation", command=self.check_installation,
            width=150, height=42, corner_radius=14,
            fg_color=IPADOS_TERTIARY_BACKGROUND,
            hover_color="#48484a", font=self._font(11, "bold"),
        )
        self.check_button.grid(row=0, column=1, padx=(8, 8), pady=12)
        self.install_button = ctk.CTkButton(
            action_card, text="Install / Repair", command=self.install_simulator,
            width=140, height=42, corner_radius=14,
            fg_color=IPADOS_TERTIARY_BACKGROUND,
            hover_color="#48484a", font=self._font(11, "bold"),
        )
        self.install_button.grid(row=0, column=2, padx=8, pady=12)
        self.manual_button = ctk.CTkButton(
            action_card, text="Manual installation", command=self.show_manual_installation,
            width=155, height=42, corner_radius=14,
            fg_color=IPADOS_TERTIARY_BACKGROUND,
            hover_color="#48484a", font=self._font(11, "bold"),
        )
        self.manual_button.grid(row=0, column=3, padx=8, pady=12)
        self.run_button = ctk.CTkButton(
            action_card, text="Run simulation", command=self.run_simulation,
            width=160, height=42, corner_radius=14,
            fg_color=IPADOS_BLUE, hover_color=IPADOS_BLUE_PRESSED,
            font=self._font(11, "bold"),
        )
        self.run_button.grid(row=0, column=4, padx=(8, 20), pady=12)

    def _add_toggle(self, parent, label: str, description: str, variable: ctk.BooleanVar):
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", pady=(0, 8))
        labels = ctk.CTkFrame(row, fg_color="transparent")
        labels.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(
            labels, text=label, text_color=IPADOS_LABEL,
            font=self._font(11, "bold"),
        ).pack(anchor="w")
        ctk.CTkLabel(
            labels, text=description, text_color=IPADOS_TERTIARY_LABEL,
            font=self._font(9),
        ).pack(anchor="w")
        ctk.CTkSwitch(
            row, text="", variable=variable, width=52,
            progress_color=IPADOS_BLUE, button_color=IPADOS_LABEL,
            button_hover_color=IPADOS_SECONDARY_LABEL,
        ).pack(side="right", padx=(12, 0))

    def _add_field(self, parent, row: int, spec: FieldSpec, variable: ctk.StringVar):
        field = ctk.CTkFrame(parent, fg_color="transparent")
        field.pack(fill="x", pady=5)
        text = ctk.CTkFrame(field, fg_color="transparent")
        text.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(
            text, text=spec.label, text_color=IPADOS_LABEL,
            font=self._font(11, "bold"),
        ).pack(anchor="w")
        ctk.CTkLabel(
            text, text=spec.description, text_color=IPADOS_TERTIARY_LABEL,
            font=self._font(9),
        ).pack(anchor="w")
        entry = ctk.CTkEntry(
            field, textvariable=variable, width=122, height=40,
            fg_color=IPADOS_TERTIARY_BACKGROUND, border_color=IPADOS_SEPARATOR,
            text_color=IPADOS_LABEL, corner_radius=12, justify="right",
            font=self._font(11),
        )
        entry.pack(side="left", padx=(12, 8))
        ctk.CTkLabel(
            field, text=spec.unit or " ", width=42,
            text_color=IPADOS_SECONDARY_LABEL, font=self._font(10),
        ).pack(side="left")

    def _add_sweep_field(
        self, parent, label: str, description: str, key: str, default: int
    ):
        variable = ctk.StringVar(value=str(default))
        self.sweep_fields[key] = variable
        field = ctk.CTkFrame(parent, fg_color="transparent")
        field.pack(fill="x", pady=6)
        labels = ctk.CTkFrame(field, fg_color="transparent")
        labels.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(
            labels, text=label, text_color=IPADOS_LABEL,
            font=self._font(11, "bold"),
        ).pack(anchor="w")
        ctk.CTkLabel(
            labels, text=description, text_color=IPADOS_TERTIARY_LABEL,
            font=self._font(9),
        ).pack(anchor="w")
        ctk.CTkEntry(
            field, textvariable=variable, width=110, height=40,
            fg_color=IPADOS_TERTIARY_BACKGROUND, border_color=IPADOS_SEPARATOR,
            text_color=IPADOS_LABEL, corner_radius=12, justify="right",
            font=self._font(11),
        ).pack(side="right", padx=(12, 0))

    def _build_sweep_tab(self):
        container = ctk.CTkScrollableFrame(
            self.sweep_tab, fg_color="transparent", corner_radius=0
        )
        container.pack(fill="both", expand=True, padx=16, pady=16)
        container.grid_columnconfigure(0, weight=2)
        container.grid_columnconfigure(1, weight=3)

        setup_card = self._card(container)
        setup_card.grid(row=0, column=0, sticky="nsew", padx=(4, 6), pady=(0, 12))
        setup = ctk.CTkFrame(setup_card, fg_color="transparent")
        setup.pack(fill="both", expand=True, padx=20, pady=20)
        self._section_title(
            setup, "Zero-compliance capacity sweep",
            "Uses duration, radio and GOOSE parameters from Configure. Pair count is swept here.",
        )
        self._add_sweep_field(setup, "Starting IED pairs", "First publisher/subscriber pair count.", "startPairs", 2)
        self._add_sweep_field(setup, "Pair increment", "Pairs added after each tested load.", "pairStep", 2)
        self._add_sweep_field(setup, "Maximum IED pairs", "Safety limit if zero compliance is not reached.", "maxPairs", 100)
        self._add_sweep_field(setup, "Runs per pair count", "Independent repetitions at every tested load.", "runs", 3)
        self._add_sweep_field(setup, "Zero levels to confirm", "Consecutive loads with zero compliant messages.", "confirmLevels", 2)

        ctk.CTkLabel(
            setup, text="GOOSE TRANSFER-TIME REQUIREMENT",
            text_color=IPADOS_SECONDARY_LABEL, font=self._font(9, "bold"),
        ).pack(anchor="w", pady=(14, 6))
        self.sweep_tt_class = ctk.StringVar(value="TT3")
        tt_selector = ctk.CTkSegmentedButton(
            setup, values=["TT6", "TT5", "TT4", "TT3", "TT2", "TT1"],
            variable=self.sweep_tt_class, height=38, corner_radius=12,
            fg_color=IPADOS_TERTIARY_BACKGROUND,
            selected_color=IPADOS_BLUE, selected_hover_color=IPADOS_BLUE_PRESSED,
            unselected_color=IPADOS_TERTIARY_BACKGROUND,
            unselected_hover_color="#48484a", font=self._font(10, "bold"),
        )
        tt_selector.pack(fill="x")

        ctk.CTkLabel(
            setup,
            text="A load counts as zero only if every run generated events and none met the selected deadline.",
            text_color=IPADOS_SECONDARY_LABEL, font=self._font(9),
            justify="left", wraplength=390,
        ).pack(anchor="w", pady=(14, 12))
        self.sweep_button = ctk.CTkButton(
            setup, text="Run capacity sweep", command=self.run_capacity_sweep,
            height=44, corner_radius=14, fg_color=IPADOS_BLUE,
            hover_color=IPADOS_BLUE_PRESSED, font=self._font(11, "bold"),
        )
        self.sweep_button.pack(fill="x")

        results_card = self._card(container)
        results_card.grid(row=0, column=1, sticky="nsew", padx=(6, 4), pady=(0, 12))
        toolbar = ctk.CTkFrame(results_card, fg_color="transparent")
        toolbar.pack(fill="x", padx=16, pady=(16, 8))
        self.sweep_path_text = ctk.StringVar(value="No sweep loaded")
        ctk.CTkLabel(
            toolbar, textvariable=self.sweep_path_text,
            text_color=IPADOS_SECONDARY_LABEL, font=self._font(9),
        ).pack(side="left", fill="x", expand=True)
        ctk.CTkButton(
            toolbar, text="Load sweep", command=self.choose_sweep,
            width=100, height=36, corner_radius=12,
            fg_color=IPADOS_TERTIARY_BACKGROUND, hover_color="#48484a",
            font=self._font(10, "bold"),
        ).pack(side="left", padx=6)
        ctk.CTkButton(
            toolbar, text="Open folder", command=self.open_sweep_folder,
            width=105, height=36, corner_radius=12,
            fg_color=IPADOS_TERTIARY_BACKGROUND, hover_color="#48484a",
            font=self._font(10, "bold"),
        ).pack(side="left")

        self.sweep_result_text = ctk.StringVar(value="Run a sweep to find the zero-compliance boundary.")
        ctk.CTkLabel(
            results_card, textvariable=self.sweep_result_text,
            text_color=IPADOS_LABEL, font=self._font(14, "bold", display=True),
            justify="left",
        ).pack(anchor="w", padx=20, pady=(2, 8))

        self.sweep_figure = Figure(
            figsize=(7.2, 3.2), dpi=100, facecolor=IPADOS_SECONDARY_BACKGROUND
        )
        self.sweep_axis = self.sweep_figure.add_subplot(111)
        self.sweep_figure.subplots_adjust(left=0.12, right=0.97, top=0.88, bottom=0.20)
        self.sweep_canvas = FigureCanvasTkAgg(self.sweep_figure, master=results_card)
        self.sweep_canvas.get_tk_widget().pack(fill="both", expand=True, padx=12, pady=4)
        self._draw_empty_sweep()

        self.sweep_table = ctk.CTkTextbox(
            results_card, height=150, fg_color="#111113", text_color="#d1d1d6",
            corner_radius=12, font=ctk.CTkFont(family="Cascadia Mono", size=10),
            wrap="none",
        )
        self.sweep_table.pack(fill="x", padx=12, pady=(6, 12))
        self.sweep_table.insert("end", "Pairs  Total IEDs  Messages       Compliance  All runs zero\n")
        self.sweep_table.configure(state="disabled")

    def _draw_empty_sweep(self):
        self.sweep_axis.clear()
        self._style_axis(self.sweep_axis, "Selected TT message compliance by system size")
        self.sweep_axis.text(
            0.5, 0.5, "No sweep results loaded", transform=self.sweep_axis.transAxes,
            color=IPADOS_TERTIARY_LABEL, ha="center", va="center",
        )
        self.sweep_canvas.draw_idle()

    def _build_run_tab(self):
        content = ctk.CTkFrame(self.run_tab, fg_color="transparent")
        content.pack(fill="both", expand=True, padx=16, pady=16)
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(1, weight=1)

        toolbar = self._card(content)
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        toolbar.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            toolbar, textvariable=self.run_path_text,
            text_color=IPADOS_SECONDARY_LABEL, font=self._font(10),
        ).grid(row=0, column=0, sticky="w", padx=20, pady=16)
        self.cancel_button = ctk.CTkButton(
            toolbar, text="Cancel", command=self.cancel_process, state="disabled",
            width=100, height=40, corner_radius=13,
            fg_color=IPADOS_RED, hover_color="#d70015",
            font=self._font(11, "bold"),
        )
        self.cancel_button.grid(row=0, column=1, padx=(8, 20), pady=10)

        log_card = self._card(content)
        log_card.grid(row=1, column=0, sticky="nsew")
        log_card.grid_columnconfigure(0, weight=1)
        log_card.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(
            log_card, text="Live output", text_color=IPADOS_LABEL,
            font=self._font(15, "bold", display=True),
        ).grid(row=0, column=0, sticky="w", padx=20, pady=(16, 8))
        self.log_box = ctk.CTkTextbox(
            log_card, fg_color="#111113", text_color="#d1d1d6",
            border_width=0, corner_radius=12,
            font=ctk.CTkFont(family="Cascadia Mono", size=11), wrap="word",
        )
        self.log_box.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 14))
        self.log_box.insert("end", "Ready. Check the installation or configure a run.\n")
        self.log_box.configure(state="disabled")

    def _build_results_tab(self):
        content = ctk.CTkFrame(self.results_tab, fg_color="transparent")
        content.pack(fill="both", expand=True, padx=16, pady=16)
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(2, weight=1)

        toolbar = self._card(content)
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        toolbar.grid_columnconfigure(0, weight=1)
        self.results_path = ctk.StringVar(value="No result set loaded")
        ctk.CTkLabel(
            toolbar, textvariable=self.results_path,
            text_color=IPADOS_SECONDARY_LABEL, font=self._font(10),
        ).grid(row=0, column=0, sticky="w", padx=20, pady=16)
        ctk.CTkButton(
            toolbar, text="Load run", command=self.choose_run,
            width=105, height=40, corner_radius=13,
            fg_color=IPADOS_TERTIARY_BACKGROUND, hover_color="#48484a",
            font=self._font(11, "bold"),
        ).grid(row=0, column=1, padx=8, pady=10)
        self.open_folder_button = ctk.CTkButton(
            toolbar, text="Open folder", command=self.open_run_folder,
            width=115, height=40, corner_radius=13,
            fg_color=IPADOS_BLUE, hover_color=IPADOS_BLUE_PRESSED,
            font=self._font(11, "bold"),
        )
        self.open_folder_button.grid(row=0, column=2, padx=(8, 20), pady=10)

        metrics = ctk.CTkFrame(content, fg_color="transparent")
        metrics.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        for index, (key, label) in enumerate((
            ("events", "Delivered events"),
            ("reliability", "Reliability"),
            ("median", "Median latency"),
            ("maximum", "Maximum latency"),
            ("recovered", "Recovered"),
        )):
            metrics.grid_columnconfigure(index, weight=1, uniform="metric")
            card = self._card(metrics, corner_radius=16)
            card.grid(row=0, column=index, sticky="ew", padx=(0 if index == 0 else 5, 0))
            ctk.CTkLabel(
                card, text=label.upper(), text_color=IPADOS_SECONDARY_LABEL,
                font=self._font(9, "bold"),
            ).pack(anchor="w", padx=16, pady=(13, 2))
            ctk.CTkLabel(
                card, textvariable=self.summary_values[key],
                text_color=IPADOS_LABEL, font=self._font(18, "bold", display=True),
            ).pack(anchor="w", padx=16, pady=(0, 13))

        body = ctk.CTkFrame(content, fg_color="transparent")
        body.grid(row=2, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=3)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        plot_card = self._card(body)
        plot_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.figure = Figure(figsize=(9, 5.6), dpi=100, facecolor=IPADOS_SECONDARY_BACKGROUND)
        self.latency_axis = self.figure.add_subplot(211)
        self.tt_axis = self.figure.add_subplot(212)
        self.figure.subplots_adjust(left=0.10, right=0.97, top=0.94, bottom=0.11, hspace=0.44)
        self.plot_canvas = FigureCanvasTkAgg(self.figure, master=plot_card)
        self.plot_canvas.get_tk_widget().pack(fill="both", expand=True, padx=8, pady=8)
        self._draw_empty_plots()

        table_card = self._card(body)
        table_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        ctk.CTkLabel(
            table_card, text="Compliance & stream response", text_color=IPADOS_LABEL,
            font=self._font(15, "bold", display=True),
        ).pack(anchor="w", padx=16, pady=(16, 8))
        self.tt_text = ctk.CTkTextbox(
            table_card, fg_color="#111113", text_color="#d1d1d6",
            corner_radius=12, font=ctk.CTkFont(family="Cascadia Mono", size=11),
            wrap="none",
        )
        self.tt_text.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.tt_text.insert("end", "Run a simulation to populate this table.\n")
        self.tt_text.configure(state="disabled")

    def _style_axis(self, axis, title: str):
        axis.set_facecolor("#111113")
        axis.set_title(title, color=IPADOS_LABEL, fontsize=11, fontweight="semibold", pad=8)
        axis.tick_params(colors=IPADOS_SECONDARY_LABEL, labelsize=8)
        axis.grid(True, color=IPADOS_SEPARATOR, linewidth=0.7, alpha=0.7)
        for spine in axis.spines.values():
            spine.set_color(IPADOS_SEPARATOR)
        axis.xaxis.label.set_color(IPADOS_SECONDARY_LABEL)
        axis.yaxis.label.set_color(IPADOS_SECONDARY_LABEL)

    def _draw_empty_plots(self):
        for axis in (self.latency_axis, self.tt_axis):
            axis.clear()
        self._style_axis(self.latency_axis, "First-valid-copy latency")
        self._style_axis(self.tt_axis, "IEC 61850 transfer-time compliance")
        self.latency_axis.text(
            0.5, 0.5, "No results loaded", transform=self.latency_axis.transAxes,
            color=IPADOS_TERTIARY_LABEL, ha="center", va="center"
        )
        self.tt_axis.text(
            0.5, 0.5, "No results loaded", transform=self.tt_axis.transAxes,
            color=IPADOS_TERTIARY_LABEL, ha="center", va="center"
        )
        self.plot_canvas.draw_idle()

    def apply_preset(self, preset: str):
        values = dict(self.defaults)
        values.update(PRESETS[preset])
        for key, value in values.items():
            if key in self.fields:
                self.fields[key].set(format_number(value))
        self.enable_goose_events.set(bool(values["enableGooseEvents"]))
        self.enable_sv.set(bool(values["enableSv"]))
        self.enable_ptp.set(bool(values["enablePtp"]))

    def _configuration(self) -> dict[str, float | int | bool]:
        values: dict[str, float | int | bool] = {}
        for spec in FIELD_SPECS:
            raw = self.fields[spec.key].get().strip().replace(",", ".")
            try:
                value = spec.parser(raw)
            except ValueError as exc:
                raise ValueError(f"{spec.label} must be a number.") from exc
            if not spec.minimum <= value <= spec.maximum:
                raise ValueError(
                    f"{spec.label} must be between {spec.minimum:g} and {spec.maximum:g}."
                )
            values[spec.key] = value
        if float(values["T1"]) >= float(values["T0"]):
            raise ValueError("MinTime (T1) must be smaller than MaxTime (T0).")
        if float(values["eventMax"]) < float(values["eventMin"]):
            raise ValueError("Maximum event interval must not be below the minimum.")
        if bool(self.enable_goose_events.get()) and int(values["coincidentIeds"]) > int(values["nPairs"]):
            raise ValueError("Simultaneous GOOSE events cannot exceed the configured GOOSE IED pairs.")
        values["enableGooseEvents"] = self.enable_goose_events.get()
        values["enableSv"] = self.enable_sv.get()
        values["enablePtp"] = self.enable_ptp.get()
        values["simTime"] = float(values["simHours"]) * 3600.0
        return values

    def _sweep_configuration(self) -> dict[str, int | str]:
        labels = {
            "startPairs": "Starting IED pairs",
            "pairStep": "Pair increment",
            "maxPairs": "Maximum IED pairs",
            "runs": "Runs per pair count",
            "confirmLevels": "Zero levels to confirm",
        }
        values: dict[str, int | str] = {}
        for key, label in labels.items():
            raw = self.sweep_fields[key].get().strip()
            try:
                value = int(raw)
            except ValueError as exc:
                raise ValueError(f"{label} must be a positive integer.") from exc
            if value <= 0:
                raise ValueError(f"{label} must be a positive integer.")
            values[key] = value
        if int(values["startPairs"]) > int(values["maxPairs"]):
            raise ValueError("Starting IED pairs must not exceed maximum IED pairs.")
        if int(values["maxPairs"]) > 1000:
            raise ValueError("Maximum IED pairs must not exceed 1000.")
        if int(values["runs"]) > 10000:
            raise ValueError("Runs per pair count must not exceed 10000.")
        values["ttClass"] = self.sweep_tt_class.get()
        return values

    def _set_status(self, text: str, color: str):
        self.status_text.set(text.upper())
        self.status_dot.configure(text_color=color)

    def _append_log(self, text: str, clear: bool = False):
        self.log_box.configure(state="normal")
        if clear:
            self.log_box.delete("1.0", "end")
        self.log_box.insert("end", text)
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _wsl_command(self, script: str, *arguments: str) -> list[str]:
        if IS_WINDOWS:
            return ["wsl.exe", "--cd", str(PROJECT_ROOT), "bash", script, *arguments]
        return ["bash", script, *arguments]

    def _start_process(self, command: list[str], kind: str, run_dir: Path | None = None):
        if self.process is not None and self.process.poll() is None:
            messagebox.showinfo("Busy", "Another operation is already running.", parent=self.root)
            return
        self.process_kind = kind
        self.process_dir = run_dir
        if kind == "running":
            self.current_run_dir = run_dir
        elif kind == "sweeping":
            self.current_sweep_dir = run_dir
        self.tabs.set("Run & Logs")
        self._append_log(f"$ {' '.join(command)}\n\n", clear=True)
        self._set_status(kind, IPADOS_ORANGE)
        self.cancel_button.configure(state="normal")
        self.run_button.configure(state="disabled")
        self.sweep_button.configure(state="disabled")
        self.install_button.configure(state="disabled")
        self.check_button.configure(state="disabled")

        try:
            self.process = subprocess.Popen(
                command, cwd=PROJECT_ROOT, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                errors="replace", bufsize=1,
                creationflags=subprocess.CREATE_NO_WINDOW if IS_WINDOWS else 0,
            )
        except (OSError, FileNotFoundError) as exc:
            self._operation_finished(127, f"Could not start the command: {exc}")
            return

        threading.Thread(target=self._read_process, daemon=True).start()

    def _read_process(self):
        assert self.process is not None
        assert self.process.stdout is not None
        for line in self.process.stdout:
            self.events.put(("line", line))
        return_code = self.process.wait()
        self.events.put(("done", return_code))

    def _process_events(self):
        try:
            while True:
                event, payload = self.events.get_nowait()
                if event == "line":
                    self._append_log(str(payload))
                elif event == "done":
                    self._operation_finished(int(payload))
        except queue.Empty:
            pass
        if not self.closing:
            self.root.after(100, self._process_events)

    def _operation_finished(self, return_code: int, forced_message: str = ""):
        kind = self.process_kind
        run_dir = self.process_dir
        self.process_dir = None
        self.process = None
        self.cancel_button.configure(state="disabled")
        self.run_button.configure(state="normal")
        self.sweep_button.configure(state="normal")
        self.install_button.configure(state="normal")
        self.check_button.configure(state="normal")
        if forced_message:
            self._append_log(f"\n{forced_message}\n")
        if return_code == 0:
            self._set_status("ready", IPADOS_GREEN)
            if kind == "running" and run_dir is not None:
                self.load_results(run_dir)
                self.tabs.set("Results")
            elif kind == "sweeping" and run_dir is not None:
                self.load_sweep_results(run_dir)
                self.tabs.set("Capacity Sweep")
            elif kind in {"installing", "checking"}:
                self._append_log("\nOperation completed successfully.\n")
        else:
            self._set_status("failed", IPADOS_RED)
            if kind != "checking":
                messagebox.showerror(
                    "Operation failed",
                    f"{kind.capitalize()} stopped with exit code {return_code}. "
                    "The Run & Logs tab contains the diagnostic output.",
                    parent=self.root,
                )

    def check_installation(self):
        self._start_process(
            self._wsl_command("./scripts/check_installation.sh"), "checking"
        )

    def install_simulator(self):
        if not messagebox.askyesno(
            "Install or repair simulator",
            "This installs Ubuntu build packages, builds Python 2.7 locally, "
            "and compiles ns-3. Continue?",
            parent=self.root,
        ):
            return
        if IS_WINDOWS:
            command = [
                "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", str(PROJECT_ROOT / "install.ps1"), "-SkipGui",
            ]
        else:
            command = ["bash", "./scripts/install_wsl.sh"]
        self._start_process(command, "installing")

    def show_manual_installation(self):
        instructions = f"""MANUAL INSTALLATION — WINDOWS + WSL2

1. Install WSL2 and Ubuntu from an Administrator PowerShell:
   wsl --install -d Ubuntu
   Restart Windows if requested, then complete Ubuntu's first-run setup.

2. Install Python 3.11 or newer from python.org.
   Enable “Add Python to PATH” in the Python installer.

3. Open PowerShell in this repository:
   cd \"{PROJECT_ROOT}\"

4. Create the isolated GUI environment:
   py -3 -m venv .venv
   .\\.venv\\Scripts\\python.exe -m pip install --upgrade pip
   .\\.venv\\Scripts\\python.exe -m pip install -r .\\GUI\\requirements.txt

5. Install dependencies and build ns-3.23 inside WSL2:
   wsl --user root --cd \"{PROJECT_ROOT}\" bash ./scripts/install_wsl.sh

6. Verify the complete installation:
   wsl --cd \"{PROJECT_ROOT}\" bash ./scripts/check_installation.sh

7. Start the application:
   .\\launch_gui.ps1

DIRECT INSTALLATION — UBUNTU / DEBIAN LINUX

1. Open a terminal in the cloned repository.

2. Install Python 3 GUI support:
   sudo apt update
   sudo apt install -y python3 python3-venv python3-tk

3. Create the isolated GUI environment:
   python3 -m venv .venv
   .venv/bin/python -m pip install --upgrade pip
   .venv/bin/python -m pip install -r GUI/requirements.txt

4. Install build dependencies, build Python 2.7, and compile ns-3.23:
   bash scripts/install_wsl.sh

5. Verify the simulator:
   bash scripts/check_installation.sh

6. Start the Linux GUI:
   .venv/bin/python GUI/halow_goose_gui.py

The simulator remains HaLow-only, Layer 2, pure EDCA, and uses no RAW.
Generated build files stay local and are excluded from Git.
"""
        window = ctk.CTkToplevel(self.root)
        window.title("Manual installation")
        window.geometry("900x700+120+90")
        window.minsize(700, 520)
        window.configure(fg_color=IPADOS_BACKGROUND)
        window.transient(self.root)
        window.grab_set()

        card = self._card(window)
        card.pack(fill="both", expand=True, padx=24, pady=24)
        ctk.CTkLabel(
            card, text="Manual installation", text_color=IPADOS_LABEL,
            font=self._font(22, "bold", display=True),
        ).pack(anchor="w", padx=20, pady=(20, 3))
        ctk.CTkLabel(
            card, text="Use these steps when the automatic installer is unavailable.",
            text_color=IPADOS_SECONDARY_LABEL, font=self._font(10),
        ).pack(anchor="w", padx=20, pady=(0, 12))
        text = ctk.CTkTextbox(
            card, fg_color="#111113", text_color="#d1d1d6", corner_radius=12,
            font=ctk.CTkFont(family="Cascadia Mono", size=11), wrap="word",
        )
        text.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        text.insert("1.0", instructions)
        text.configure(state="disabled")

        actions = ctk.CTkFrame(card, fg_color="transparent")
        actions.pack(fill="x", padx=16, pady=(0, 16))
        ctk.CTkButton(
            actions, text="Copy instructions", command=lambda: self._copy_text(instructions),
            height=40, corner_radius=13, fg_color=IPADOS_BLUE,
            hover_color=IPADOS_BLUE_PRESSED, font=self._font(11, "bold"),
        ).pack(side="left")
        ctk.CTkButton(
            actions, text="Exit", command=window.destroy, width=90, height=40,
            corner_radius=13, fg_color=IPADOS_TERTIARY_BACKGROUND,
            hover_color="#48484a", font=self._font(11, "bold"),
        ).pack(side="right")

    def _copy_text(self, text: str):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update_idletasks()

    def run_simulation(self):
        try:
            config = self._configuration()
        except ValueError as exc:
            messagebox.showerror("Invalid configuration", str(exc), parent=self.root)
            return

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        run_name = f"{stamp}_n{int(config['nPairs'])}_runs{int(config['runs'])}"
        run_dir = RUNS_DIR / run_name
        run_dir.mkdir(parents=True, exist_ok=False)
        with (run_dir / "scenario_configuration.json").open("w", encoding="utf-8") as stream:
            json.dump(config, stream, indent=2)

        relative_run = run_dir.relative_to(PROJECT_ROOT).as_posix()
        arguments = ["--scenario-dir", relative_run, f"--runs={int(config['runs'])}"]
        arguments.append(f"--simTime={format_number(config['simTime'])}")
        for spec in FIELD_SPECS:
            if spec.key in {"simHours", "runs"}:
                continue
            arguments.append(f"--{spec.key}={format_number(config[spec.key])}")
        for key in ("enableGooseEvents", "enableSv", "enablePtp"):
            arguments.append(f"--{key}={str(bool(config[key])).lower()}")
        self.run_path_text.set(str(run_dir))
        self._start_process(
            self._wsl_command("./scripts/run_scenario.sh", *arguments),
            "running", run_dir,
        )

    def run_capacity_sweep(self):
        try:
            fixed_config = self._configuration()
            sweep_config = self._sweep_configuration()
        except ValueError as exc:
            messagebox.showerror("Invalid sweep configuration", str(exc), parent=self.root)
            return
        if not bool(fixed_config["enableGooseEvents"]):
            messagebox.showerror(
                "GOOSE events disabled",
                "Capacity Sweep evaluates event compliance. Enable physical GOOSE events in Configure first.",
                parent=self.root,
            )
            return
        if int(fixed_config["coincidentIeds"]) > int(sweep_config["startPairs"]):
            messagebox.showerror(
                "Too many simultaneous events",
                "Simultaneous GOOSE events cannot exceed the starting IED-pair count.",
                parent=self.root,
            )
            return

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        sweep_name = f"{stamp}_sweep_{sweep_config['ttClass'].lower()}"
        sweep_dir = RUNS_DIR / sweep_name
        sweep_dir.mkdir(parents=True, exist_ok=False)
        capacity_parameters = dict(fixed_config)
        capacity_parameters["runs"] = int(sweep_config["runs"])
        saved_config = {
            "mode": "capacity_sweep",
            "fixedParameters": capacity_parameters,
            "sweep": sweep_config,
        }
        with (sweep_dir / "sweep_configuration.json").open("w", encoding="utf-8") as stream:
            json.dump(saved_config, stream, indent=2)

        relative_sweep = sweep_dir.relative_to(PROJECT_ROOT).as_posix()
        arguments = [
            "--sweep-dir", relative_sweep,
            f"--start-pairs={sweep_config['startPairs']}",
            f"--pair-step={sweep_config['pairStep']}",
            f"--max-pairs={sweep_config['maxPairs']}",
            f"--tt-class={sweep_config['ttClass']}",
            f"--runs={sweep_config['runs']}",
            f"--confirm-levels={sweep_config['confirmLevels']}",
            f"--simTime={format_number(fixed_config['simTime'])}",
        ]
        for spec in FIELD_SPECS:
            if spec.key in {"simHours", "nPairs", "runs"}:
                continue
            arguments.append(f"--{spec.key}={format_number(fixed_config[spec.key])}")
        for key in ("enableGooseEvents", "enableSv", "enablePtp"):
            arguments.append(f"--{key}={str(bool(fixed_config[key])).lower()}")
        self.current_sweep_dir = sweep_dir
        self.sweep_path_text.set(str(sweep_dir))
        self.run_path_text.set(str(sweep_dir))
        self._start_process(
            self._wsl_command("./scripts/run_capacity_campaign.sh", *arguments),
            "sweeping", sweep_dir,
        )

    def cancel_process(self):
        if self.process is None or self.process.poll() is not None:
            return
        if messagebox.askyesno(
            "Cancel operation", "Stop the running operation?", parent=self.root
        ):
            self._append_log("\nCancellation requested...\n")
            self.process.terminate()

    def choose_run(self):
        selected = filedialog.askdirectory(
            title="Select a simulation run", initialdir=RUNS_DIR, parent=self.root
        )
        if selected:
            self.load_results(Path(selected))

    def open_run_folder(self):
        if self.current_run_dir and self.current_run_dir.exists():
            if IS_WINDOWS:
                os.startfile(self.current_run_dir)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", str(self.current_run_dir)])
        else:
            messagebox.showinfo("No run", "Load or complete a run first.", parent=self.root)

    def choose_sweep(self):
        selected = filedialog.askdirectory(
            title="Select a capacity sweep", initialdir=RUNS_DIR, parent=self.root
        )
        if selected:
            self.load_sweep_results(Path(selected))

    def open_sweep_folder(self):
        if self.current_sweep_dir and self.current_sweep_dir.exists():
            if IS_WINDOWS:
                os.startfile(self.current_sweep_dir)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", str(self.current_sweep_dir)])
        else:
            messagebox.showinfo(
                "No sweep", "Load or complete a capacity sweep first.", parent=self.root
            )

    def load_sweep_results(self, sweep_dir: Path):
        levels_file = sweep_dir / "sweep_levels.csv"
        result_file = sweep_dir / "sweep_result.txt"
        if not levels_file.exists() or not result_file.exists():
            messagebox.showerror(
                "Incomplete sweep",
                "The selected directory does not contain sweep_levels.csv and sweep_result.txt.",
                parent=self.root,
            )
            return
        try:
            with levels_file.open("r", encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            result = {}
            for line in result_file.read_text(encoding="utf-8").splitlines():
                if "=" in line:
                    key, value = line.split("=", 1)
                    result[key] = value
        except (OSError, csv.Error, ValueError) as exc:
            messagebox.showerror("Read failed", str(exc), parent=self.root)
            return
        if not rows:
            messagebox.showerror("Empty sweep", "The sweep contains no tested loads.", parent=self.root)
            return

        self.current_sweep_dir = sweep_dir
        self.sweep_path_text.set(str(sweep_dir))
        tt_class = result.get("tt_class", "TT")
        if result.get("stop_reason") == "confirmed_zero":
            pairs = int(result["stop_pairs"])
            levels = result.get("confirm_levels", "1")
            self.sweep_result_text.set(
                f"Confirmed zero {tt_class}-compliant messages at {pairs} pairs "
                f"({pairs * 2} total IEDs) after {levels} consecutive loads."
            )
        else:
            last_pairs = int(rows[-1]["pair_count"])
            self.sweep_result_text.set(
                f"No confirmed zero for {tt_class} through {last_pairs} pairs "
                f"({last_pairs * 2} total IEDs)."
            )

        x_values = [int(row["total_ieds"]) for row in rows]
        y_values = [float(row["event_compliance_percent"]) for row in rows]
        zero_x = [
            int(row["total_ieds"]) for row in rows
            if row.get("all_runs_zero", row.get("all_seeds_zero")) == "1"
        ]
        self.sweep_axis.clear()
        self._style_axis(self.sweep_axis, f"{tt_class} message compliance by system size")
        self.sweep_axis.plot(
            x_values, y_values, color=IPADOS_BLUE, marker="o", linewidth=2,
            markersize=5, label="Pooled message compliance",
        )
        if zero_x:
            self.sweep_axis.scatter(
                zero_x, [0.0] * len(zero_x), color=IPADOS_RED, marker="X", s=70,
                label="All runs zero", zorder=4,
            )
        self.sweep_axis.set_xlabel("Total communicating IEDs (publishers + subscribers)")
        self.sweep_axis.set_ylabel("Compliant messages (%)")
        self.sweep_axis.set_ylim(-3, 103)
        self.sweep_axis.legend(
            facecolor="#111113", edgecolor=IPADOS_SEPARATOR,
            labelcolor=IPADOS_LABEL, fontsize=8, loc="best",
        )
        self.sweep_canvas.draw_idle()

        lines = [
            "Pairs  Total IEDs  Messages       Compliance  All runs zero",
            "─────  ──────────  ─────────────  ──────────  ──────────────",
        ]
        for row in rows:
            messages = f"{row['event_compliant']}/{row['event_total']}"
            zero_value = row.get("all_runs_zero", row.get("all_seeds_zero"))
            zero = "yes" if zero_value == "1" else "no"
            lines.append(
                f"{int(row['pair_count']):>5}  {int(row['total_ieds']):>10}  "
                f"{messages:>13}  {float(row['event_compliance_percent']):>9.2f}%  {zero:>14}"
            )
        self.sweep_table.configure(state="normal")
        self.sweep_table.delete("1.0", "end")
        self.sweep_table.insert("end", "\n".join(lines))
        self.sweep_table.configure(state="disabled")

    def load_results(self, run_dir: Path):
        event_file = run_dir / "events.csv"
        tt_file = run_dir / "tt_compliance.csv"
        stream_file = run_dir / "stream_metrics.csv"
        if not event_file.exists() or not tt_file.exists():
            messagebox.showerror(
                "Incomplete run",
                "The selected directory does not contain events.csv and tt_compliance.csv.",
                parent=self.root,
            )
            return
        try:
            with event_file.open("r", encoding="utf-8", newline="") as stream:
                events = list(csv.DictReader(stream))
            with tt_file.open("r", encoding="utf-8", newline="") as stream:
                tt_rows = list(csv.DictReader(stream))
            if stream_file.exists():
                with stream_file.open("r", encoding="utf-8", newline="") as stream:
                    stream_rows = list(csv.DictReader(stream))
            else:
                stream_rows = []
        except (OSError, csv.Error) as exc:
            messagebox.showerror("Read failed", str(exc), parent=self.root)
            return

        self.current_run_dir = run_dir
        self.run_path_text.set(str(run_dir))
        self.results_path.set(str(run_dir))
        delivered = [row for row in events if row.get("delivered") == "1"]
        latencies = [float(row["latency_ms"]) for row in delivered if row.get("latency_ms")]
        recovered = sum(row.get("recovered_via_retransmission") == "1" for row in delivered)
        reliability = 100.0 * len(delivered) / len(events) if events else 0.0

        self.summary_values["events"].set(f"{len(delivered)} / {len(events)}")
        self.summary_values["reliability"].set(f"{reliability:.2f}%")
        self.summary_values["median"].set(
            f"{statistics.median(latencies):.3f} ms" if latencies else "—"
        )
        self.summary_values["maximum"].set(
            f"{max(latencies):.3f} ms" if latencies else "—"
        )
        self.summary_values["recovered"].set(str(recovered))
        self._draw_results(delivered, tt_rows)
        self._write_tt_table(tt_rows, stream_rows)

    def _draw_results(self, delivered: list[dict[str, str]], tt_rows: list[dict[str, str]]):
        self.latency_axis.clear()
        self.tt_axis.clear()
        self._style_axis(self.latency_axis, "First-valid-copy latency by event")
        self._style_axis(self.tt_axis, "IEC 61850 transfer-time compliance")

        plotted_latencies: list[float] = []
        for kind, color, marker, label in (
            ("independent", IPADOS_BLUE, "o", "Independent"),
            ("coincident", IPADOS_ORANGE, "s", "Coincident"),
        ):
            points = [row for row in delivered if row.get("event_type") == kind]
            x_values = [delivered.index(row) + 1 for row in points]
            y_values = [float(row["latency_ms"]) for row in points]
            plotted_latencies.extend(y_values)
            if points:
                self.latency_axis.scatter(
                    x_values, y_values, color=color, marker=marker, s=34,
                    label=label, edgecolors="none", zorder=3,
                )
        if plotted_latencies:
            maximum = max(plotted_latencies)
            self.latency_axis.axhline(
                maximum, color=IPADOS_RED, linestyle="--", linewidth=1.0,
                label=f"Maximum {maximum:.3f} ms",
            )
            if min(plotted_latencies) > 0:
                self.latency_axis.set_yscale("log")
            self.latency_axis.legend(
                facecolor="#111113", edgecolor=IPADOS_SEPARATOR,
                labelcolor=IPADOS_LABEL, fontsize=8, loc="best",
            )
        else:
            self.latency_axis.text(
                0.5, 0.5, "No delivered events", transform=self.latency_axis.transAxes,
                color=IPADOS_TERTIARY_LABEL, ha="center", va="center",
            )
        self.latency_axis.set_xlabel("Delivered event index")
        self.latency_axis.set_ylabel("Latency (ms, log scale)")

        classes = [row["tt_class"] for row in tt_rows]
        percentages = [float(row["event_compliance_percent"]) for row in tt_rows]
        colors = [IPADOS_BLUE if name != "TT0" else IPADOS_TERTIARY_LABEL for name in classes]
        bars = self.tt_axis.bar(classes, percentages, color=colors, width=0.68)
        self.tt_axis.set_ylim(0, 108)
        self.tt_axis.set_xlabel("Transfer-time class")
        self.tt_axis.set_ylabel("Compliant events (%)")
        for bar, value in zip(bars, percentages):
            self.tt_axis.text(
                bar.get_x() + bar.get_width() / 2, min(value + 2.2, 103),
                f"{value:.1f}", ha="center", va="bottom",
                color=IPADOS_LABEL, fontsize=7,
            )
        self.plot_canvas.draw_idle()

    def _write_tt_table(
        self, rows: list[dict[str, str]], stream_rows: list[dict[str, str]]
    ):
        lines = ["Class  Limit     Events       IEDs", "─────  ────────  ───────────  ───────────"]
        for row in rows:
            deadline = row.get("deadline_ms", "")
            limit = f"{deadline} ms" if deadline and not deadline.startswith(">") else deadline
            event_value = (
                f"{row.get('event_compliant', '')}/{row.get('event_total', '')} "
                f"({float(row.get('event_compliance_percent', 0)):.1f}%)"
            )
            if row.get("publisher_ieds_tested"):
                ied_value = (
                    f"{row.get('publisher_ieds_compliant', '')}/"
                    f"{row.get('publisher_ieds_tested', '')} "
                    f"({float(row.get('ied_compliance_percent', 0)):.1f}%)"
                )
            else:
                ied_value = "descriptive"
            lines.append(f"{row['tt_class']:<5}  {limit:<8}  {event_value:<11}  {ied_value}")
        lines.extend((
            "", "TT0 is a late-delivery bin, not a passing class.",
            "Undelivered events fail every TT1–TT6 deadline.",
        ))
        if stream_rows:
            lines.extend((
                "", "Per-flow frame response",
                "Type   Flow  Received       Max latency    TT6",
                "─────  ────  ─────────────  ─────────────  ───",
            ))
            for row in stream_rows:
                received = f"{row.get('frames_received', '')}/{row.get('frames_sent', '')}"
                maximum = row.get("max_latency_us", "")
                max_text = f"{float(maximum):.3f} µs" if maximum else "—"
                tt6 = "pass" if row.get("tt6_compliant") == "1" else "fail"
                lines.append(
                    f"{row.get('message_type', ''):<5}  {row.get('flow_id', ''):>4}  "
                    f"{received:<13}  {max_text:<13}  {tt6}"
                )
        self.tt_text.configure(state="normal")
        self.tt_text.delete("1.0", "end")
        self.tt_text.insert("end", "\n".join(lines))
        self.tt_text.configure(state="disabled")

    def close(self):
        if self.closing:
            return
        if self.process is not None and self.process.poll() is None:
            if not messagebox.askyesno(
                "Exit", "An operation is running. Stop it and exit?", parent=self.root
            ):
                return
            self.process.terminate()
        self.closing = True
        self.root.destroy()


def self_test() -> int:
    defaults = load_defaults()
    missing = [path for path in (
        PROJECT_ROOT / "simulator" / "scratch" / "iec61850-goose-edca.cc",
        PROJECT_ROOT / "simulator" / "scratch" / "iec61850-traffic-model.h",
        PROJECT_ROOT / "scripts" / "install_wsl.sh",
        PROJECT_ROOT / "scripts" / "run_simulation.sh",
        PROJECT_ROOT / "scripts" / "run_scenario.sh",
        PROJECT_ROOT / "scripts" / "run_capacity_campaign.sh",
        PROJECT_ROOT / "scripts" / "aggregate_results.py",
    ) if not path.exists()]
    if missing:
        print("Missing project files:", *missing, sep="\n- ", file=sys.stderr)
        return 1
    print(f"GUI self-test passed ({len(defaults)} defaults, project={PROJECT_ROOT})")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true", help="validate files without opening a window")
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    if os.name != "nt":
        print("The GUI is intended for Windows with WSL2.", file=sys.stderr)
        return 2
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    root = ctk.CTk(fg_color=IPADOS_BACKGROUND)
    SimulatorGui(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

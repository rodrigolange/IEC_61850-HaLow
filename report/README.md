# IEEE conference report

`main.tex` is a compact IEEE conference work-in-progress paper. The generated
`main.pdf` is intentionally limited to three pages in the current revision.
It contains no Introduction or Conclusion section.

Build on Windows from this directory:

```powershell
latexmk -pdf -interaction=nonstopmode -halt-on-error main.tex
```

Clean auxiliary files while retaining the PDF:

```powershell
latexmk -c main.tex
```

The results tables and plots summarize the 12 runs in
`../IEEE-802.11ah-ns-3/results/tt_campaign/final/`: 5, 10, 20, and 40
publisher--subscriber pairs, each with seeds 1--3. Re-run the campaign before
changing run duration, seed set, PHY, MAC, topology, or traffic settings.

The paper models IEEE 802.11ah HaLow exclusively on both sensor--AP and
AP--actuator hops. Its results section plots every TT0--TT6 class and includes
a separate table of class meanings and transfer-time requirements. The latency
plot uses milliseconds on a logarithmic axis, overlays every TT1--TT6 limit,
and distinguishes median, 95th-percentile, and maximum latency. A second table
reports strict publisher-IED compliance as passed/tested trials.

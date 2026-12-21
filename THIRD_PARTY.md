# Third-party software

The `simulator/` directory is derived from the imec-idlab IEEE 802.11ah ns-3
fork, which is based on ns-3.23. Its upstream license, authorship, and notices
are preserved in that directory, including `simulator/LICENSE` and
`simulator/AUTHORS`.

The installer downloads and locally builds CPython 2.7.18 solely because the
legacy waf scripts require Python 2. CPython is not committed to this
repository and retains its own license.

The Windows GUI uses CustomTkinter and Matplotlib, installed into the local
`.venv` from `GUI/requirements.txt`.

The project paper uses IEEEtran and other TeX Live packages under their
respective licenses.


# LITHOS-VERITAS (Day 1 Scaffold)

**When Tokens Mislead: Physical Energy-Aware Neural–Symbolic Allocation for Low-Bit Formal Reasoning**

This is the executable Day 1 scaffold for hardware qualification, NVML/RAPL telemetry (Evidence Level `E1`), isolated Lean verification, and the E00 feasibility pilot.

## Quickstart (Ubuntu RTX 4080 SUPER Workstation)

```bash
# 1. Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 2. Install editable package with telemetry and dev dependencies
pip install -e ".[telemetry,dev]"

# 3. Run Day 1 hardware & Lean preflight qualification
veritas-preflight --config configs/hardware.yaml --output experiments/E00/preflight_report.json

# 4. Run automated unit and negative-control tests
pytest -v

# 5. Run E00 pilot dry-run (checks configuration, telemetry E1 readiness, and Lean availability)
veritas-pilot --config configs/e00_pilot.yaml --dry-run
```

## RAPL Permissions Note

If `/sys/class/powercap/intel-rapl:*/energy_uj` is unreadable by your user, configure a narrowly scoped `udev` rule or a privileged read-only collector rather than running inference or Lean verification as `root`.

## Repository Layout

- `RESEARCH_CHARTER.md`, `EXPERIMENT_PROTOCOL.md`, `DECISION_REGISTER.md`, `LITERATURE_REGISTER.md` — Frozen governance and protocol records.
- `configs/` — Hardware and E00 pilot configurations.
- `src/veritas/` — Core Day 1 modules (`preflight.py`, `telemetry.py`, `inference.py`, `verifier.py`, `pilot.py`).
- `formal/` — Lean 4 toolchain and Lake project for isolated verification.
- `tests/` — Telemetry, verifier, and negative-control test suites.
- `experiments/E00/` — Output directory for Day 1 preflight and pilot artifacts.


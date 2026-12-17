# LITHOS-VERITAS — Experiment Protocol

**Status:** Frozen v1.0  
**Primary Platform:** Ubuntu workstation with NVIDIA RTX 4080 SUPER (16 GiB VRAM)

## 1. Evidence Levels

| Level | Instrumentation | Permitted Use |
|-------|----------------|---------------|
| `E0` | Runtime, tokens, proof outcomes | Software development and functional checks |
| `E1` | NVML + RAPL component telemetry | Day 1 qualification, E00 pilot, controller calibration |
| `E2` | External AC meter + NVML + RAPL | Primary scientific energy claims (`E01`–`E05`) |

Energy accounting relationship:
$$E_{\mathrm{wall}} = E_{\mathrm{GPU}} + E_{\mathrm{CPU}} + E_{\mathrm{residual}}$$

Whole-system gross energy is the primary metric; idle-adjusted energy is reported as a sensitivity analysis.

## 2. Primary & Supporting Endpoints

- **Primary Endpoint:** Normalised Area Under the Energy–Coverage Curve ($\mathrm{AUEC}_m$) over a preregistered budget interval $[B_{\min}, B_{\max}]$ with paired task-level bootstrap confidence intervals.
- **Supporting Endpoint:** Energy Per Verified Solution ($\mathrm{EPVS}_m$). Undefined if 0 tasks are solved.
- **Cost-Proxy Ranking Analysis:** Compare rankings induced by generated tokens, total inference tokens, wall-clock time, Lean heartbeats, component energy, and whole-system joules using Kendall's $\tau$ and uncertainty-aware inversion analysis.

## 3. Causal Experiment Design

One shared JEVAS controller implementation with identical action space, success estimator, state abstraction (`diagnostic class × attempt bucket (0, 1, 2+)`), constraints, and tie-breaking. Only the action-ranking cost function changes across policies. Symbolic actions receive a defined nonzero proxy cost.

## 4. 10-Week Critical Path

| Week | Deliverable | Hard Gate |
|------|------------|-----------|
| 1 | E00: 50-problem feasibility pilot (E1) | Model & Lean compatibility |
| 2 | E01: Whole-system energy calibration (E2) | Valid measurement protocol |
| 3 | E02: Baselines & preregistration | Frozen evaluation design |
| 4 | JEVAS estimator & controller | No test-set leakage |
| 5 | Development experiments | End-to-end functional search |
| 6 | E03: Primary iso-energy runs | Valid evidence records |
| 7 | Complete main experiments | Primary results available |
| 8 | E04: Ablations & negative controls | Integrity checks completed |
| 9 | E05: Repeatability & manuscript | Research freeze |
| 10 | Paper, artifact & local CLI/viewer | Reproducible release |


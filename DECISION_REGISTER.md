# LITHOS-VERITAS — Decision Register

All protocol-freeze decisions and reviewer constraint resolutions are recorded here.

| ID | Component | Locked Decision | Rationale |
|----|-----------|----------------|-----------|
| DR-001 | Research foundation | Extend *The Efficiency Misnomer* (Dehghani et al., 2022) into energy-constrained neural–symbolic reasoning | Grounds cost-proxy inversion in prior ML efficiency literature |
| DR-002 | Primary endpoint | $\mathrm{AUEC}$ over preregistered per-problem energy budgets | Avoids single-budget cherry-picking; paired bootstrap across tasks |
| DR-003 | Energy measurement | Calibrated component telemetry (E1) validated against aggregate AC measurements (E2) | Allows Day 1 start while protecting final scientific validity |
| DR-004 | State abstraction | `diagnostic_class × attempt_bucket (0, 1, 2+)` | Tractable state space for calibrated development estimator |
| DR-005 | Sparse estimator cells | Hierarchical backoff or regularised logistic regression | Prevents unstable probability estimates in rare states |
| DR-006 | Controller | Interpretable greedy policy (`P(success|s,a) / (E(s,a) + eps)`); no optimality claim | Transparent causal comparison across cost functions |
| DR-007 | Causal isolation | Single shared JEVAS controller; interchangeable cost functions; nonzero symbolic proxy cost | Isolates cost-function effect without implementation confounders |
| DR-008 | Evaluation boundary | Fixed per-problem energy budgets; adaptive policies executed separately per budget | Cleanly separates intra-problem allocation from corpus routing |
| DR-009 | Hardware residency | No silent CPU offloading; 7B BF16 excluded by default on 16 GiB VRAM | Preserves controlled precision comparisons |
| DR-010 | Ternary comparison | Conditional systems-level evaluation (Track B) | Native ternary architectures are not controlled quantisation variants |
| DR-011 | Lean verification | Persistent server for search; fresh isolated process + axiom audit + artifact hash for final acceptance | Balances search throughput with strict soundness |
| DR-012 | Product scope | Functional CLI and lightweight local results viewer after research freeze | Keeps product work off the 10-week research critical path |
| DR-013 | External power meter | Not yet procured on Day 1; begin E00 at E1 (NVML + RAPL) | Main E01/E03 energy claims remain gated on E2 meter delivery |


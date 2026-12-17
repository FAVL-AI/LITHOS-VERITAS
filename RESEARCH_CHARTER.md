# LITHOS-VERITAS — Research Charter

**Proposed Paper Title:** *When Tokens Mislead: Physical Energy-Aware Neural–Symbolic Allocation for Low-Bit Formal Reasoning*  
**Project Name:** LITHOS-VERITAS  
**Algorithm:** JEVAS — Joint Energy-aware Verifier-Assisted Search  
**Research Deadline:** 25 February 2027  
**Duration:** 10 weeks  

## Research Question

> Do conventional computational cost proxies misrepresent the efficiency of low-bit formal reasoning systems, and can joint physical-energy-aware allocation improve verified mathematical reasoning under fixed per-problem energy budgets?

## Core Contributions

1. **Cost-Proxy Ranking Inversion (Primary):** Determine whether token-, FLOP-, time-, or heartbeat-efficient strategies are genuinely energy-efficient under physical measurement.
2. **JEVAS Allocation Algorithm (Primary):** Optimise neural generation, symbolic computation, and diagnostic recovery jointly using a single controller with interchangeable cost functions.
3. **Low-Bit Precision Frontier (Primary):** Establish when native ternary, INT4, INT8, and BF16 models are competitive on verified formal reasoning.
4. **Reproducible Evaluation Framework (Supporting):** Open, artifact-hashed evaluation harness.
5. **Functional Local Application (Secondary):** CLI and lightweight local results viewer (deferred until after research freeze).

## Non-Negotiable Engineering Rules

- No synthetic experimental results.
- No silent CPU offloading in controlled GPU experiments.
- No held-out test-set tuning.
- No unmeasured model-switching overhead.
- No claims of SOTA before comparative evidence.
- No dashboard development before the research freeze.
- No generated Lean execution outside the restricted verification environment.


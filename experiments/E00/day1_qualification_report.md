# LITHOS-VERITAS — Day 1 / Phase 0.2 Qualification Report

**Timestamp (UTC):** 2026-12-17T22:37:57Z  
**Evidence Level Achieved:** `E0` (Strict `E1` requires both NVML and RAPL; `E2` requires external AC meter)  
**E00 Experimental Readiness:** `BLOCKED`

## Qualification Gates

| Gate | Status | Observed Evidence |
|---|---|---|
| `hardware_identification` | `PASS` | `Intel(R) Core(TM) i7-14700K`, `ASUSTeK PRIME Z790-P WIFI` (BIOS `1825`), `Ubuntu 22.04.5 LTS` |
| `gpu_discovery` | `PASS` | `NVIDIA GeForce RTX 4080 SUPER` (`16376 MiB` VRAM) |
| `nvml_telemetry` | `PASS` | Operational via `nvidia-smi` / NVML |
| `rapl_domain_discovery` | `PASS` | 2 domains discovered (`1` top-level `package-0`, `1` nested `core` excluded from sum) |
| `rapl_energy_readings` | `BLOCKED` | `Permission denied` on `/sys/class/powercap/intel-rapl*/energy_uj` |
| `storage_capacity` | `BLOCKED` | `65.81 GiB` free of `915.32 GiB` (`87.7%` used; below `100.0 GiB` minimum) |
| `lean_installation` | `BLOCKED` | `elan`, `lean`, `lake` not found on `PATH` or `~/.elan/bin` |
| `lean_verification_smoke_test` | `NOT_TESTED` | Pending Lean 4 installation |
| `cooling_telemetry` | `OPTIONAL` | `1e71:300c NZXT Kraken Elite` detected via USB; `liquidctl` not installed |
| `psu_identification` | `OPTIONAL` | Pending physical label inspection |
| `external_power_instrumentation` | `BLOCKED` | External AC meter not yet procured (gates `E2`, not `E00` at `E1`) |
| `e00_experimental_readiness` | `BLOCKED` | Blocked on `rapl_energy_readings`, `storage_capacity`, `lean_installation` |

## Phase 0.2 Measured Evidence

- **Automated Test Suite:** `PYTHONPATH=src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -v` — **30 passed** in `0.16s`.
- **Storage Audit (`storage_audit.json`):** Largest caches in `~/.cache`: `uv` (`30.45 GiB`), `pip` (`3.903 GiB`), `finmesh-mutations` (`1.845 GiB`), `navfm-ci-repair-venvs` (`1.782 GiB`), `codex-runtimes` (`1.644 GiB`), `pnpm` (`1.240 GiB`). Cleaning `uv` + `pip` caches alone (`~34.35 GiB`) would bring free space above `100 GiB`.
- **Telemetry Smoke (`telemetry_smoke.json`, `telemetry_smoke.csv`):**
  - `idle` (`1.044s`): GPU `9.9532 J`, peak `34°C`, `936 MiB`, `15.32 Hz`, `cpu_energy_j: null`, `evidence_level: E0`
  - `cpu_dominant` (`1.063s`): GPU `10.3817 J`, peak `34°C`, `937 MiB`, `10.35 Hz`, `cpu_energy_j: null`, `evidence_level: E0`
  - `gpu_dominant` (`2.985s`, CUDA FP16 matmul): GPU `79.7901 J`, peak `36°C`, `1267 MiB`, `13.40 Hz`, `cpu_energy_j: null`, `evidence_level: E0`

## Exact Outstanding P0 Blockers Before E00

1. **Storage capacity (`65.81 GiB` free < `100.0 GiB` minimum):** Authorise cleanup of `~/.cache/uv` (`30.45 GiB`) / `~/.cache/pip` (`3.90 GiB`) or add dedicated NVMe storage.
2. **RAPL permissions (`Permission denied`):** Configure a narrowly scoped privileged collector (`veritas.rapl_collector`) or read-only `udev`/group rule for `/sys/class/powercap/intel-rapl*/energy_uj`.
3. **Lean 4 toolchain (`elan`/`lean`/`lake` missing):** Install Elan (`sh /tmp/elan-init.sh --default-toolchain none`) and pin the benchmark-compatible Lean 4 toolchain.

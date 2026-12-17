# LITHOS-VERITAS — Day 1 Qualification Report

**Timestamp (UTC):** 2026-12-17T22:08:17Z  
**Evidence Level Achieved:** `E0` (Strict `E1` requires both NVML and RAPL; `E2` requires external AC meter)  
**E00 Experimental Readiness:** `BLOCKED`

## Qualification Gates

| Gate | Status | Observed Evidence |
|---|---|---|
| `hardware_identification` | `PASS` | `Intel(R) Core(TM) i7-14700K`, `ASUSTeK PRIME Z790-P WIFI` (BIOS `1825`), `Ubuntu 22.04.5 LTS` |
| `gpu_discovery` | `PASS` | `NVIDIA GeForce RTX 4080 SUPER` (`16376 MiB` VRAM) |
| `nvml_telemetry` | `PASS` | Operational via `nvidia-smi` / NVML |
| `rapl_domain_discovery` | `PASS` | 2 domains discovered (`1` top-level package, `1` nested subdomain) |
| `rapl_energy_readings` | `BLOCKED` | `Permission denied` on `/sys/class/powercap/intel-rapl*/energy_uj` |
| `storage_capacity` | `BLOCKED` | `65.77 GiB` free of `915.32 GiB` (below `100.0 GiB` minimum) |
| `lean_installation` | `BLOCKED` | `elan`, `lean`, `lake` not found on `PATH` |
| `lean_verification_smoke_test` | `NOT_TESTED` | Pending Lean 4 installation |
| `cooling_telemetry` | `OPTIONAL` | `1e71:300c NZXT Kraken Elite` detected via USB; `liquidctl` not installed |
| `psu_identification` | `OPTIONAL` | Pending physical label inspection |
| `external_power_instrumentation` | `BLOCKED` | External AC meter not yet procured (gates `E2`, not `E00` at `E1`) |
| `e00_experimental_readiness` | `BLOCKED` | Blocked on `rapl_energy_readings`, `storage_capacity`, `lean_installation` |

## Automated Test Suite

- `PYTHONPATH=src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -v`: **25 passed** in `0.13s`.

## Exact Outstanding P0 Blockers Before E00

1. **Storage capacity (`65.77 GiB` free < `100.0 GiB` minimum):** Inspect disk usage and free space safely without deleting research assets.
2. **RAPL permissions (`Permission denied`):** Configure a narrowly scoped privileged telemetry collector or `udev` rule for `/sys/class/powercap/intel-rapl*/energy_uj`.
3. **Lean 4 toolchain (`elan`/`lean`/`lake` missing):** Install Elan and pin the required Lean 4 version for `formal/lean-toolchain`.

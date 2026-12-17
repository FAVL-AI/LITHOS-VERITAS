# LITHOS-VERITAS — Observed Workstation Hardware Profile (Day 1)

**Audit Timestamp (UTC):** 2026-12-17T22:04:17Z  
**Status:** Partially qualified (non-privileged inspection + `veritas.preflight`)

## Confirmed Components (Directly Observed)

| Component | Observed Value | Source |
|---|---|---|
| OS & Kernel | Ubuntu 22.04.5 LTS (`6.8.0-149-generic`) | `/etc/os-release`, `uname -r` |
| CPU | Intel(R) Core(TM) i7-14700K (20 cores, 28 threads) | `lscpu` |
| Motherboard | ASUSTeK COMPUTER INC. `PRIME Z790-P WIFI` (Rev 1.xx, BIOS `1825`) | `/sys/class/dmi/id/*` |
| GPU | NVIDIA GeForce RTX 4080 SUPER (`16376 MiB` VRAM, `320.00 W` limit) | `nvidia-smi` |
| NVIDIA Driver | `580.178.04` | `nvidia-smi` |
| RAM | `31Gi` total (`free -h`) | `free -h` |
| Storage | `Lexar SSD NM610PRO 1TB` (`931.5G` NVMe; `916G` `/` with `66G` free / 93% used) | `lsblk`, `df -h` |
| Liquid Cooler | `NZXT NZXT Kraken Elite` (`1e71:300c`) + 2× NZXT RGB Controllers (`1e71:2021`, `1e71:2012`) | `lsusb` |
| CPU Energy (RAPL) | 2 domains found (`intel-rapl:0`, `intel-rapl:0:0`), currently `Permission denied` (`-r--------`) | `veritas.preflight` |
| GPU Energy (NVML) | Available (`evidence_level: E1`) | `veritas.preflight` |
| Lean 4 Toolchain | `elan`, `lean`, `lake` not found on `PATH` | `veritas.preflight` |

## Pending Physical / Privileged Inspection

- **PSU:** Manufacturer, model, wattage, and 80 PLUS efficiency rating (physical label inspection; `dmidecode -t 39` rarely populated on consumer ATX PSUs).
- **RAM DIMM details:** Speed/timings/slots (`sudo dmidecode -t memory`).
- **Cooler telemetry:** Coolant temp / pump RPM (`sudo apt install -y liquidctl && sudo liquidctl status`).
- **RAPL access:** Configure a narrowly scoped `udev` rule or read-only collector for `/sys/class/powercap/intel-rapl*/energy_uj`.
- **Disk headroom:** Only `66 GiB` free on `/dev/nvme0n1p2` (93% full); clear space before downloading 4B/7B weights and Mathlib.


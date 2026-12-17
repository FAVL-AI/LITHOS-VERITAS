"""NVML and RAPL energy telemetry with rollover, update-rate, and evidence-level tracking."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import json
import os
from pathlib import Path
import shlex
import subprocess
import threading
import time
from typing import Callable


class EvidenceLevel(str, Enum):
    """Measurement evidence levels defined in EXPERIMENT_PROTOCOL.md."""

    E0 = "E0"  # Functional only: runtime, tokens, proof outcomes
    E1 = "E1"  # Component telemetry: NVML + RAPL
    E2 = "E2"  # Whole-system calibrated: External AC meter + NVML + RAPL

    @property
    def rank(self) -> int:
        return {"E0": 0, "E1": 1, "E2": 2}[self.value]


class EvidenceLevelError(RuntimeError):
    """Raised when an experiment requires a higher evidence level than available."""


def validate_evidence_level(required: EvidenceLevel, available: EvidenceLevel) -> None:
    """Ensure available instrumentation satisfies the required evidence level."""
    if available.rank < required.rank:
        raise EvidenceLevelError(
            f"Experiment requires evidence level {required.value}, "
            f"but only {available.value} is available."
        )


@dataclass(frozen=True)
class RaplDomain:
    """Represents a single Intel/AMD RAPL powercap energy_uj domain."""

    name: str
    energy_path: Path
    max_range_path: Path | None = None
    max_energy_range_uj: int | None = None
    is_subdomain: bool = False
    domain_label: str = ""

    @property
    def is_cpu_package(self) -> bool:
        """True only for top-level CPU package domains (never nested subdomains or psys)."""
        if self.is_subdomain:
            return False
        label = self.domain_label.lower().strip()
        if label in {"core", "uncore", "dram", "psys"}:
            return False
        if label.startswith("package"):
            return True
        # Fallback if sysfs name file was unreadable
        return not self.is_subdomain


def discover_rapl_domains(base_path: Path = Path("/sys/class/powercap")) -> list[RaplDomain]:
    """Discover RAPL energy_uj counters under sysfs powercap (safely following symlinks)."""
    if not base_path.exists():
        return []
    domains: list[RaplDomain] = []
    seen_dirs: set[Path] = set()
    for root, dirs, files in os.walk(base_path, followlinks=True):
        domain_dir = Path(root)
        resolved = domain_dir.resolve()
        if resolved in seen_dirs:
            dirs[:] = []
            continue
        seen_dirs.add(resolved)
        # Prune sysfs back-reference symlinks that cause cycles or huge traversals
        dirs[:] = [
            d
            for d in dirs
            if d not in {"subsystem", "device", "driver", "power"}
            and (domain_dir / d).resolve() not in seen_dirs
        ]
        if "energy_uj" not in files:
            continue
        energy_file = domain_dir / "energy_uj"
        name_file = domain_dir / "name"
        max_range_file = domain_dir / "max_energy_range_uj"
        domain_name = domain_dir.name
        try:
            if name_file.exists():
                domain_name = name_file.read_text(encoding="utf-8").strip() or domain_dir.name
        except OSError:
            pass
        max_range_uj: int | None = None
        try:
            if max_range_file.exists():
                max_range_uj = int(max_range_file.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            max_range_uj = None
        # A domain is a nested subdomain if an ancestor directory (above domain_dir)
        # also contains an energy_uj file, or if its sysfs name has >1 colon (e.g. intel-rapl:0:0).
        dir_name = domain_dir.name
        is_sub = (
            (domain_dir.parent / "energy_uj").exists()
            or dir_name.count(":") > 1
        )
        domains.append(
            RaplDomain(
                name=f"{dir_name}:{domain_name}",
                energy_path=energy_file,
                max_range_path=max_range_file if max_range_file.exists() else None,
                max_energy_range_uj=max_range_uj,
                is_subdomain=is_sub,
                domain_label=domain_name,
            )
        )
    domains.sort(key=lambda d: d.name)
    return domains


def compute_rapl_delta_uj(prev_uj: int, curr_uj: int, max_range_uj: int | None) -> tuple[int, bool]:
    """Compute energy delta in microjoules, handling 32-bit/wraparound counter rollover.

    Returns (delta_uj, rollover_occurred).
    """
    if curr_uj >= prev_uj:
        return curr_uj - prev_uj, False
    if max_range_uj is not None and max_range_uj > prev_uj:
        return (max_range_uj - prev_uj) + curr_uj, True
    raise ValueError(
        f"RAPL counter decreased ({prev_uj} -> {curr_uj}) without valid max_energy_range_uj ({max_range_uj})."
    )


class RaplReader:
    """Reads RAPL domains and tracks deltas, rollovers, and read errors."""

    def __init__(self, domains: list[RaplDomain] | None = None) -> None:
        self.domains = domains if domains is not None else discover_rapl_domains()
        self._last_uj: dict[str, int] = {}
        self.rollover_count = 0
        self.error_count = 0

    def is_readable(self) -> tuple[bool, list[str]]:
        """Check whether all discovered RAPL domains are readable."""
        if not self.domains:
            return False, ["No RAPL domains discovered under /sys/class/powercap"]
        errors: list[str] = []
        for dom in self.domains:
            try:
                int(dom.energy_path.read_text(encoding="utf-8").strip())
            except (OSError, ValueError) as exc:
                errors.append(f"{dom.energy_path}: {exc}")
        return len(errors) == 0, errors

    def sample_delta_uj(self) -> dict[str, int]:
        """Read current counters and return microjoule deltas since the previous call."""
        deltas: dict[str, int] = {}
        for dom in self.domains:
            try:
                curr = int(dom.energy_path.read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                self.error_count += 1
                continue
            prev = self._last_uj.get(dom.name)
            self._last_uj[dom.name] = curr
            if prev is None:
                deltas[dom.name] = 0
                continue
            try:
                delta, rolled = compute_rapl_delta_uj(prev, curr, dom.max_energy_range_uj)
            except ValueError:
                self.error_count += 1
                continue
            if rolled:
                self.rollover_count += 1
            deltas[dom.name] = delta
        return deltas


class SubprocessRaplReader(RaplReader):
    """Reads RAPL counters via a narrowly scoped read-only helper command (e.g. sudo -n).

    Keeps inference, TelemetrySession, and Lean verification unprivileged.
    """

    def __init__(
        self,
        helper_cmd: list[str],
        domains: list[RaplDomain] | None = None,
    ) -> None:
        super().__init__(domains=domains)
        self.helper_cmd = list(helper_cmd)

    def _invoke_helper(self) -> dict[str, int] | None:
        try:
            proc = subprocess.run(
                self.helper_cmd,
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return None
        readings = data.get("readings_uj")
        if not isinstance(readings, dict):
            return None
        return {str(k): int(v) for k, v in readings.items()}

    def is_readable(self) -> tuple[bool, list[str]]:
        if not self.domains:
            return False, ["No RAPL domains discovered under /sys/class/powercap"]
        readings = self._invoke_helper()
        if readings is None:
            return False, [f"Narrowly scoped RAPL helper failed: {shlex.join(self.helper_cmd)}"]
        missing = [d.name for d in self.domains if d.name not in readings]
        if missing:
            return False, [f"RAPL helper missing domains: {', '.join(missing)}"]
        return True, []

    def sample_delta_uj(self) -> dict[str, int]:
        readings = self._invoke_helper()
        if readings is None:
            self.error_count += len(self.domains) or 1
            return {}
        deltas: dict[str, int] = {}
        for dom in self.domains:
            if dom.name not in readings:
                self.error_count += 1
                continue
            curr = readings[dom.name]
            prev = self._last_uj.get(dom.name)
            self._last_uj[dom.name] = curr
            if prev is None:
                deltas[dom.name] = 0
                continue
            try:
                delta, rolled = compute_rapl_delta_uj(prev, curr, dom.max_energy_range_uj)
            except ValueError:
                self.error_count += 1
                continue
            if rolled:
                self.rollover_count += 1
            deltas[dom.name] = delta
        return deltas


@dataclass(frozen=True)
class GpuSnapshot:
    """Single GPU telemetry snapshot."""

    timestamp_ns: int
    name: str
    power_mw: int | None
    total_energy_mj: int | None
    memory_used_mib: int | None
    memory_total_mib: int | None
    temperature_c: int | None
    utilization_pct: int | None = None


class NvmlReader:
    """GPU telemetry reader using nvidia-ml-py (pynvml) with nvidia-smi fallback."""

    def __init__(self, device_index: int = 0) -> None:
        self.device_index = device_index
        self._nvml = None
        self._handle = None
        self._init_nvml()

    def _init_nvml(self) -> None:
        try:
            import pynvml  # type: ignore

            pynvml.nvmlInit()
            self._handle = pynvml.nvmlDeviceGetHandleByIndex(self.device_index)
            self._nvml = pynvml
        except Exception:
            self._nvml = None
            self._handle = None

    @property
    def available(self) -> bool:
        return self._nvml is not None and self._handle is not None

    def read_snapshot(self) -> GpuSnapshot | None:
        """Read a single GPU snapshot via NVML, or fallback to nvidia-smi."""
        now_ns = time.monotonic_ns()
        if self.available:
            nvml = self._nvml
            handle = self._handle
            name = nvml.nvmlDeviceGetName(handle)
            if isinstance(name, bytes):
                name = name.decode("utf-8", errors="replace")
            try:
                power_mw = int(nvml.nvmlDeviceGetPowerUsage(handle))
            except Exception:
                power_mw = None
            try:
                energy_mj = int(nvml.nvmlDeviceGetTotalEnergyConsumption(handle))
            except Exception:
                energy_mj = None
            try:
                mem = nvml.nvmlDeviceGetMemoryInfo(handle)
                mem_used_mib = int(mem.used // (1024 * 1024))
                mem_total_mib = int(mem.total // (1024 * 1024))
            except Exception:
                mem_used_mib = None
                mem_total_mib = None
            try:
                temp_c = int(nvml.nvmlDeviceGetTemperature(handle, nvml.NVML_TEMPERATURE_GPU))
            except Exception:
                temp_c = None
            try:
                util_pct = int(nvml.nvmlDeviceGetUtilizationRates(handle).gpu)
            except Exception:
                util_pct = None
            return GpuSnapshot(
                timestamp_ns=now_ns,
                name=str(name),
                power_mw=power_mw,
                total_energy_mj=energy_mj,
                memory_used_mib=mem_used_mib,
                memory_total_mib=mem_total_mib,
                temperature_c=temp_c,
                utilization_pct=util_pct,
            )

        return self._read_nvidia_smi(now_ns)

    def _read_nvidia_smi(self, now_ns: int) -> GpuSnapshot | None:
        try:
            proc = subprocess.run(
                [
                    "nvidia-smi",
                    f"--id={self.device_index}",
                    "--query-gpu=name,power.draw,memory.used,memory.total,temperature.gpu,utilization.gpu",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        parts = [p.strip() for p in proc.stdout.strip().splitlines()[0].split(",")]
        if len(parts) < 5:
            return None
        try:
            power_mw = int(float(parts[1]) * 1000)
        except ValueError:
            power_mw = None
        try:
            mem_used = int(float(parts[2]))
            mem_total = int(float(parts[3]))
        except ValueError:
            mem_used = None
            mem_total = None
        try:
            temp_c = int(float(parts[4]))
        except ValueError:
            temp_c = None
        try:
            util_pct = int(float(parts[5])) if len(parts) > 5 else None
        except ValueError:
            util_pct = None
        return GpuSnapshot(
            timestamp_ns=now_ns,
            name=parts[0],
            power_mw=power_mw,
            total_energy_mj=None,
            memory_used_mib=mem_used,
            memory_total_mib=mem_total,
            temperature_c=temp_c,
            utilization_pct=util_pct,
        )


@dataclass
class TelemetrySummary:
    """Aggregated energy and quality metrics for a measured execution window."""

    evidence_level: EvidenceLevel
    duration_s: float
    gpu_energy_j: float | None
    cpu_energy_j: float | None
    wall_energy_j: float | None
    residual_energy_j: float | None
    gpu_energy_method: str
    sample_count: int
    effective_update_hz: float
    duplicate_gpu_samples: int
    rapl_rollovers: int
    rapl_errors: int
    peak_gpu_memory_mib: int | None
    peak_gpu_temperature_c: int | None = None
    mean_gpu_utilization_pct: float | None = None
    missing_gpu_samples: int = 0
    rapl_domains_j: dict[str, float] = field(default_factory=dict)


class TelemetrySession:
    """Samples NVML and RAPL in a background thread over an execution window."""

    def __init__(
        self,
        poll_interval_ms: int = 50,
        nvml_reader: NvmlReader | None = None,
        rapl_reader: RaplReader | None = None,
        wall_meter_fn: Callable[[], float] | None = None,
    ) -> None:
        self.poll_interval_s = max(0.005, poll_interval_ms / 1000.0)
        self.nvml_reader = nvml_reader if nvml_reader is not None else NvmlReader()
        self.rapl_reader = rapl_reader if rapl_reader is not None else RaplReader()
        self.wall_meter_fn = wall_meter_fn

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._start_ns = 0
        self._end_ns = 0
        self._gpu_snapshots: list[GpuSnapshot] = []
        self._missing_gpu_samples = 0
        self._rapl_totals_uj: dict[str, int] = {}
        self._wall_start_j: float | None = None
        self._wall_end_j: float | None = None

    def __enter__(self) -> TelemetrySession:
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.stop()

    def start(self) -> None:
        self._stop_event.clear()
        self._gpu_snapshots.clear()
        self._missing_gpu_samples = 0
        self._rapl_totals_uj.clear()
        self._start_ns = time.monotonic_ns()
        if self.wall_meter_fn is not None:
            self._wall_start_j = self.wall_meter_fn()
        # Prime RAPL baseline
        self.rapl_reader.sample_delta_uj()
        snap = self.nvml_reader.read_snapshot()
        if snap is not None:
            self._gpu_snapshots.append(snap)
        else:
            self._missing_gpu_samples += 1
        self._thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._thread.start()

    def _poll_loop(self) -> None:
        while not self._stop_event.wait(self.poll_interval_s):
            self._collect_once()

    def _collect_once(self) -> None:
        deltas = self.rapl_reader.sample_delta_uj()
        for k, v in deltas.items():
            self._rapl_totals_uj[k] = self._rapl_totals_uj.get(k, 0) + v
        snap = self.nvml_reader.read_snapshot()
        if snap is not None:
            self._gpu_snapshots.append(snap)
        else:
            self._missing_gpu_samples += 1

    def stop(self) -> TelemetrySummary:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self._collect_once()
        self._end_ns = time.monotonic_ns()
        if self.wall_meter_fn is not None:
            self._wall_end_j = self.wall_meter_fn()
        return self.summarize()

    def summarize(self) -> TelemetrySummary:
        duration_s = max(1e-9, (self._end_ns - self._start_ns) / 1e9)
        gpu_energy_j, gpu_method, dup_gpu = self._compute_gpu_energy()
        rapl_j = {k: v / 1e6 for k, v in self._rapl_totals_uj.items()}
        # Prevent nested-domain double counting: sum only validated top-level CPU package domains
        top_level_names = {d.name for d in self.rapl_reader.domains if d.is_cpu_package}
        top_level_rapl = [v for k, v in rapl_j.items() if k in top_level_names]
        cpu_energy_j = sum(top_level_rapl) if top_level_rapl else None

        has_gpu = gpu_energy_j is not None
        has_cpu = cpu_energy_j is not None
        has_wall = self._wall_start_j is not None and self._wall_end_j is not None

        wall_energy_j = (
            (self._wall_end_j - self._wall_start_j) if has_wall else None  # type: ignore[operator]
        )
        residual_energy_j = None
        if wall_energy_j is not None and gpu_energy_j is not None and cpu_energy_j is not None:
            residual_energy_j = wall_energy_j - gpu_energy_j - cpu_energy_j

        # Strict E1 requires BOTH GPU (NVML) and CPU (RAPL) energy telemetry
        if has_wall and has_gpu and has_cpu:
            level = EvidenceLevel.E2
        elif has_gpu and has_cpu:
            level = EvidenceLevel.E1
        else:
            level = EvidenceLevel.E0

        peak_mem = None
        mem_values = [s.memory_used_mib for s in self._gpu_snapshots if s.memory_used_mib is not None]
        if mem_values:
            peak_mem = max(mem_values)

        peak_temp = None
        temp_values = [s.temperature_c for s in self._gpu_snapshots if s.temperature_c is not None]
        if temp_values:
            peak_temp = max(temp_values)

        mean_util = None
        util_values = [s.utilization_pct for s in self._gpu_snapshots if s.utilization_pct is not None]
        if util_values:
            mean_util = sum(util_values) / len(util_values)

        sample_count = len(self._gpu_snapshots)
        effective_hz = sample_count / duration_s

        return TelemetrySummary(
            evidence_level=level,
            duration_s=duration_s,
            gpu_energy_j=gpu_energy_j,
            cpu_energy_j=cpu_energy_j,
            wall_energy_j=wall_energy_j,
            residual_energy_j=residual_energy_j,
            gpu_energy_method=gpu_method,
            sample_count=sample_count,
            effective_update_hz=effective_hz,
            duplicate_gpu_samples=dup_gpu,
            rapl_rollovers=self.rapl_reader.rollover_count,
            rapl_errors=self.rapl_reader.error_count,
            peak_gpu_memory_mib=peak_mem,
            peak_gpu_temperature_c=peak_temp,
            mean_gpu_utilization_pct=mean_util,
            missing_gpu_samples=self._missing_gpu_samples,
            rapl_domains_j=rapl_j,
        )

    def _compute_gpu_energy(self) -> tuple[float | None, str, int]:
        if not self._gpu_snapshots:
            return None, "unavailable", 0

        # Count duplicate power/energy readings to monitor sensor refresh rate
        dup_count = 0
        for i in range(1, len(self._gpu_snapshots)):
            prev = self._gpu_snapshots[i - 1]
            curr = self._gpu_snapshots[i]
            if (
                prev.total_energy_mj is not None
                and curr.total_energy_mj == prev.total_energy_mj
            ) or (
                prev.total_energy_mj is None
                and prev.power_mw is not None
                and curr.power_mw == prev.power_mw
            ):
                dup_count += 1

        energy_samples = [s for s in self._gpu_snapshots if s.total_energy_mj is not None]
        if len(energy_samples) >= 2:
            delta_mj = energy_samples[-1].total_energy_mj - energy_samples[0].total_energy_mj  # type: ignore[operator]
            if delta_mj >= 0:
                return delta_mj / 1000.0, "nvml_energy_counter", dup_count

        power_samples = [s for s in self._gpu_snapshots if s.power_mw is not None]
        if len(power_samples) >= 2:
            total_j = 0.0
            for i in range(1, len(power_samples)):
                dt_s = (power_samples[i].timestamp_ns - power_samples[i - 1].timestamp_ns) / 1e9
                avg_w = ((power_samples[i].power_mw + power_samples[i - 1].power_mw) / 2.0) / 1000.0  # type: ignore[operator]
                total_j += avg_w * dt_s
            return total_j, "trapezoidal_power_integration", dup_count

        return None, "unavailable", dup_count


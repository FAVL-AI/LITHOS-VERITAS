"""Day 1 hardware, telemetry (NVML/RAPL), storage, cooling, and Lean qualification preflight."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from typing import Any
import yaml

from veritas.telemetry import EvidenceLevel, NvmlReader, RaplReader, SubprocessRaplReader, discover_rapl_domains
from veritas.verifier import LeanConfig, verify_isolated


class GateStatus(str, Enum):
    """Explicit qualification gate states."""

    PASS = "PASS"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"
    NOT_TESTED = "NOT_TESTED"
    OPTIONAL = "OPTIONAL"


@dataclass(frozen=True)
class StorageInfo:
    """Read-only filesystem capacity check."""

    path: str
    total_gib: float
    used_gib: float
    free_gib: float
    used_pct: float
    min_free_gib: float
    recommended_free_gib: float
    meets_minimum: bool


@dataclass(frozen=True)
class CoolingInfo:
    """Read-only cooling device discovery (never modifies pump/fan settings)."""

    usb_cooler_detected: bool
    usb_cooler_name: str | None
    liquidctl_available: bool
    liquidctl_version: str | None
    liquidctl_status: str | None


@dataclass
class PreflightReport:
    timestamp_utc: str
    hostname: str
    platform: str
    os_pretty_name: str | None
    python_version: str
    cpu_model: str | None
    cpu_logical_cores: int | None
    motherboard_vendor: str | None
    motherboard_name: str | None
    bios_version: str | None
    gpu_available: bool
    gpu_name: str | None
    gpu_vram_total_mib: int | None
    rapl_domains_found: int
    rapl_top_level_domains: int
    rapl_readable: bool
    rapl_errors: list[str]
    external_meter_configured: bool
    storage: StorageInfo
    cooling: CoolingInfo
    lean_available: bool
    lean_version: str | None
    lake_available: bool
    lake_version: str | None
    elan_available: bool
    lean_smoke_test_passed: bool | None
    evidence_level: str
    gates: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _run_cmd_line(cmd: list[str], timeout: int = 5) -> str | None:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip().splitlines()[0]
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def _read_first_line(path: Path) -> str | None:
    try:
        if path.exists():
            text = path.read_text(encoding="utf-8", errors="replace").strip()
            return text.splitlines()[0] if text else None
    except OSError:
        return None
    return None


def _read_os_pretty_name() -> str | None:
    try:
        os_rel = Path("/etc/os-release")
        if os_rel.exists():
            for line in os_rel.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("PRETTY_NAME="):
                    return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return None


def _read_cpu_model() -> str | None:
    try:
        cpuinfo = Path("/proc/cpuinfo")
        if cpuinfo.exists():
            for line in cpuinfo.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return None


def check_storage(
    path: Path,
    min_free_gib: float = 100.0,
    recommended_free_gib: float = 150.0,
) -> StorageInfo:
    """Read-only disk space check using shutil.disk_usage."""
    target = path if path.exists() else Path(".")
    usage = shutil.disk_usage(target)
    gib = 1024.0 ** 3
    total_gib = round(usage.total / gib, 2)
    used_gib = round(usage.used / gib, 2)
    free_gib = round(usage.free / gib, 2)
    used_pct = round((usage.used / usage.total) * 100.0, 1) if usage.total > 0 else 0.0
    return StorageInfo(
        path=str(target.resolve()),
        total_gib=total_gib,
        used_gib=used_gib,
        free_gib=free_gib,
        used_pct=used_pct,
        min_free_gib=min_free_gib,
        recommended_free_gib=recommended_free_gib,
        meets_minimum=free_gib >= min_free_gib,
    )


def discover_cooling() -> CoolingInfo:
    """Read-only discovery of USB liquid cooler and optional liquidctl utility."""
    usb_detected = False
    usb_name: str | None = None
    if shutil.which("lsusb"):
        try:
            proc = subprocess.run(["lsusb"], capture_output=True, text=True, timeout=3, check=False)
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    if "1e71:300c" in line or "Kraken" in line:
                        usb_detected = True
                        usb_name = line.split("ID ", 1)[-1].strip()
                        break
        except (OSError, subprocess.SubprocessError):
            pass

    lctl_path = shutil.which("liquidctl")
    lctl_ver = _run_cmd_line(["liquidctl", "--version"]) if lctl_path else None
    lctl_status = None
    if lctl_path:
        try:
            proc = subprocess.run(
                ["liquidctl", "status"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                lctl_status = proc.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass

    return CoolingInfo(
        usb_cooler_detected=usb_detected,
        usb_cooler_name=usb_name,
        liquidctl_available=lctl_path is not None,
        liquidctl_version=lctl_ver,
        liquidctl_status=lctl_status,
    )


def run_preflight(
    config_path: Path | None = None,
    nvml_reader: NvmlReader | None = None,
    rapl_reader: RaplReader | None = None,
    storage_info: StorageInfo | None = None,
    cooling_info: CoolingInfo | None = None,
    lean_available_override: bool | None = None,
) -> PreflightReport:
    """Inspect workstation hardware, NVML/RAPL telemetry, storage, cooling, and Lean."""
    cfg: dict[str, Any] = {}
    if config_path is not None and config_path.exists():
        cfg = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}

    telemetry_cfg = cfg.get("telemetry", {})
    rapl_base = Path(telemetry_cfg.get("rapl_base_path", "/sys/class/powercap"))
    ext_meter_cfg = telemetry_cfg.get("external_meter", {})
    ext_configured = bool(ext_meter_cfg.get("configured", False))
    ext_calibrated = bool(ext_configured and ext_meter_cfg.get("calibrated", False))

    storage_cfg = cfg.get("storage", {})
    storage = storage_info or check_storage(
        path=Path(storage_cfg.get("check_path", ".")),
        min_free_gib=float(storage_cfg.get("min_free_gib", 100.0)),
        recommended_free_gib=float(storage_cfg.get("recommended_free_gib", 150.0)),
    )
    cooling = cooling_info or discover_cooling()

    nvml = nvml_reader if nvml_reader is not None else NvmlReader()
    gpu_snap = nvml.read_snapshot()
    gpu_available = gpu_snap is not None

    if rapl_reader is not None:
        rapl = rapl_reader
    else:
        domains = discover_rapl_domains(rapl_base)
        helper_cmd = telemetry_cfg.get("rapl_helper_cmd")
        if helper_cmd:
            rapl = SubprocessRaplReader(helper_cmd=list(helper_cmd), domains=domains)
        else:
            rapl = RaplReader(domains)
    rapl_ok, rapl_errors = rapl.is_readable()
    top_level_count = sum(1 for d in rapl.domains if not d.is_subdomain)

    def _find_tool(name: str) -> str | None:
        found = shutil.which(name)
        if found:
            return found
        elan_bin = Path.home() / ".elan" / "bin" / name
        if elan_bin.exists() and os.access(elan_bin, os.X_OK):
            return str(elan_bin)
        return None

    elan_path = _find_tool("elan")
    lean_path = _find_tool("lean")
    lake_path = _find_tool("lake")
    lean_avail = lean_available_override if lean_available_override is not None else (lean_path is not None)
    lean_ver = _run_cmd_line([lean_path, "--version"]) if lean_avail and lean_path else None
    lake_ver = _run_cmd_line([lake_path, "--version"]) if lake_path else None

    smoke_passed: bool | None = None
    if lean_avail and lean_available_override is None:
        lean_cfg = cfg.get("lean", {})
        smoke_res = verify_isolated(
            theorem_name="smoke_true",
            frozen_statement="theorem smoke_true : True",
            proof_body="trivial",
            config=LeanConfig(formal_dir=Path(lean_cfg.get("formal_dir", "formal"))),
        )
        smoke_passed = smoke_res.accepted

    # Strict E1 requires BOTH GPU (NVML) and CPU (RAPL) energy telemetry.
    # Strict E2 requires calibrated external AC meter evidence, not configuration alone.
    if ext_calibrated and gpu_available and rapl_ok:
        level = EvidenceLevel.E2.value
    elif gpu_available and rapl_ok:
        level = EvidenceLevel.E1.value
    else:
        level = EvidenceLevel.E0.value

    gates: dict[str, str] = {
        "hardware_identification": GateStatus.PASS.value,
        "gpu_discovery": GateStatus.PASS.value if gpu_available else GateStatus.FAIL.value,
        "nvml_telemetry": GateStatus.PASS.value if gpu_available else GateStatus.FAIL.value,
        "rapl_domain_discovery": GateStatus.PASS.value if len(rapl.domains) > 0 else GateStatus.FAIL.value,
        "rapl_energy_readings": GateStatus.PASS.value if rapl_ok else GateStatus.BLOCKED.value,
        "storage_capacity": GateStatus.PASS.value if storage.meets_minimum else GateStatus.BLOCKED.value,
        "lean_installation": GateStatus.PASS.value if lean_avail else GateStatus.BLOCKED.value,
        "lean_verification_smoke_test": (
            GateStatus.NOT_TESTED.value
            if not lean_avail or smoke_passed is None
            else (GateStatus.PASS.value if smoke_passed else GateStatus.FAIL.value)
        ),
        "cooling_telemetry": GateStatus.PASS.value if cooling.liquidctl_status else GateStatus.OPTIONAL.value,
        "psu_identification": GateStatus.OPTIONAL.value,
        "external_power_instrumentation": (
            GateStatus.PASS.value if ext_calibrated else GateStatus.BLOCKED.value
        ),
    }

    e1_ready = (
        gates["nvml_telemetry"] == GateStatus.PASS.value
        and gates["rapl_energy_readings"] == GateStatus.PASS.value
    )
    gates["e1_instrumentation_readiness"] = GateStatus.PASS.value if e1_ready else GateStatus.BLOCKED.value

    p0_ready = (
        e1_ready
        and gates["storage_capacity"] == GateStatus.PASS.value
        and gates["lean_installation"] == GateStatus.PASS.value
        and gates["lean_verification_smoke_test"] == GateStatus.PASS.value
    )
    gates["e00_experimental_readiness"] = GateStatus.PASS.value if p0_ready else GateStatus.BLOCKED.value

    notes: list[str] = []
    if not ext_configured:
        notes.append("External AC meter not yet configured; primary energy claims gated on E2.")
    if not gpu_available:
        notes.append("No NVIDIA GPU / NVML detected.")
    if not rapl_ok:
        notes.append("RAPL powercap counters unavailable or permission-restricted; strict E1 requires both NVML and RAPL.")
    if not storage.meets_minimum:
        notes.append(
            f"Storage free space {storage.free_gib:.1f} GiB is below minimum {storage.min_free_gib:.1f} GiB."
        )
    if not lean_avail:
        notes.append("Lean 4 binary not found on PATH.")

    return PreflightReport(
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
        hostname=platform.node(),
        platform=platform.platform(),
        os_pretty_name=_read_os_pretty_name(),
        python_version=sys.version.split()[0],
        cpu_model=_read_cpu_model(),
        cpu_logical_cores=os.cpu_count(),
        motherboard_vendor=_read_first_line(Path("/sys/class/dmi/id/board_vendor")),
        motherboard_name=_read_first_line(Path("/sys/class/dmi/id/board_name")),
        bios_version=_read_first_line(Path("/sys/class/dmi/id/bios_version")),
        gpu_available=gpu_available,
        gpu_name=gpu_snap.name if gpu_snap else None,
        gpu_vram_total_mib=gpu_snap.memory_total_mib if gpu_snap else None,
        rapl_domains_found=len(rapl.domains),
        rapl_top_level_domains=top_level_count,
        rapl_readable=rapl_ok,
        rapl_errors=rapl_errors,
        external_meter_configured=ext_configured,
        storage=storage,
        cooling=cooling,
        lean_available=lean_avail,
        lean_version=lean_ver,
        lake_available=lake_path is not None,
        lake_version=lake_ver,
        elan_available=elan_path is not None,
        lean_smoke_test_passed=smoke_passed,
        evidence_level=level,
        gates=gates,
        notes=notes,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LITHOS-VERITAS Day 1 preflight qualification")
    parser.add_argument("--config", type=Path, default=Path("configs/hardware.yaml"))
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument(
        "--strict-e1",
        action="store_true",
        help="Exit non-zero unless all P0 E00 readiness gates (NVML, RAPL, storage, Lean) PASS.",
    )
    args = parser.parse_args(argv)

    report = run_preflight(args.config)
    payload = json.dumps(asdict(report), indent=2)
    print(payload)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload + "\n", encoding="utf-8")

    if args.strict_e1 and report.gates.get("e00_experimental_readiness") != GateStatus.PASS.value:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

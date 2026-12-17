"""Tests for NVML/RAPL telemetry, rollover handling, and evidence levels."""

from pathlib import Path
import subprocess
import time
import pytest

from veritas.telemetry import (
    EvidenceLevel,
    EvidenceLevelError,
    GpuSnapshot,
    NvmlReader,
    RaplDomain,
    RaplReader,
    TelemetrySession,
    compute_rapl_delta_uj,
    discover_rapl_domains,
    validate_evidence_level,
)


def test_discover_rapl_domains_follows_symlinks(tmp_path: Path) -> None:
    target = tmp_path / "devices" / "intel-rapl:0"
    target.mkdir(parents=True)
    (target / "energy_uj").write_text("12345\n", encoding="utf-8")
    (target / "name").write_text("package-0\n", encoding="utf-8")
    (target / "max_energy_range_uj").write_text("99999\n", encoding="utf-8")

    powercap = tmp_path / "powercap"
    powercap.mkdir()
    (powercap / "intel-rapl:0").symlink_to(target)

    domains = discover_rapl_domains(powercap)
    assert len(domains) == 1
    assert domains[0].name == "intel-rapl:0:package-0"
    assert domains[0].max_energy_range_uj == 99999


def test_rapl_delta_normal_and_rollover() -> None:
    delta, rolled = compute_rapl_delta_uj(1_000_000, 2_500_000, 10_000_000)
    assert delta == 1_500_000
    assert rolled is False

    delta_r, rolled_r = compute_rapl_delta_uj(9_500_000, 500_000, 10_000_000)
    assert delta_r == 1_000_000
    assert rolled_r is True


def test_rapl_delta_invalid_without_max_range() -> None:
    with pytest.raises(ValueError):
        compute_rapl_delta_uj(500, 100, None)


def test_evidence_level_enforcement() -> None:
    validate_evidence_level(EvidenceLevel.E1, EvidenceLevel.E1)
    validate_evidence_level(EvidenceLevel.E1, EvidenceLevel.E2)
    with pytest.raises(EvidenceLevelError):
        validate_evidence_level(EvidenceLevel.E2, EvidenceLevel.E1)


class _FakeNvmlReader(NvmlReader):
    def __init__(self, snapshots: list[GpuSnapshot]) -> None:
        self._snapshots = snapshots
        self._idx = 0

    def _init_nvml(self) -> None:
        self._nvml = None
        self._handle = None

    def read_snapshot(self) -> GpuSnapshot | None:
        if self._idx < len(self._snapshots):
            snap = self._snapshots[self._idx]
            self._idx += 1
            return snap
        return self._snapshots[-1]


def test_telemetry_session_e1_and_e2(tmp_path: Path) -> None:
    energy_file = tmp_path / "energy_uj"
    max_file = tmp_path / "max_energy_range_uj"
    energy_file.write_text("1000000\n", encoding="utf-8")
    max_file.write_text("10000000\n", encoding="utf-8")

    dom = RaplDomain(name="package-0", energy_path=energy_file, max_range_path=max_file, max_energy_range_uj=10_000_000)
    rapl = RaplReader(domains=[dom])

    t0 = time.monotonic_ns()
    snaps = [
        GpuSnapshot(t0, "RTX 4080 SUPER", 120_000, 50_000, 4096, 16384, 55),
        GpuSnapshot(t0 + 50_000_000, "RTX 4080 SUPER", 150_000, 57_500, 6144, 16384, 57),
    ]
    nvml = _FakeNvmlReader(snaps)

    wall_readings = iter([100.0, 112.0])
    session = TelemetrySession(
        poll_interval_ms=20,
        nvml_reader=nvml,
        rapl_reader=rapl,
        wall_meter_fn=lambda: next(wall_readings),
    )
    session.start()
    energy_file.write_text("3000000\n", encoding="utf-8")
    time.sleep(0.03)
    summary = session.stop()

    assert summary.evidence_level == EvidenceLevel.E2
    assert summary.gpu_energy_j == pytest.approx(7.5)
    assert summary.cpu_energy_j == pytest.approx(2.0)
    assert summary.wall_energy_j == pytest.approx(12.0)
    assert summary.residual_energy_j == pytest.approx(2.5)
    assert summary.gpu_energy_method == "nvml_energy_counter"
    assert summary.peak_gpu_memory_mib == 6144


def test_trapezoidal_fallback_and_duplicate_tracking() -> None:
    t0 = time.monotonic_ns()
    snaps = [
        GpuSnapshot(t0, "RTX 4080 SUPER", 100_000, None, 2000, 16384, 50),
        GpuSnapshot(t0 + 500_000_000, "RTX 4080 SUPER", 100_000, None, 2000, 16384, 50),
        GpuSnapshot(t0 + 1_000_000_000, "RTX 4080 SUPER", 200_000, None, 2000, 16384, 52),
    ]
    nvml = _FakeNvmlReader(snaps)
    rapl = RaplReader(domains=[])

    session = TelemetrySession(poll_interval_ms=10, nvml_reader=nvml, rapl_reader=rapl)
    session._gpu_snapshots = snaps
    energy_j, method, dups = session._compute_gpu_energy()
    assert method == "trapezoidal_power_integration"
    # 0.5s * 100W + 0.5s * 150W = 50 + 75 = 125 J
    assert energy_j == pytest.approx(125.0)
    assert dups == 1


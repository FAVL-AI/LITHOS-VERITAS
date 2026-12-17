"""Regression tests for Day 1 qualification gates, strict E1, and RAPL deduplication."""

from pathlib import Path
import time
import pytest

from veritas.preflight import CoolingInfo, GateStatus, StorageInfo, run_preflight
from veritas.telemetry import (
    EvidenceLevel,
    GpuSnapshot,
    NvmlReader,
    RaplDomain,
    RaplReader,
    TelemetrySession,
    discover_rapl_domains,
)


class _StubNvml(NvmlReader):
    def __init__(self, snap: GpuSnapshot | None) -> None:
        self._snap = snap

    def _init_nvml(self) -> None:
        self._nvml = None
        self._handle = None

    def read_snapshot(self) -> GpuSnapshot | None:
        return self._snap


def _ok_storage() -> StorageInfo:
    return StorageInfo(
        path="/",
        total_gib=1000.0,
        used_gib=800.0,
        free_gib=200.0,
        used_pct=80.0,
        min_free_gib=100.0,
        recommended_free_gib=150.0,
        meets_minimum=True,
    )


def _low_storage() -> StorageInfo:
    return StorageInfo(
        path="/",
        total_gib=1000.0,
        used_gib=934.0,
        free_gib=66.0,
        used_pct=93.4,
        min_free_gib=100.0,
        recommended_free_gib=150.0,
        meets_minimum=False,
    )


def _stub_cooling() -> CoolingInfo:
    return CoolingInfo(
        usb_cooler_detected=True,
        usb_cooler_name="1e71:300c NZXT Kraken Elite",
        liquidctl_available=False,
        liquidctl_version=None,
        liquidctl_status=None,
    )


def test_nvml_only_cannot_qualify_as_strict_e1(tmp_path: Path) -> None:
    snap = GpuSnapshot(time.monotonic_ns(), "RTX 4080 SUPER", 10_000, 1_000, 1000, 16376, 35)
    nvml = _StubNvml(snap)
    # Empty RAPL reader -> RAPL not readable
    rapl = RaplReader(domains=[])

    report = run_preflight(
        nvml_reader=nvml,
        rapl_reader=rapl,
        storage_info=_ok_storage(),
        cooling_info=_stub_cooling(),
        lean_available_override=False,
    )
    assert report.gpu_available is True
    assert report.rapl_readable is False
    assert report.evidence_level == EvidenceLevel.E0.value
    assert report.gates["nvml_telemetry"] == GateStatus.PASS.value
    assert report.gates["rapl_energy_readings"] == GateStatus.BLOCKED.value
    assert report.gates["e00_experimental_readiness"] == GateStatus.BLOCKED.value


def test_missing_sensors_and_unavailable_lean_gates() -> None:
    nvml = _StubNvml(None)
    rapl = RaplReader(domains=[])

    report = run_preflight(
        nvml_reader=nvml,
        rapl_reader=rapl,
        storage_info=_low_storage(),
        cooling_info=_stub_cooling(),
        lean_available_override=False,
    )
    assert report.evidence_level == EvidenceLevel.E0.value
    assert report.gates["gpu_discovery"] == GateStatus.FAIL.value
    assert report.gates["nvml_telemetry"] == GateStatus.FAIL.value
    assert report.gates["rapl_domain_discovery"] == GateStatus.FAIL.value
    assert report.gates["storage_capacity"] == GateStatus.BLOCKED.value
    assert report.gates["lean_installation"] == GateStatus.BLOCKED.value
    assert report.gates["lean_verification_smoke_test"] == GateStatus.NOT_TESTED.value
    assert report.gates["cooling_telemetry"] == GateStatus.OPTIONAL.value


def test_nested_rapl_domain_double_counting_prevented(tmp_path: Path) -> None:
    pkg = tmp_path / "intel-rapl:0"
    core = pkg / "intel-rapl:0:0"
    core.mkdir(parents=True)

    (pkg / "energy_uj").write_text("1000000\n", encoding="utf-8")
    (pkg / "name").write_text("package-0\n", encoding="utf-8")
    (pkg / "max_energy_range_uj").write_text("100000000\n", encoding="utf-8")

    (core / "energy_uj").write_text("500000\n", encoding="utf-8")
    (core / "name").write_text("core\n", encoding="utf-8")
    (core / "max_energy_range_uj").write_text("100000000\n", encoding="utf-8")

    domains = discover_rapl_domains(tmp_path)
    assert len(domains) == 2
    pkg_dom = [d for d in domains if not d.is_subdomain]
    sub_dom = [d for d in domains if d.is_subdomain]
    assert len(pkg_dom) == 1
    assert len(sub_dom) == 1

    rapl = RaplReader(domains=domains)
    t0 = time.monotonic_ns()

    class _TwoSnapNvml(NvmlReader):
        def __init__(self) -> None:
            self._i = 0

        def _init_nvml(self) -> None:
            self._nvml = None
            self._handle = None

        def read_snapshot(self) -> GpuSnapshot | None:
            self._i += 1
            return GpuSnapshot(t0 + self._i * 20_000_000, "RTX 4080 SUPER", 100_000, 1000 + self._i * 1000, 1000, 16376, 40)

    session = TelemetrySession(poll_interval_ms=10, nvml_reader=_TwoSnapNvml(), rapl_reader=rapl)
    session.start()
    # Package increased by 3.0 J; nested core subdomain increased by 2.0 J (subset of package!)
    (pkg / "energy_uj").write_text("4000000\n", encoding="utf-8")
    (core / "energy_uj").write_text("2500000\n", encoding="utf-8")
    time.sleep(0.03)
    summary = session.stop()

    assert summary.evidence_level == EvidenceLevel.E1
    assert summary.cpu_energy_j == pytest.approx(3.0)
    assert len(summary.rapl_domains_j) == 2


def test_telemetry_session_nvml_only_is_e0() -> None:
    t0 = time.monotonic_ns()

    class _TwoSnapNvml(NvmlReader):
        def __init__(self) -> None:
            self._i = 0

        def _init_nvml(self) -> None:
            self._nvml = None
            self._handle = None

        def read_snapshot(self) -> GpuSnapshot | None:
            self._i += 1
            return GpuSnapshot(t0 + self._i * 20_000_000, "RTX 4080 SUPER", 100_000, 1000 + self._i * 1000, 1000, 16376, 40)

    session = TelemetrySession(poll_interval_ms=10, nvml_reader=_TwoSnapNvml(), rapl_reader=RaplReader(domains=[]))
    session.start()
    time.sleep(0.02)
    summary = session.stop()
    assert summary.gpu_energy_j is not None
    assert summary.cpu_energy_j is None
    assert summary.evidence_level == EvidenceLevel.E0


def test_e1_instrumentation_passes_independently_of_storage_block(tmp_path: Path) -> None:
    snap = GpuSnapshot(time.monotonic_ns(), "RTX 4080 SUPER", 10_000, 1_000, 1000, 16376, 35, 5)
    nvml = _StubNvml(snap)
    pkg = tmp_path / "intel-rapl:0"
    pkg.mkdir()
    (pkg / "energy_uj").write_text("260597430891\n", encoding="utf-8")
    (pkg / "name").write_text("package-0\n", encoding="utf-8")
    (pkg / "max_energy_range_uj").write_text("262143328850\n", encoding="utf-8")
    rapl = RaplReader(domains=discover_rapl_domains(tmp_path))

    report = run_preflight(
        nvml_reader=nvml,
        rapl_reader=rapl,
        storage_info=_low_storage(),
        cooling_info=_stub_cooling(),
        lean_available_override=False,
    )
    assert report.evidence_level == EvidenceLevel.E1.value
    assert report.gates["e1_instrumentation_readiness"] == GateStatus.PASS.value
    assert report.gates["storage_capacity"] == GateStatus.BLOCKED.value
    assert report.gates["e00_experimental_readiness"] == GateStatus.BLOCKED.value


def test_observed_rapl_max_range_rollover() -> None:
    from veritas.telemetry import compute_rapl_delta_uj

    max_range = 262_143_328_850
    delta, rolled = compute_rapl_delta_uj(max_range - 100_000, 50_000, max_range)
    assert rolled is True
    assert delta == 150_000


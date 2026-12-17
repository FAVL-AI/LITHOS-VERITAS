"""Tests for Phase 0.2 storage audit, RAPL collector, domain-label validation, and Lean qualification."""

from io import StringIO
import json
from pathlib import Path
import subprocess
import pytest

from veritas.lean_qualify import qualify_lean
from veritas.rapl_collector import collect_rapl_stream, qualify_rapl, read_rapl_once
from veritas.smoke import _summarize_metric
from veritas.storage_audit import run_storage_audit
from veritas.telemetry import RaplDomain, SubprocessRaplReader, discover_rapl_domains


def test_rapl_domain_label_excludes_psys_and_subdomains(tmp_path: Path) -> None:
    pkg = tmp_path / "intel-rapl:0"
    core = pkg / "intel-rapl:0:0"
    psys = tmp_path / "intel-rapl:1"
    core.mkdir(parents=True)
    psys.mkdir(parents=True)

    (pkg / "energy_uj").write_text("100\n", encoding="utf-8")
    (pkg / "name").write_text("package-0\n", encoding="utf-8")
    (core / "energy_uj").write_text("50\n", encoding="utf-8")
    (core / "name").write_text("core\n", encoding="utf-8")
    (psys / "energy_uj").write_text("200\n", encoding="utf-8")
    (psys / "name").write_text("psys\n", encoding="utf-8")

    domains = discover_rapl_domains(tmp_path)
    assert len(domains) == 3
    by_label = {d.domain_label: d for d in domains}
    assert by_label["package-0"].is_cpu_package is True
    assert by_label["core"].is_cpu_package is False
    assert by_label["psys"].is_cpu_package is False


def test_rapl_collector_stream_and_rollover(tmp_path: Path) -> None:
    pkg = tmp_path / "intel-rapl:0"
    pkg.mkdir()
    e_file = pkg / "energy_uj"
    e_file.write_text("900\n", encoding="utf-8")
    dom = RaplDomain("intel-rapl:0:package-0", e_file, max_energy_range_uj=1000, domain_label="package-0")

    out = StringIO()
    stats = collect_rapl_stream(out, poll_interval_ms=5, max_samples=2, domains=[dom])
    assert stats["samples"] == 2
    assert stats["errors"] == 0
    lines = [json.loads(line) for line in out.getvalue().strip().splitlines()]
    assert len(lines) == 2
    assert "monotonic_ns" in lines[0]
    assert "deltas_uj" in lines[0]


def test_qualify_rapl_handles_missing_dir(tmp_path: Path) -> None:
    rep = qualify_rapl(tmp_path / "nonexistent")
    assert rep.qualification_status == "FAIL"
    assert rep.domains_found == 0


def test_storage_audit_read_only(tmp_path: Path) -> None:
    (tmp_path / "experiments" / "E00").mkdir(parents=True)
    (tmp_path / "formal").mkdir()
    cache = tmp_path / ".cache" / "pip"
    cache.mkdir(parents=True)
    (cache / "wheel.whl").write_bytes(b"x" * 1024)

    rep = run_storage_audit(home_dir=tmp_path, project_root=tmp_path)
    assert len(rep.filesystems) == 5
    assert any("pip" in d.path for d in rep.cache_directories)


def test_qualify_lean_reports_blocked_when_absent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("veritas.lean_qualify._find_bin", lambda _name: None)
    (tmp_path / "lean-toolchain").write_text("leanprover/lean4:v4.12.0\n", encoding="utf-8")
    rep = qualify_lean(tmp_path)
    assert rep.qualification_status == "BLOCKED"
    assert rep.positive_smoke_test == "NOT_TESTED"
    assert rep.pinned_toolchain == "leanprover/lean4:v4.12.0"


def test_subprocess_rapl_reader_parses_and_handles_rollover(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    dom = RaplDomain("intel-rapl:0:package-0", tmp_path / "e", max_energy_range_uj=1000, domain_label="package-0")
    reader = SubprocessRaplReader(helper_cmd=["sudo", "-n", "/usr/local/bin/veritas-rapl-read"], domains=[dom])

    readings = iter([
        {"monotonic_ns": 0, "readings_uj": {"intel-rapl:0:package-0": 800}},
        {"monotonic_ns": 1, "readings_uj": {"intel-rapl:0:package-0": 900}},
        {"monotonic_ns": 2, "readings_uj": {"intel-rapl:0:package-0": 150}},
    ])

    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(args=[], returncode=0, stdout=json.dumps(next(readings)), stderr="")

    monkeypatch.setattr("veritas.telemetry.subprocess.run", fake_run)
    ok, errs = reader.is_readable()
    assert ok is True
    assert errs == []
    # First sample primes baseline (delta 0), second wraps 900 -> 150 across 1000 (delta 250)
    assert reader.sample_delta_uj() == {"intel-rapl:0:package-0": 0}
    assert reader.sample_delta_uj() == {"intel-rapl:0:package-0": 250}
    assert reader.rollover_count == 1


def test_read_rapl_once_and_smoke_summary(tmp_path: Path) -> None:
    pkg = tmp_path / "intel-rapl:0"
    pkg.mkdir()
    (pkg / "energy_uj").write_text("4242\n", encoding="utf-8")
    (pkg / "name").write_text("package-0\n", encoding="utf-8")
    snap = read_rapl_once(tmp_path)
    assert snap["readings_uj"] == {"intel-rapl:0:package-0": 4242}
    assert snap["errors"] == {}

    stats = _summarize_metric([10.0, 20.0, 30.0])
    assert stats is not None
    assert stats["mean"] == 20.0
    assert stats["min"] == 10.0
    assert stats["max"] == 30.0


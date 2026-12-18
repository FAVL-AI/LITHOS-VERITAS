"""WP04: Physical telemetry smoke experiment (idle, CPU-dominant, GPU-dominant)."""

from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
import time
from typing import Any
import yaml

from veritas.telemetry import RaplReader, SubprocessRaplReader, TelemetrySession, discover_rapl_domains


@dataclass
class SmokeWorkloadResult:
    workload: str
    repetition: int
    start_monotonic_ns: int
    end_monotonic_ns: int
    duration_s: float
    evidence_level: str
    cpu_energy_j: float | None
    gpu_energy_j: float | None
    gpu_energy_method: str
    peak_gpu_temperature_c: int | None
    peak_gpu_memory_mib: int | None
    mean_gpu_utilization_pct: float | None
    sample_count: int
    effective_update_hz: float
    duplicate_gpu_samples: int
    missing_gpu_samples: int
    rapl_rollovers: int
    rapl_errors: int


def _run_idle(duration_s: float) -> None:
    time.sleep(duration_s)


def _run_cpu_dominant(duration_s: float) -> None:
    deadline = time.monotonic() + duration_s
    acc = 0
    while time.monotonic() < deadline:
        for i in range(10_000):
            acc = (acc + i * i) % 1_000_000_007


def _run_gpu_dominant(duration_s: float) -> bool:
    try:
        import torch  # type: ignore

        if not torch.cuda.is_available():
            return False
        a = torch.randn((2048, 2048), device="cuda", dtype=torch.float16)
        b = torch.randn((2048, 2048), device="cuda", dtype=torch.float16)
        torch.cuda.synchronize()
        deadline = time.monotonic() + duration_s
        while time.monotonic() < deadline:
            _ = torch.matmul(a, b)
        torch.cuda.synchronize()
        return True
    except Exception:
        return False


def _summarize_metric(values: list[float]) -> dict[str, float] | None:
    if not values:
        return None
    return {
        "n": float(len(values)),
        "mean": round(statistics.mean(values), 4),
        "std": round(statistics.stdev(values), 4) if len(values) > 1 else 0.0,
        "min": round(min(values), 4),
        "max": round(max(values), 4),
    }


def _build_rapl_reader(config_path: Path | None) -> RaplReader:
    cfg: dict[str, Any] = {}
    if config_path is not None and config_path.exists():
        cfg = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    t_cfg = cfg.get("telemetry", {})
    base = Path(t_cfg.get("rapl_base_path", "/sys/class/powercap"))
    domains = discover_rapl_domains(base)
    helper_cmd = t_cfg.get("rapl_helper_cmd")
    if helper_cmd:
        return SubprocessRaplReader(helper_cmd=list(helper_cmd), domains=domains)
    return RaplReader(domains=domains)


def run_smoke_suite(
    duration_per_workload_s: float = 2.0,
    repetitions: int = 1,
    poll_interval_ms: int = 50,
    out_dir: Path = Path("experiments/E00"),
    config_path: Path | None = None,
) -> list[SmokeWorkloadResult]:
    """Execute idle, cpu_dominant, and gpu_dominant telemetry smoke runs."""
    results: list[SmokeWorkloadResult] = []
    workloads = ["idle", "cpu_dominant", "gpu_dominant"]

    for rep in range(1, repetitions + 1):
        for name in workloads:
            rapl_reader = _build_rapl_reader(config_path)
            session = TelemetrySession(poll_interval_ms=poll_interval_ms, rapl_reader=rapl_reader)
            t_start_ns = time.monotonic_ns()
            session.start()
            if name == "idle":
                _run_idle(duration_per_workload_s)
            elif name == "cpu_dominant":
                _run_cpu_dominant(duration_per_workload_s)
            elif name == "gpu_dominant":
                ok = _run_gpu_dominant(duration_per_workload_s)
                if not ok:
                    session.stop()
                    continue
            summary = session.stop()
            t_end_ns = time.monotonic_ns()

            results.append(
                SmokeWorkloadResult(
                    workload=name,
                    repetition=rep,
                    start_monotonic_ns=t_start_ns,
                    end_monotonic_ns=t_end_ns,
                    duration_s=round(summary.duration_s, 4),
                    evidence_level=summary.evidence_level.value,
                    cpu_energy_j=round(summary.cpu_energy_j, 4) if summary.cpu_energy_j is not None else None,
                    gpu_energy_j=round(summary.gpu_energy_j, 4) if summary.gpu_energy_j is not None else None,
                    gpu_energy_method=summary.gpu_energy_method,
                    peak_gpu_temperature_c=summary.peak_gpu_temperature_c,
                    peak_gpu_memory_mib=summary.peak_gpu_memory_mib,
                    mean_gpu_utilization_pct=(
                        round(summary.mean_gpu_utilization_pct, 2)
                        if summary.mean_gpu_utilization_pct is not None
                        else None
                    ),
                    sample_count=summary.sample_count,
                    effective_update_hz=round(summary.effective_update_hz, 2),
                    duplicate_gpu_samples=summary.duplicate_gpu_samples,
                    missing_gpu_samples=summary.missing_gpu_samples,
                    rapl_rollovers=summary.rapl_rollovers,
                    rapl_errors=summary.rapl_errors,
                )
            )

    aggregates: dict[str, Any] = {}
    for name in workloads:
        rows = [r for r in results if r.workload == name]
        if rows:
            aggregates[name] = {
                "duration_s": _summarize_metric([r.duration_s for r in rows]),
                "cpu_energy_j": _summarize_metric([r.cpu_energy_j for r in rows if r.cpu_energy_j is not None]),
                "gpu_energy_j": _summarize_metric([r.gpu_energy_j for r in rows if r.gpu_energy_j is not None]),
            }

    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "telemetry_smoke.json"
    csv_path = out_dir / "telemetry_smoke.csv"

    payload = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "repetitions": repetitions,
        "duration_per_workload_s": duration_per_workload_s,
        "note": "E1 component telemetry only (not whole-system AC wall energy).",
        "aggregates": aggregates,
        "workloads": [asdict(r) for r in results],
    }
    json_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    if results:
        fieldnames = list(asdict(results[0]).keys())
        with csv_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            for r in results:
                writer.writerow(asdict(r))

    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LITHOS-VERITAS WP04 telemetry smoke experiment")
    parser.add_argument("--config", type=Path, default=Path("configs/hardware.yaml"))
    parser.add_argument("--duration", type=float, default=2.0)
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument(
        "--sustained",
        action="store_true",
        help="Run sustained qualification protocol (60s per workload, 3 repetitions).",
    )
    parser.add_argument("--poll-ms", type=int, default=50)
    parser.add_argument("--out-dir", type=Path, default=Path("experiments/E00"))
    args = parser.parse_args(argv)

    duration = 60.0 if args.sustained else args.duration
    reps = 3 if args.sustained else args.repetitions

    results = run_smoke_suite(
        duration_per_workload_s=duration,
        repetitions=reps,
        poll_interval_ms=args.poll_ms,
        out_dir=args.out_dir,
        config_path=args.config,
    )
    print(json.dumps([asdict(r) for r in results], indent=2))
    expected_runs = reps * 3
    if len(results) != expected_runs:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

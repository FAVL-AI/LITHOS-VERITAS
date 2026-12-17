"""WP02: Narrowly scoped read-only RAPL collector and qualification check."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import signal
import time
from typing import TextIO

from veritas.telemetry import RaplDomain, RaplReader, discover_rapl_domains


@dataclass
class RaplDomainQualification:
    name: str
    domain_label: str
    energy_path: str
    max_energy_range_uj: int | None
    is_subdomain: bool
    is_cpu_package: bool
    readable: bool
    error: str | None = None


@dataclass
class RaplQualificationReport:
    timestamp_utc: str
    base_path: str
    qualification_status: str  # PASS | BLOCKED | FAIL
    domains_found: int
    top_level_package_domains: int
    readable_domains: int
    domains: list[RaplDomainQualification] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def qualify_rapl(base_path: Path = Path("/sys/class/powercap")) -> RaplQualificationReport:
    """Inspect RAPL domains, validate names/hierarchy, and test read permissions."""
    domains = discover_rapl_domains(base_path)
    if not domains:
        return RaplQualificationReport(
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
            base_path=str(base_path),
            qualification_status="FAIL",
            domains_found=0,
            top_level_package_domains=0,
            readable_domains=0,
            notes=["No RAPL domains discovered."],
        )

    qual_domains: list[RaplDomainQualification] = []
    readable_count = 0
    for dom in domains:
        err: str | None = None
        ok = False
        try:
            int(dom.energy_path.read_text(encoding="utf-8").strip())
            ok = True
            readable_count += 1
        except (OSError, ValueError) as exc:
            err = str(exc)
        qual_domains.append(
            RaplDomainQualification(
                name=dom.name,
                domain_label=dom.domain_label,
                energy_path=str(dom.energy_path),
                max_energy_range_uj=dom.max_energy_range_uj,
                is_subdomain=dom.is_subdomain,
                is_cpu_package=dom.is_cpu_package,
                readable=ok,
                error=err,
            )
        )

    pkg_count = sum(1 for d in domains if d.is_cpu_package)
    status = "PASS" if (readable_count == len(domains) and pkg_count > 0) else "BLOCKED"
    notes: list[str] = []
    if status == "BLOCKED":
        notes.append(
            "RAPL counters are permission-restricted for unprivileged user. "
            "Use a narrowly scoped privileged collector or udev/group read-only rule; "
            "never run inference or Lean verification as root."
        )

    return RaplQualificationReport(
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
        base_path=str(base_path),
        qualification_status=status,
        domains_found=len(domains),
        top_level_package_domains=pkg_count,
        readable_domains=readable_count,
        domains=qual_domains,
        notes=notes,
    )


def collect_rapl_stream(
    out_stream: TextIO,
    poll_interval_ms: int = 50,
    max_samples: int | None = None,
    domains: list[RaplDomain] | None = None,
) -> dict[str, int]:
    """Narrowly scoped read-only RAPL collector emitting JSONL with monotonic timestamps.

    Handles counter rollover, missing/unreadable samples, and SIGINT/SIGTERM interruption.
    Executes zero external commands.
    """
    reader = RaplReader(domains=domains)
    stop_requested = False

    def _handle_signal(_signum, _frame) -> None:
        nonlocal stop_requested
        stop_requested = True

    old_int = signal.getsignal(signal.SIGINT)
    old_term = signal.getsignal(signal.SIGTERM)
    try:
        signal.signal(signal.SIGINT, _handle_signal)
        signal.signal(signal.SIGTERM, _handle_signal)
    except ValueError:
        # Not in main thread
        pass

    interval_s = max(0.005, poll_interval_ms / 1000.0)
    samples = 0
    try:
        # Prime initial baseline
        reader.sample_delta_uj()
        while not stop_requested:
            if max_samples is not None and samples >= max_samples:
                break
            ts_ns = time.monotonic_ns()
            deltas = reader.sample_delta_uj()
            record = {
                "monotonic_ns": ts_ns,
                "deltas_uj": deltas,
                "rollovers": reader.rollover_count,
                "errors": reader.error_count,
                "missing_domains": len(reader.domains) - len(deltas),
            }
            out_stream.write(json.dumps(record) + "\n")
            out_stream.flush()
            samples += 1
            if max_samples is not None and samples >= max_samples:
                break
            time.sleep(interval_s)
    finally:
        try:
            signal.signal(signal.SIGINT, old_int)
            signal.signal(signal.SIGTERM, old_term)
        except ValueError:
            pass

    return {
        "samples": samples,
        "rollovers": reader.rollover_count,
        "errors": reader.error_count,
    }


def read_rapl_once(base_path: Path = Path("/sys/class/powercap")) -> dict[str, object]:
    """Read raw energy_uj values once for all discovered RAPL domains."""
    domains = discover_rapl_domains(base_path)
    readings: dict[str, int] = {}
    errors: dict[str, str] = {}
    for dom in domains:
        try:
            readings[dom.name] = int(dom.energy_path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError) as exc:
            errors[dom.name] = str(exc)
    return {
        "monotonic_ns": time.monotonic_ns(),
        "readings_uj": readings,
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LITHOS-VERITAS WP02 RAPL qualification")
    parser.add_argument("--base-path", type=Path, default=Path("/sys/class/powercap"))
    parser.add_argument("--output", type=Path, default=Path("experiments/E00/rapl_qualification.json"))
    parser.add_argument(
        "--read-once",
        action="store_true",
        help="Emit a single JSON snapshot of raw RAPL energy_uj counters to stdout.",
    )
    args = parser.parse_args(argv)

    if args.read_once:
        print(json.dumps(read_rapl_once(args.base_path)))
        return 0

    report = qualify_rapl(args.base_path)
    payload = json.dumps(asdict(report), indent=2)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


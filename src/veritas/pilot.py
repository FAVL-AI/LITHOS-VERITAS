"""E00 50-problem feasibility pilot entrypoint and configuration validator."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
from typing import Any
import yaml

from veritas.preflight import run_preflight
from veritas.telemetry import EvidenceLevel, validate_evidence_level


class PilotConfigError(ValueError):
    """Raised when E00 pilot configuration violates frozen protocol rules."""


def validate_pilot_config(cfg: dict[str, Any]) -> None:
    """Validate E00 pilot invariants against frozen protocol rules."""
    inference_cfg = cfg.get("inference", {})
    if inference_cfg.get("allow_cpu_offload", False):
        raise PilotConfigError("Controlled GPU experiments forbid allow_cpu_offload=True.")
    if not inference_cfg.get("measure_load_unload_energy", True):
        raise PilotConfigError("Model load/unload energy measurement cannot be disabled.")

    ver_cfg = cfg.get("verification", {})
    if not ver_cfg.get("require_fresh_acceptance", True):
        raise PilotConfigError("Fresh isolated acceptance verification is mandatory.")
    if not ver_cfg.get("require_axiom_audit", True):
        raise PilotConfigError("Axiom audit is mandatory for final proof acceptance.")

    ev_str = cfg.get("evidence_level", "E1")
    ev = EvidenceLevel(ev_str)
    validate_evidence_level(EvidenceLevel.E1, ev)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LITHOS-VERITAS E00 feasibility pilot")
    parser.add_argument("--config", type=Path, default=Path("configs/e00_pilot.yaml"))
    parser.add_argument("--dry-run", action="store_true", help="Validate config and run preflight only.")
    args = parser.parse_args(argv)

    cfg = yaml.safe_load(args.config.read_text(encoding="utf-8")) or {}
    validate_pilot_config(cfg)

    hw_path = Path(cfg.get("hardware_config", "configs/hardware.yaml"))
    report = run_preflight(hw_path)

    out_dir = Path(cfg.get("pilot", {}).get("output_dir", "experiments/E00"))
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {
        "experiment_id": cfg.get("experiment_id", "E00"),
        "dry_run": args.dry_run,
        "config_valid": True,
        "preflight": asdict(report),
    }
    print(json.dumps(summary, indent=2))

    if args.dry_run:
        return 0

    raise NotImplementedError(
        "Live E00 execution requires a frozen 50-problem Lean manifest and a wired local inference backend."
    )


if __name__ == "__main__":
    raise SystemExit(main())


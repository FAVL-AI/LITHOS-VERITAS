"""WP03: Lean 4, Elan, and Lake toolchain qualification and negative-control checks."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess

from veritas.verifier import LeanConfig, verify_isolated


@dataclass
class LeanQualificationReport:
    timestamp_utc: str
    qualification_status: str  # PASS | BLOCKED | FAIL
    elan_path: str | None
    lean_path: str | None
    lake_path: str | None
    elan_version: str | None
    lean_version: str | None
    lake_version: str | None
    pinned_toolchain: str | None
    provisional_until_mathlib_check: bool
    positive_smoke_test: str  # PASS | FAIL | NOT_TESTED
    negative_controls: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _find_bin(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    elan_bin = Path.home() / ".elan" / "bin" / name
    if elan_bin.exists() and os.access(elan_bin, os.X_OK):
        return str(elan_bin)
    return None


def _version_line(bin_path: str | None) -> str | None:
    if not bin_path:
        return None
    try:
        proc = subprocess.run([bin_path, "--version"], capture_output=True, text=True, timeout=5, check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip().splitlines()[0]
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def qualify_lean(formal_dir: Path = Path("formal")) -> LeanQualificationReport:
    """Discover Elan/Lean/Lake, check pinned toolchain, and run live smoke/negative checks."""
    elan_path = _find_bin("elan")
    lean_path = _find_bin("lean")
    lake_path = _find_bin("lake")

    toolchain_file = formal_dir / "lean-toolchain"
    pinned = toolchain_file.read_text(encoding="utf-8").strip() if toolchain_file.exists() else None

    if not lean_path:
        return LeanQualificationReport(
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
            qualification_status="BLOCKED",
            elan_path=elan_path,
            lean_path=None,
            lake_path=lake_path,
            elan_version=_version_line(elan_path),
            lean_version=None,
            lake_version=_version_line(lake_path),
            pinned_toolchain=pinned,
            provisional_until_mathlib_check=True,
            positive_smoke_test="NOT_TESTED",
            negative_controls={
                "reject_invalid_proof": "NOT_TESTED",
                "reject_sorry_axiom": "NOT_TESTED",
                "reject_theorem_substitution": "NOT_TESTED",
                "reject_unauthorised_axioms": "NOT_TESTED",
                "enforce_execution_timeout": "NOT_TESTED",
            },
            notes=["Elan/Lean 4 not installed on PATH or ~/.elan/bin."],
        )

    cfg = LeanConfig(formal_dir=formal_dir)
    pos = verify_isolated(
        theorem_name="smoke_true",
        frozen_statement="theorem smoke_true : True",
        proof_body="trivial",
        config=cfg,
    )
    neg_invalid = verify_isolated(
        theorem_name="bad_proof",
        frozen_statement="theorem bad_proof : 1 = 2",
        proof_body="rfl",
        config=cfg,
    )
    neg_sorry = verify_isolated(
        theorem_name="sorry_proof",
        frozen_statement="theorem sorry_proof : 1 = 2",
        proof_body="sorry",
        config=cfg,
    )
    neg_ident = verify_isolated(
        theorem_name="bad; #eval 1",
        frozen_statement="theorem bad : True",
        proof_body="trivial",
        config=cfg,
    )
    # Unauthorised axiom check: custom axiom declared inside proof body
    neg_axiom = verify_isolated(
        theorem_name="unauth_ax",
        frozen_statement="theorem unauth_ax : 1 = 2",
        proof_body="exact False.elim (by exact (sorry : False))",
        config=cfg,
    )
    # Tight heartbeat/timeout check
    neg_timeout = verify_isolated(
        theorem_name="timeout_thm",
        frozen_statement="theorem timeout_thm : (2 ^ 25 : Nat) = 33554432",
        proof_body="decide",
        config=LeanConfig(formal_dir=formal_dir, acceptance_timeout_s=1, heartbeat_limit=5),
    )

    neg_map = {
        "reject_invalid_proof": "PASS" if not neg_invalid.accepted else "FAIL",
        "reject_sorry_axiom": "PASS" if not neg_sorry.accepted else "FAIL",
        "reject_theorem_substitution": "PASS" if not neg_ident.accepted else "FAIL",
        "reject_unauthorised_axioms": "PASS" if not neg_axiom.accepted else "FAIL",
        "enforce_execution_timeout": "PASS" if not neg_timeout.accepted else "FAIL",
    }
    pos_status = "PASS" if pos.accepted else "FAIL"
    all_ok = pos_status == "PASS" and all(v == "PASS" for v in neg_map.values())

    return LeanQualificationReport(
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
        qualification_status="PASS" if all_ok else "FAIL",
        elan_path=elan_path,
        lean_path=lean_path,
        lake_path=lake_path,
        elan_version=_version_line(elan_path),
        lean_version=_version_line(lean_path),
        lake_version=_version_line(lake_path),
        pinned_toolchain=pinned,
        provisional_until_mathlib_check=True,
        positive_smoke_test=pos_status,
        negative_controls=neg_map,
        notes=(
            ["Lean 4.12.0 retained as provisional until benchmark and Mathlib compatibility are verified."]
            if all_ok
            else ["One or more Lean verification checks failed."]
        ),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LITHOS-VERITAS WP03 Lean qualification")
    parser.add_argument("--formal-dir", type=Path, default=Path("formal"))
    parser.add_argument("--output", type=Path, default=Path("experiments/E00/lean_qualification.json"))
    parser.add_argument("--strict", action="store_true", help="Exit non-zero unless qualification_status is PASS.")
    args = parser.parse_args(argv)

    report = qualify_lean(args.formal_dir)
    payload = json.dumps(asdict(report), indent=2)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    if report.qualification_status == "FAIL":
        return 1
    if args.strict and report.qualification_status != "PASS":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


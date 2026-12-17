"""Isolated Lean 4 verification, frozen statement integrity, and axiom auditing."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Callable


DEFAULT_FORBIDDEN_AXIOMS: tuple[str, ...] = (
    "sorryAx",
    "Lean.ofReduceBool",
    "Lean.trustCompiler",
)


@dataclass(frozen=True)
class LeanConfig:
    """Configuration for isolated final-acceptance Lean verification."""

    formal_dir: Path = Path("formal")
    acceptance_timeout_s: int = 60
    heartbeat_limit: int = 200_000
    forbidden_axioms: tuple[str, ...] = DEFAULT_FORBIDDEN_AXIOMS


@dataclass(frozen=True)
class VerificationResult:
    """Outcome of fresh isolated Lean verification and axiom audit."""

    accepted: bool
    theorem_name: str
    statement_hash: str
    proof_hash: str
    axioms_used: list[str] = field(default_factory=list)
    forbidden_axioms_found: list[str] = field(default_factory=list)
    wall_time_s: float = 0.0
    returncode: int = -1
    stderr: str = ""
    error_reason: str | None = None


def sha256_text(text: str) -> str:
    """Return canonical SHA-256 hex digest of normalized text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_isolated_check_source(
    theorem_name: str,
    frozen_statement: str,
    proof_body: str,
    heartbeat_limit: int = 200_000,
) -> str:
    """Construct an isolated Lean 4 source unit for fresh-process acceptance.

    The frozen theorem statement is placed verbatim; the candidate proof body
    fills the proof term/tactic block, followed by `#print axioms`.
    """
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_'.]*", theorem_name):
        raise ValueError(f"Invalid Lean theorem identifier: {theorem_name!r}")

    stmt = frozen_statement.strip()
    body = proof_body.strip()
    if not stmt:
        raise ValueError("Frozen theorem statement must be non-empty.")
    if not body:
        raise ValueError("Proof body must be non-empty.")

    return (
        f"set_option maxHeartbeats {heartbeat_limit}\n\n"
        f"{stmt} := by\n"
        f"  {body}\n\n"
        f"#print axioms {theorem_name}\n"
    )


def parse_axioms_output(stdout: str) -> list[str]:
    """Extract axiom names from Lean `#print axioms` output."""
    axioms: list[str] = []
    # Format: "'<name>' depends on axioms: [propext, Classical.choice, Quot.sound]"
    # or "'<name>' does not depend on any axioms"
    bracket_match = re.search(r"depends on axioms:\s*\[([^\]]*)\]", stdout)
    if bracket_match:
        raw = bracket_match.group(1).strip()
        if raw:
            axioms = [item.strip() for item in raw.split(",") if item.strip()]
    return axioms


def audit_axioms(
    stdout: str,
    forbidden_axioms: tuple[str, ...] = DEFAULT_FORBIDDEN_AXIOMS,
) -> tuple[list[str], list[str]]:
    """Return (axioms_used, forbidden_axioms_found) from Lean stdout."""
    used = parse_axioms_output(stdout)
    forbidden = [ax for ax in used if ax in forbidden_axioms]
    return used, forbidden


RunnerFn = Callable[[list[str], str, Path, int], subprocess.CompletedProcess[str]]


def _resolve_lean_bin() -> str:
    found = shutil.which("lean")
    if found:
        return found
    elan_lean = Path.home() / ".elan" / "bin" / "lean"
    if elan_lean.exists() and os.access(elan_lean, os.X_OK):
        return str(elan_lean)
    return "lean"


def _default_lean_runner(
    cmd: list[str],
    source_text: str,
    cwd: Path,
    timeout_s: int,
) -> subprocess.CompletedProcess[str]:
    if cmd and cmd[0] == "lean":
        cmd = [_resolve_lean_bin(), *cmd[1:]]
    return subprocess.run(
        cmd,
        input=source_text,
        capture_output=True,
        text=True,
        cwd=str(cwd) if cwd.exists() else None,
        timeout=timeout_s,
        check=False,
    )


def verify_isolated(
    theorem_name: str,
    frozen_statement: str,
    proof_body: str,
    config: LeanConfig | None = None,
    runner: RunnerFn | None = None,
) -> VerificationResult:
    """Verify a candidate proof in a fresh isolated Lean process with axiom audit."""
    cfg = config if config is not None else LeanConfig()
    exec_fn = runner if runner is not None else _default_lean_runner

    stmt_hash = sha256_text(frozen_statement.strip())
    proof_hash = sha256_text(proof_body.strip())

    try:
        source = build_isolated_check_source(
            theorem_name=theorem_name,
            frozen_statement=frozen_statement,
            proof_body=proof_body,
            heartbeat_limit=cfg.heartbeat_limit,
        )
    except ValueError as exc:
        return VerificationResult(
            accepted=False,
            theorem_name=theorem_name,
            statement_hash=stmt_hash,
            proof_hash=proof_hash,
            error_reason=str(exc),
        )

    cmd = ["lean", "--stdin"]
    t0 = time.monotonic()
    try:
        proc = exec_fn(cmd, source, cfg.formal_dir, cfg.acceptance_timeout_s)
    except subprocess.TimeoutExpired:
        return VerificationResult(
            accepted=False,
            theorem_name=theorem_name,
            statement_hash=stmt_hash,
            proof_hash=proof_hash,
            wall_time_s=time.monotonic() - t0,
            error_reason=f"Verification timed out after {cfg.acceptance_timeout_s}s",
        )
    except FileNotFoundError:
        return VerificationResult(
            accepted=False,
            theorem_name=theorem_name,
            statement_hash=stmt_hash,
            proof_hash=proof_hash,
            wall_time_s=time.monotonic() - t0,
            error_reason="Lean binary not found on PATH",
        )

    wall_s = time.monotonic() - t0
    axioms_used, forbidden_found = audit_axioms(proc.stdout, cfg.forbidden_axioms)

    if proc.returncode != 0:
        return VerificationResult(
            accepted=False,
            theorem_name=theorem_name,
            statement_hash=stmt_hash,
            proof_hash=proof_hash,
            axioms_used=axioms_used,
            forbidden_axioms_found=forbidden_found,
            wall_time_s=wall_s,
            returncode=proc.returncode,
            stderr=proc.stderr,
            error_reason="Lean exited non-zero",
        )

    if forbidden_found:
        return VerificationResult(
            accepted=False,
            theorem_name=theorem_name,
            statement_hash=stmt_hash,
            proof_hash=proof_hash,
            axioms_used=axioms_used,
            forbidden_axioms_found=forbidden_found,
            wall_time_s=wall_s,
            returncode=proc.returncode,
            stderr=proc.stderr,
            error_reason=f"Forbidden axioms detected: {', '.join(forbidden_found)}",
        )

    # Ensure #print axioms actually executed and reported on the target theorem
    if "depends on axioms:" not in proc.stdout and "does not depend on any axioms" not in proc.stdout:
        return VerificationResult(
            accepted=False,
            theorem_name=theorem_name,
            statement_hash=stmt_hash,
            proof_hash=proof_hash,
            axioms_used=axioms_used,
            forbidden_axioms_found=forbidden_found,
            wall_time_s=wall_s,
            returncode=proc.returncode,
            stderr=proc.stderr,
            error_reason="Axiom audit output missing from Lean stdout",
        )

    return VerificationResult(
        accepted=True,
        theorem_name=theorem_name,
        statement_hash=stmt_hash,
        proof_hash=proof_hash,
        axioms_used=axioms_used,
        forbidden_axioms_found=[],
        wall_time_s=wall_s,
        returncode=proc.returncode,
        stderr=proc.stderr,
        error_reason=None,
    )


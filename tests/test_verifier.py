"""Tests for isolated Lean verification and axiom auditing."""

from pathlib import Path
import subprocess

from veritas.verifier import (
    LeanConfig,
    audit_axioms,
    build_isolated_check_source,
    verify_isolated,
)


def test_build_isolated_check_source() -> None:
    src = build_isolated_check_source(
        theorem_name="add_comm_demo",
        frozen_statement="theorem add_comm_demo (a b : Nat) : a + b = b + a",
        proof_body="omega",
        heartbeat_limit=100_000,
    )
    assert "set_option maxHeartbeats 100000" in src
    assert "theorem add_comm_demo (a b : Nat) : a + b = b + a := by" in src
    assert "#print axioms add_comm_demo" in src


def test_audit_axioms_clean_and_forbidden() -> None:
    used, forbidden = audit_axioms(
        "'thm1' depends on axioms: [propext, Classical.choice, Quot.sound]"
    )
    assert used == ["propext", "Classical.choice", "Quot.sound"]
    assert forbidden == []

    used2, forbidden2 = audit_axioms("'thm2' depends on axioms: [propext, sorryAx]")
    assert "sorryAx" in used2
    assert forbidden2 == ["sorryAx"]


def test_verify_isolated_accepts_valid_proof() -> None:
    def fake_runner(cmd: list[str], source: str, cwd: Path, timeout: int) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=0,
            stdout="'add_comm_demo' depends on axioms: [propext]\n",
            stderr="",
        )

    res = verify_isolated(
        theorem_name="add_comm_demo",
        frozen_statement="theorem add_comm_demo (a b : Nat) : a + b = b + a",
        proof_body="omega",
        config=LeanConfig(),
        runner=fake_runner,
    )
    assert res.accepted is True
    assert res.axioms_used == ["propext"]
    assert res.forbidden_axioms_found == []


def test_verify_isolated_rejects_missing_axiom_audit() -> None:
    def fake_runner(cmd: list[str], source: str, cwd: Path, timeout: int) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    res = verify_isolated(
        theorem_name="add_comm_demo",
        frozen_statement="theorem add_comm_demo (a b : Nat) : a + b = b + a",
        proof_body="omega",
        runner=fake_runner,
    )
    assert res.accepted is False
    assert "Axiom audit output missing" in (res.error_reason or "")


def test_verify_isolated_handles_timeout() -> None:
    def timeout_runner(cmd: list[str], source: str, cwd: Path, timeout: int) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout)

    res = verify_isolated(
        theorem_name="slow_thm",
        frozen_statement="theorem slow_thm : True",
        proof_body="trivial",
        config=LeanConfig(acceptance_timeout_s=5),
        runner=timeout_runner,
    )
    assert res.accepted is False
    assert "timed out" in (res.error_reason or "").lower()


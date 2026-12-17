"""Mandatory negative-control tests enforcing non-negotiable engineering rules."""

from pathlib import Path
import subprocess
import pytest

from veritas.inference import (
    CpuOffloadViolationError,
    InferenceConfig,
    InferenceEngine,
    VramBudgetError,
    check_vram_residency,
)
from veritas.pilot import PilotConfigError, validate_pilot_config
from veritas.verifier import verify_isolated


def test_negative_control_rejects_sorry_axiom() -> None:
    def sorry_runner(cmd: list[str], source: str, cwd: Path, timeout: int) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=0,
            stdout="'fake_thm' depends on axioms: [propext, sorryAx]\n",
            stderr="",
        )

    res = verify_isolated(
        theorem_name="fake_thm",
        frozen_statement="theorem fake_thm : 1 = 2",
        proof_body="sorry",
        runner=sorry_runner,
    )
    assert res.accepted is False
    assert "sorryAx" in res.forbidden_axioms_found


def test_negative_control_rejects_trust_compiler_and_reduce_bool() -> None:
    for bad_ax in ("Lean.trustCompiler", "Lean.ofReduceBool"):
        def runner(cmd: list[str], source: str, cwd: Path, timeout: int, ax=bad_ax) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=0,
                stdout=f"'t' depends on axioms: [{ax}]\n",
                stderr="",
            )

        res = verify_isolated(
            theorem_name="t",
            frozen_statement="theorem t : True",
            proof_body="native_decide",
            runner=runner,
        )
        assert res.accepted is False
        assert bad_ax in res.forbidden_axioms_found


def test_negative_control_rejects_invalid_theorem_identifier() -> None:
    res = verify_isolated(
        theorem_name="bad; #eval IO.println 1",
        frozen_statement="theorem bad : True",
        proof_body="trivial",
    )
    assert res.accepted is False
    assert "Invalid Lean theorem identifier" in (res.error_reason or "")


def test_negative_control_forbids_silent_cpu_offload() -> None:
    cfg_bad = InferenceConfig(model_id="7b-bf16", precision="BF16", allow_cpu_offload=True)
    with pytest.raises(CpuOffloadViolationError):
        InferenceEngine(cfg_bad)

    cfg_ok = InferenceConfig(model_id="4b-int4", precision="INT4", max_vram_gib=14.0, allow_cpu_offload=False)
    with pytest.raises(CpuOffloadViolationError):
        check_vram_residency(cfg_ok, measured_vram_gib=4.0, cpu_offload_detected=True)


def test_negative_control_forbids_vram_overrun() -> None:
    cfg = InferenceConfig(model_id="7b-bf16", precision="BF16", max_vram_gib=14.0, allow_cpu_offload=False)
    with pytest.raises(VramBudgetError):
        check_vram_residency(cfg, measured_vram_gib=15.5, cpu_offload_detected=False)


def test_negative_control_pilot_config_invariants() -> None:
    valid = {
        "evidence_level": "E1",
        "inference": {"allow_cpu_offload": False, "measure_load_unload_energy": True},
        "verification": {"require_fresh_acceptance": True, "require_axiom_audit": True},
    }
    validate_pilot_config(valid)

    bad_offload = {
        "evidence_level": "E1",
        "inference": {"allow_cpu_offload": True, "measure_load_unload_energy": True},
        "verification": {"require_fresh_acceptance": True, "require_axiom_audit": True},
    }
    with pytest.raises(PilotConfigError):
        validate_pilot_config(bad_offload)

    bad_audit = {
        "evidence_level": "E1",
        "inference": {"allow_cpu_offload": False, "measure_load_unload_energy": True},
        "verification": {"require_fresh_acceptance": True, "require_axiom_audit": False},
    }
    with pytest.raises(PilotConfigError):
        validate_pilot_config(bad_audit)


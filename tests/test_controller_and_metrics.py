"""Tests for frozen manifest integrity, shared JEVAS controller, and evaluation metrics."""

import json
from pathlib import Path
import pytest

from veritas.controller import (
    Action,
    AttemptBucket,
    ControllerState,
    JevasController,
    LaplaceSuccessEstimator,
    PhysicalEnergyCost,
    TokenProxyCost,
)
from veritas.manifest import ManifestIntegrityError, load_manifest
from veritas.metrics import TaskOutcome, compute_auec, compute_epvs, coverage_at_budget, kendall_tau_b
from veritas.verifier import sha256_text


def test_load_manifest_and_integrity_guards(tmp_path: Path) -> None:
    stmt = "theorem add_zero (n : Nat) : n + 0 = n"
    manifest = tmp_path / "dev.jsonl"
    row = {
        "task_id": "t1",
        "theorem_name": "add_zero",
        "frozen_statement": stmt,
        "statement_hash": sha256_text(stmt),
        "split": "dev",
        "source": "sanity",
    }
    manifest.write_text(json.dumps(row) + "\n", encoding="utf-8")

    tasks = load_manifest(manifest, expected_split="dev")
    assert len(tasks) == 1
    assert tasks[0].task_id == "t1"

    with pytest.raises(ManifestIntegrityError):
        load_manifest(manifest, expected_split="test")

    bad_row = dict(row, statement_hash="0" * 64)
    manifest.write_text(json.dumps(bad_row) + "\n", encoding="utf-8")
    with pytest.raises(ManifestIntegrityError):
        load_manifest(manifest)


def test_jevas_shared_controller_interchangeable_costs() -> None:
    est = LaplaceSuccessEstimator()
    for _ in range(5):
        est.record("type_mismatch", AttemptBucket.ZERO, "neural_4b", True)
        est.record("type_mismatch", AttemptBucket.ZERO, "symbolic_simp", True)

    state = ControllerState(
        diagnostic_class="type_mismatch",
        attempt_bucket=AttemptBucket.ZERO,
        remaining_budget_j=50.0,
        available_vram_gib=14.0,
    )
    actions = [
        Action("neural_4b", "neural", required_vram_gib=3.0),
        Action("symbolic_simp", "symbolic", required_vram_gib=0.0),
        Action("too_large", "neural", required_vram_gib=15.0),
    ]

    # Under physical energy: symbolic_simp is cheaper (2 J vs 20 J)
    ctrl_phys = JevasController(
        est,
        PhysicalEnergyCost({("type_mismatch", "neural_4b"): 20.0, ("type_mismatch", "symbolic_simp"): 2.0}),
    )
    assert ctrl_phys.select_action(state, actions).action_id == "symbolic_simp"  # type: ignore[union-attr]

    # Under token proxy where symbolic has high proxy cost and neural has low token cost
    ctrl_tok = JevasController(
        est,
        TokenProxyCost({"neural_4b": 100.0, "symbolic_simp": 500.0}),
    )
    assert ctrl_tok.select_action(state, actions).action_id == "neural_4b"  # type: ignore[union-attr]

    # Zero-budget state returns None
    exhausted = ControllerState("type_mismatch", AttemptBucket.ZERO, remaining_budget_j=0.0, available_vram_gib=14.0)
    assert ctrl_phys.select_action(exhausted, actions) is None


def test_symbolic_nonzero_proxy_cost_enforced() -> None:
    with pytest.raises(ValueError):
        TokenProxyCost({}, symbolic_proxy_cost=0.0)


def test_auec_epvs_and_kendall_tau() -> None:
    outcomes = [
        TaskOutcome("t1", verified=True, energy_j=10.0),
        TaskOutcome("t2", verified=True, energy_j=30.0),
        TaskOutcome("t3", verified=False, energy_j=40.0),
        TaskOutcome("t4", verified=False, energy_j=40.0),
    ]
    assert coverage_at_budget(outcomes, 10.0) == pytest.approx(0.25)
    assert coverage_at_budget(outcomes, 30.0) == pytest.approx(0.50)

    # Grid [10, 30, 50]: coverages [0.25, 0.50, 0.50] -> area = 0.5*(0.25+0.5)*20 + 0.5*(0.5+0.5)*20 = 7.5 + 10 = 17.5 / 40 = 0.4375
    assert compute_auec(outcomes, [10.0, 30.0, 50.0]) == pytest.approx(0.4375)
    assert compute_epvs(outcomes) == pytest.approx((10.0 + 30.0 + 40.0 + 40.0) / 2.0)

    all_failed = [TaskOutcome("t1", verified=False, energy_j=20.0)]
    assert compute_epvs(all_failed) is None

    # Perfect inversion -> tau = -1.0
    assert kendall_tau_b([1.0, 2.0, 3.0], [30.0, 20.0, 10.0]) == pytest.approx(-1.0)


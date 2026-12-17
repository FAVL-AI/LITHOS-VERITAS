"""Shared JEVAS controller with interchangeable cost functions.

Implements one controller with identical action space, state abstraction,
success estimator, budget constraints, and deterministic tie-breaking.
Only the action-ranking cost function changes across policies.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol


class AttemptBucket(str, Enum):
    ZERO = "0"
    ONE = "1"
    TWO_PLUS = "2+"

    @classmethod
    def from_count(cls, attempts: int) -> AttemptBucket:
        if attempts <= 0:
            return cls.ZERO
        if attempts == 1:
            return cls.ONE
        return cls.TWO_PLUS


@dataclass(frozen=True)
class ControllerState:
    """Discrete state abstraction: diagnostic_class x attempt_bucket."""

    diagnostic_class: str
    attempt_bucket: AttemptBucket
    remaining_budget_j: float
    available_vram_gib: float


@dataclass(frozen=True)
class Action:
    """A candidate neural, symbolic, or recovery action."""

    action_id: str
    kind: str  # "neural" | "symbolic" | "recovery"
    required_vram_gib: float = 0.0


class CostFunction(Protocol):
    """Interchangeable action-ranking cost function."""

    def estimate_cost(self, state: ControllerState, action: Action) -> float:
        """Return strictly positive cost estimate for ranking (nonzero for symbolic)."""
        ...


class PhysicalEnergyCost:
    """B6 (Full JEVAS): calibrated physical energy estimate in joules."""

    def __init__(self, table: dict[tuple[str, str], float], default_j: float = 10.0) -> None:
        self._table = table
        self._default_j = default_j

    def estimate_cost(self, state: ControllerState, action: Action) -> float:
        return max(1e-6, self._table.get((state.diagnostic_class, action.action_id), self._default_j))


class TokenProxyCost:
    """B5: token-based proxy cost with explicit nonzero proxy cost for symbolic actions."""

    def __init__(
        self,
        token_table: dict[str, float],
        symbolic_proxy_cost: float = 50.0,
        default_tokens: float = 500.0,
    ) -> None:
        if symbolic_proxy_cost <= 0:
            raise ValueError("Symbolic actions must receive a defined nonzero proxy cost.")
        self._token_table = token_table
        self._symbolic_proxy_cost = symbolic_proxy_cost
        self._default_tokens = default_tokens

    def estimate_cost(self, state: ControllerState, action: Action) -> float:
        if action.kind == "symbolic":
            return self._token_table.get(action.action_id, self._symbolic_proxy_cost)
        return max(1e-6, self._token_table.get(action.action_id, self._default_tokens))


class LaplaceSuccessEstimator:
    """Laplace-smoothed empirical success estimator with hierarchical backoff."""

    def __init__(self) -> None:
        # (diagnostic_class, attempt_bucket, action_id) -> [successes, attempts]
        self._cell_counts: dict[tuple[str, AttemptBucket, str], list[int]] = {}
        # Backoff: action_id -> [successes, attempts]
        self._action_counts: dict[str, list[int]] = {}

    def record(self, diagnostic_class: str, bucket: AttemptBucket, action_id: str, success: bool) -> None:
        key = (diagnostic_class, bucket, action_id)
        cell = self._cell_counts.setdefault(key, [0, 0])
        cell[1] += 1
        if success:
            cell[0] += 1

        act = self._action_counts.setdefault(action_id, [0, 0])
        act[1] += 1
        if success:
            act[0] += 1

    def predict(self, state: ControllerState, action: Action, min_cell_attempts: int = 3) -> float:
        key = (state.diagnostic_class, state.attempt_bucket, action.action_id)
        cell = self._cell_counts.get(key)
        if cell is not None and cell[1] >= min_cell_attempts:
            return (cell[0] + 1.0) / (cell[1] + 2.0)

        act = self._action_counts.get(action.action_id)
        if act is not None and act[1] > 0:
            return (act[0] + 1.0) / (act[1] + 2.0)

        return 0.5  # Uninformative Laplace prior (0+1)/(0+2)


class JevasController:
    """Single shared controller enforcing identical constraints and tie-breaking."""

    def __init__(
        self,
        estimator: LaplaceSuccessEstimator,
        cost_fn: CostFunction,
        eps: float = 1e-6,
    ) -> None:
        self.estimator = estimator
        self.cost_fn = cost_fn
        self.eps = eps

    def feasible_actions(self, state: ControllerState, actions: list[Action]) -> list[Action]:
        if state.remaining_budget_j <= 0:
            return []
        return [a for a in actions if a.required_vram_gib <= state.available_vram_gib]

    def select_action(self, state: ControllerState, actions: list[Action]) -> Action | None:
        feasible = self.feasible_actions(state, actions)
        if not feasible:
            return None

        def rank_key(action: Action) -> tuple[float, str]:
            p_succ = self.estimator.predict(state, action)
            cost = self.cost_fn.estimate_cost(state, action)
            # Minimize negative ratio to maximize p_succ/(cost+eps); break ties by smallest action_id
            return (-(p_succ / (cost + self.eps)), action.action_id)

        return min(feasible, key=rank_key)

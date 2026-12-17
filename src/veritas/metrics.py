"""Primary (AUEC), supporting (EPVS), and cost-proxy ranking metrics."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence


@dataclass(frozen=True)
class TaskOutcome:
    """Per-task outcome for frontier and EPVS evaluation."""

    task_id: str
    verified: bool
    energy_j: float


def coverage_at_budget(outcomes: Sequence[TaskOutcome], budget_j: float) -> float:
    """Fraction of tasks verified within the given per-problem energy budget."""
    if not outcomes:
        raise ValueError("outcomes must be non-empty.")
    solved = sum(1 for o in outcomes if o.verified and o.energy_j <= budget_j)
    return solved / len(outcomes)


def compute_auec(outcomes: Sequence[TaskOutcome], budget_grid_j: Sequence[float]) -> float:
    """Normalised Area Under the Energy-Coverage Curve over a preregistered budget grid.

    Uses trapezoidal integration over [B_min, B_max] divided by (B_max - B_min).
    """
    if len(budget_grid_j) < 2:
        raise ValueError("budget_grid_j must contain at least 2 points.")
    grid = sorted(budget_grid_j)
    b_min, b_max = grid[0], grid[-1]
    if b_max <= b_min:
        raise ValueError("B_max must be strictly greater than B_min.")

    coverages = [coverage_at_budget(outcomes, b) for b in grid]
    area = 0.0
    for i in range(1, len(grid)):
        dx = grid[i] - grid[i - 1]
        area += 0.5 * (coverages[i] + coverages[i - 1]) * dx
    return area / (b_max - b_min)


def compute_epvs(outcomes: Sequence[TaskOutcome]) -> float | None:
    """Energy Per Verified Solution (returns None if 0 tasks are verified)."""
    if not outcomes:
        raise ValueError("outcomes must be non-empty.")
    total_energy = sum(o.energy_j for o in outcomes)
    total_verified = sum(1 for o in outcomes if o.verified)
    if total_verified == 0:
        return None
    return total_energy / total_verified


def kendall_tau_b(x: Sequence[float], y: Sequence[float]) -> float:
    """Compute Kendall's tau-b rank correlation between two cost/ranking vectors."""
    if len(x) != len(y) or len(x) < 2:
        raise ValueError("x and y must have equal length >= 2.")
    n = len(x)
    concordant = 0
    discordant = 0
    ties_x = 0
    ties_y = 0
    for i in range(n):
        for j in range(i + 1, n):
            dx = x[i] - x[j]
            dy = y[i] - y[j]
            if dx == 0 and dy == 0:
                continue
            if dx == 0:
                ties_x += 1
            elif dy == 0:
                ties_y += 1
            elif dx * dy > 0:
                concordant += 1
            else:
                discordant += 1
    denom = ((concordant + discordant + ties_x) * (concordant + discordant + ties_y)) ** 0.5
    if denom == 0:
        return 0.0
    return (concordant - discordant) / denom


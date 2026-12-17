"""Frozen theorem statement manifest loader and split-integrity guardrails."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path

from veritas.verifier import sha256_text


class ManifestIntegrityError(ValueError):
    """Raised when a frozen theorem manifest fails hash or split validation."""


@dataclass(frozen=True)
class TheoremTask:
    """A single frozen theorem-proving task."""

    task_id: str
    theorem_name: str
    frozen_statement: str
    statement_hash: str
    split: str  # "dev" or "test"
    source: str = ""


def load_manifest(path: Path, expected_split: str | None = None) -> list[TheoremTask]:
    """Load a JSONL manifest of frozen theorem tasks and verify SHA-256 hashes."""
    if not path.exists():
        raise FileNotFoundError(f"Manifest not found: {path}")

    tasks: list[TheoremTask] = []
    seen_ids: set[str] = set()
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        row = json.loads(line)
        task_id = str(row["task_id"])
        if task_id in seen_ids:
            raise ManifestIntegrityError(f"Duplicate task_id {task_id!r} at line {lineno}")
        seen_ids.add(task_id)

        stmt = str(row["frozen_statement"]).strip()
        declared_hash = str(row["statement_hash"])
        actual_hash = sha256_text(stmt)
        if declared_hash != actual_hash:
            raise ManifestIntegrityError(
                f"Statement hash mismatch for {task_id!r}: expected {declared_hash}, got {actual_hash}"
            )

        split = str(row.get("split", "dev"))
        if split not in {"dev", "test"}:
            raise ManifestIntegrityError(f"Invalid split {split!r} for {task_id!r}")
        if expected_split is not None and split != expected_split:
            raise ManifestIntegrityError(
                f"Split leakage guard: expected {expected_split!r}, found {split!r} for {task_id!r}"
            )

        tasks.append(
            TheoremTask(
                task_id=task_id,
                theorem_name=str(row["theorem_name"]),
                frozen_statement=stmt,
                statement_hash=declared_hash,
                split=split,
                source=str(row.get("source", "")),
            )
        )
    return tasks


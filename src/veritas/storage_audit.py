"""WP01: Read-only storage qualification and cache utilization audit."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
from typing import Any
import yaml


@dataclass(frozen=True)
class FilesystemCheck:
    role: str
    path: str
    exists: bool
    device_id: int | None
    total_gib: float
    used_gib: float
    free_gib: float
    used_pct: float
    meets_minimum_100_gib: bool
    meets_recommended_150_gib: bool


@dataclass(frozen=True)
class DirectorySize:
    path: str
    size_bytes: int
    size_gib: float


@dataclass
class StorageAuditReport:
    timestamp_utc: str
    min_free_gib: float
    recommended_free_gib: float
    qualification_status: str  # PASS | BLOCKED
    filesystems: list[FilesystemCheck] = field(default_factory=list)
    cache_directories: list[DirectorySize] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _dir_size_bytes(path: Path) -> int:
    """Compute directory size in bytes (read-only, skips unreadable entries)."""
    if not path.exists():
        return 0
    total = 0
    for root, _dirs, files in os.walk(path, followlinks=False):
        for fname in files:
            fpath = Path(root) / fname
            try:
                if not fpath.is_symlink():
                    total += fpath.stat().st_size
            except OSError:
                continue
    return total


def _check_fs(role: str, path: Path, min_gib: float, rec_gib: float) -> FilesystemCheck:
    exists = path.exists()
    probe = path if exists else path.parent
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    usage = shutil.disk_usage(probe)
    gib = 1024.0 ** 3
    free_gib = round(usage.free / gib, 2)
    try:
        dev_id: int | None = os.stat(probe).st_dev
    except OSError:
        dev_id = None
    return FilesystemCheck(
        role=role,
        path=str(path),
        exists=exists,
        device_id=dev_id,
        total_gib=round(usage.total / gib, 2),
        used_gib=round(usage.used / gib, 2),
        free_gib=free_gib,
        used_pct=round((usage.used / usage.total) * 100.0, 1) if usage.total > 0 else 0.0,
        meets_minimum_100_gib=free_gib >= min_gib,
        meets_recommended_150_gib=free_gib >= rec_gib,
    )


def run_storage_audit(
    config_path: Path | None = None,
    home_dir: Path | None = None,
    project_root: Path | None = None,
) -> StorageAuditReport:
    """Run read-only storage audit across experiment, Lean, and model-cache paths."""
    cfg: dict[str, Any] = {}
    if config_path is not None and config_path.exists():
        cfg = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    storage_cfg = cfg.get("storage", {})
    min_gib = float(storage_cfg.get("min_free_gib", 100.0))
    rec_gib = float(storage_cfg.get("recommended_free_gib", 150.0))

    home = home_dir or Path.home()
    root = project_root or Path(".")

    targets = [
        ("experiment_outputs", root / "experiments" / "E00"),
        ("lean_formal_project", root / "formal"),
        ("lean_elan_home", home / ".elan"),
        ("hf_model_cache", home / ".cache" / "huggingface"),
        ("torch_cache", home / ".cache" / "torch"),
    ]
    fs_checks = [_check_fs(role, p, min_gib, rec_gib) for role, p in targets]

    cache_root = home / ".cache"
    cache_dirs: list[DirectorySize] = []
    if cache_root.exists():
        for entry in sorted(cache_root.iterdir()):
            if entry.is_dir() and not entry.is_symlink():
                sz = _dir_size_bytes(entry)
                if sz > 0:
                    cache_dirs.append(
                        DirectorySize(
                            path=str(entry),
                            size_bytes=sz,
                            size_gib=round(sz / (1024.0 ** 3), 3),
                        )
                    )
    trash_dir = home / ".local" / "share" / "Trash"
    if trash_dir.exists():
        sz = _dir_size_bytes(trash_dir)
        if sz > 0:
            cache_dirs.append(
                DirectorySize(
                    path=str(trash_dir),
                    size_bytes=sz,
                    size_gib=round(sz / (1024.0 ** 3), 3),
                )
            )
    cache_dirs.sort(key=lambda d: d.size_bytes, reverse=True)

    all_meet_min = all(f.meets_minimum_100_gib for f in fs_checks)
    status = "PASS" if all_meet_min else "BLOCKED"
    notes: list[str] = []
    if not all_meet_min:
        lowest = min(fs_checks, key=lambda f: f.free_gib)
        notes.append(
            f"Free space {lowest.free_gib:.2f} GiB on {lowest.role} ({lowest.path}) "
            f"is below minimum {min_gib:.1f} GiB."
        )
    notes.append("Read-only audit: no files were deleted or relocated.")

    return StorageAuditReport(
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
        min_free_gib=min_gib,
        recommended_free_gib=rec_gib,
        qualification_status=status,
        filesystems=fs_checks,
        cache_directories=cache_dirs[:20],
        notes=notes,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LITHOS-VERITAS WP01 read-only storage audit")
    parser.add_argument("--config", type=Path, default=Path("configs/hardware.yaml"))
    parser.add_argument("--output", type=Path, default=Path("experiments/E00/storage_audit.json"))
    args = parser.parse_args(argv)

    report = run_storage_audit(config_path=args.config)
    payload = json.dumps(asdict(report), indent=2)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


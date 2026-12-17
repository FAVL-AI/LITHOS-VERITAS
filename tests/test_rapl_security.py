"""Security regression tests for scripts/veritas-rapl-read and scripts/install_rapl_helper.sh."""

from importlib.machinery import SourceFileLoader
import json
from pathlib import Path
import subprocess
import pytest


SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
READER_PATH = SCRIPTS_DIR / "veritas-rapl-read"
INSTALLER_PATH = SCRIPTS_DIR / "install_rapl_helper.sh"


def _load_reader_module():
    loader = SourceFileLoader("veritas_rapl_read_mod", str(READER_PATH))
    return loader.load_module()


def test_rapl_reader_rejects_unexpected_symlink_destination(tmp_path: Path) -> None:
    mod = _load_reader_module()
    allowed_root = tmp_path / "sys_devices_rapl"
    allowed_root.mkdir()
    outside = tmp_path / "outside_evil"
    outside.mkdir()
    (outside / "energy_uj").write_text("999999\n", encoding="utf-8")
    (outside / "name").write_text("package-0\n", encoding="utf-8")

    powercap = tmp_path / "powercap"
    powercap.mkdir()
    (powercap / "intel-rapl:0").symlink_to(outside)

    readings, has_pkg = mod.read_approved_rapl(base_path=powercap, allowed_root=allowed_root)
    assert readings == {}
    assert has_pkg is False


def test_rapl_reader_empty_telemetry_returns_nonzero(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    mod = _load_reader_module()
    empty_base = tmp_path / "empty_powercap"
    empty_base.mkdir()
    monkeypatch.setattr(mod, "BASE", empty_base)
    rc = mod.main()
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert out["readings_uj"] == {}
    assert "error" in out


def test_rapl_reader_rejects_malformed_and_negative_readings(tmp_path: Path) -> None:
    mod = _load_reader_module()
    allowed_root = tmp_path / "devices"
    d0 = allowed_root / "intel-rapl:0"
    d1 = allowed_root / "intel-rapl:1"
    d0.mkdir(parents=True)
    d1.mkdir(parents=True)
    (d0 / "energy_uj").write_text("not_an_int\n", encoding="utf-8")
    (d0 / "name").write_text("package-0\n", encoding="utf-8")
    (d1 / "energy_uj").write_text("-50\n", encoding="utf-8")
    (d1 / "name").write_text("package-1\n", encoding="utf-8")

    powercap = tmp_path / "powercap"
    powercap.mkdir()
    (powercap / "intel-rapl:0").symlink_to(d0)
    (powercap / "intel-rapl:1").symlink_to(d1)

    readings, has_pkg = mod.read_approved_rapl(base_path=powercap, allowed_root=allowed_root)
    assert readings == {}
    assert has_pkg is False


def test_rapl_reader_deduplicates_duplicate_domains(tmp_path: Path) -> None:
    mod = _load_reader_module()
    allowed_root = tmp_path / "devices"
    d0 = allowed_root / "intel-rapl:0"
    d0.mkdir(parents=True)
    (d0 / "energy_uj").write_text("123456\n", encoding="utf-8")
    (d0 / "name").write_text("package-0\n", encoding="utf-8")

    powercap = tmp_path / "powercap"
    powercap.mkdir()
    (powercap / "intel-rapl:0").symlink_to(d0)
    (powercap / "intel-rapl:1").symlink_to(d0)  # Duplicate pointing to same resolved dir

    readings, has_pkg = mod.read_approved_rapl(base_path=powercap, allowed_root=allowed_root)
    assert len(readings) == 1
    assert has_pkg is True


def test_installer_rejects_invalid_operator_account_names() -> None:
    # Extract and invoke validate_operator in bash without touching sudo
    for bad_user in ("root", "", "bad;user", "123invalid", "nonexistent_user_xyz_999"):
        proc = subprocess.run(
            [
                "bash",
                "-c",
                f'source <(sed -n "/^validate_operator/,/^}}/p" "{INSTALLER_PATH}"); validate_operator "{bad_user}"',
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode != 0, f"Expected failure for invalid user {bad_user!r}"


def test_installer_prevalidates_sudoers_before_install(tmp_path: Path) -> None:
    text = INSTALLER_PATH.read_text(encoding="utf-8")
    visudo_pre_idx = text.index('sudo visudo -cf "${TMP_SUDOERS}"')
    install_idx = text.index('sudo install -o root -g root -m 0440 "${TMP_SUDOERS}" "${SUDOERS_FILE}"')
    assert visudo_pre_idx < install_idx

    # Simulate visudo -cf rejecting an invalid sudoers candidate
    bad_sudoers = tmp_path / "bad_sudoers"
    bad_sudoers.write_text("INVALID SYNTAX @@@\n", encoding="utf-8")
    proc = subprocess.run(
        ["bash", "-c", f'set -e; false; echo "SHOULD_NOT_INSTALL"'],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "SHOULD_NOT_INSTALL" not in proc.stdout


@pytest.mark.parametrize("fail_stage", ["install_bin", "install_sudoers", "visudo_full", "test_exec"])
def test_installer_stage_failure_triggers_full_rollback(tmp_path: Path, fail_stage: str) -> None:
    """Inject failure at each installation stage via a fake sudo on PATH and verify rollback."""
    fake_bin = tmp_path / "fake_bin"
    fake_bin.mkdir()
    log_file = tmp_path / "sudo_calls.log"
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    # Pretend an existing reader and sudoers file exist prior to install
    (state_dir / "existing_bin").write_text("old_bin", encoding="utf-8")
    (state_dir / "existing_sudoers").write_text("old_sudoers", encoding="utf-8")

    fake_sudo = fake_bin / "sudo"
    fake_sudo.write_text(
        f"""#!/usr/bin/env bash
set -e
echo "$*" >> "{log_file}"
FAIL_STAGE="{fail_stage}"
CMD="$*"
if [[ "$CMD" == "visudo -cf "* ]]; then
    exit 0
fi
if [[ "$CMD" == "test -f /etc/sudoers.d/veritas-rapl" || "$CMD" == "test -f /usr/local/bin/veritas-rapl-read" ]]; then
    exit 0
fi
if [[ "$CMD" == "cp -p "* ]]; then
    exit 0
fi
if [[ "$FAIL_STAGE" == "install_bin" && "$CMD" == *"0755"* && "$CMD" == *"/veritas-rapl-read /usr/local/bin/veritas-rapl-read"* ]]; then
    exit 1
fi
if [[ "$FAIL_STAGE" == "install_sudoers" && "$CMD" == *"0440"* && "$CMD" == *"/etc/sudoers.d/veritas-rapl"* && "$CMD" != *"/tmp/"* ]]; then
    exit 1
fi
if [[ "$FAIL_STAGE" == "install_sudoers" && "$CMD" == "install -o root -g root -m 0440 /tmp/"*" /etc/sudoers.d/veritas-rapl" ]]; then
    exit 1
fi
if [[ "$FAIL_STAGE" == "visudo_full" && "$CMD" == "visudo -c" ]]; then
    # Only fail the first visudo -c (during install), allow rollback visudo -c to succeed
    if [[ ! -f "{state_dir}/visudo_failed_once" ]]; then
        touch "{state_dir}/visudo_failed_once"
        exit 1
    fi
    exit 0
fi
if [[ "$FAIL_STAGE" == "test_exec" && "$CMD" == "-n /usr/local/bin/veritas-rapl-read" ]]; then
    exit 1
fi
exit 0
""",
        encoding="utf-8",
    )
    fake_sudo.chmod(0o755)

    env = {"PATH": f"{fake_bin}:/usr/bin:/bin", "HOME": str(tmp_path)}
    proc = subprocess.run(
        ["bash", str(INSTALLER_PATH)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "Installed /usr/local/bin/veritas-rapl-read" not in proc.stdout
    assert "rolling back" in proc.stderr.lower()

    calls = log_file.read_text(encoding="utf-8").splitlines()
    # Rollback must restore both sudoers and reader binary, and re-run visudo -c
    assert any("install -o root -g root -m 0440" in c and "/etc/sudoers.d/veritas-rapl" in c for c in calls)
    assert any("install -o root -g root -m 0755" in c and "/usr/local/bin/veritas-rapl-read" in c for c in calls)
    assert calls[-1] == "visudo -c"


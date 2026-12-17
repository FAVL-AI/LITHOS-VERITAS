#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_BIN="/usr/local/bin/veritas-rapl-read"
SUDOERS_FILE="/etc/sudoers.d/veritas-rapl"

validate_operator() {
    local user_name="$1"
    if [[ -z "${user_name}" || "${user_name}" == "root" ]]; then
        echo "Error: operator account must be a non-root user (got '${user_name}')." >&2
        return 1
    fi
    if [[ ! "${user_name}" =~ ^[a-z_][a-z0-9_-]*\$?$ ]]; then
        echo "Error: invalid operator account name '${user_name}'." >&2
        return 1
    fi
    if ! id -u "${user_name}" >/dev/null 2>&1; then
        echo "Error: operator account '${user_name}' does not exist." >&2
        return 1
    fi
}

if [[ "${1:-}" == "--uninstall" ]]; then
    sudo rm -f "${SUDOERS_FILE}" "${TARGET_BIN}"
    sudo visudo -c
    echo "Uninstalled ${TARGET_BIN} and ${SUDOERS_FILE}."
    exit 0
fi

# Derive operator identity from actual invoking account (not SUDO_USER/USER blindly)
if [[ "$(id -un)" == "root" ]]; then
    echo "Error: run this installer as your unprivileged operator user (it invokes sudo internally)." >&2
    exit 1
fi
OPERATOR_USER="$(id -un)"
validate_operator "${OPERATOR_USER}"

TMP_SUDOERS="$(mktemp)"
BACKUP_SUDOERS=""
BACKUP_BIN=""
cleanup() {
    rm -f "${TMP_SUDOERS}"
    if [[ -n "${BACKUP_SUDOERS}" ]]; then
        rm -f "${BACKUP_SUDOERS}"
    fi
    if [[ -n "${BACKUP_BIN}" ]]; then
        rm -f "${BACKUP_BIN}"
    fi
}
trap cleanup EXIT

printf '%s ALL=(root) NOPASSWD: %s ""\n' "${OPERATOR_USER}" "${TARGET_BIN}" > "${TMP_SUDOERS}"
chmod 0440 "${TMP_SUDOERS}"

# Validate candidate BEFORE installing
sudo visudo -cf "${TMP_SUDOERS}"

if sudo test -f "${SUDOERS_FILE}"; then
    BACKUP_SUDOERS="$(mktemp)"
    sudo cp -p "${SUDOERS_FILE}" "${BACKUP_SUDOERS}"
fi

if sudo test -f "${TARGET_BIN}"; then
    BACKUP_BIN="$(mktemp)"
    sudo cp -p "${TARGET_BIN}" "${BACKUP_BIN}"
fi

rollback() {
    echo "Installation failed; rolling back sudoers and reader configuration..." >&2
    if [[ -n "${BACKUP_SUDOERS}" && -f "${BACKUP_SUDOERS}" ]]; then
        sudo install -o root -g root -m 0440 "${BACKUP_SUDOERS}" "${SUDOERS_FILE}" || true
    else
        sudo rm -f "${SUDOERS_FILE}" || true
    fi
    if [[ -n "${BACKUP_BIN}" && -f "${BACKUP_BIN}" ]]; then
        sudo install -o root -g root -m 0755 "${BACKUP_BIN}" "${TARGET_BIN}" || true
    else
        sudo rm -f "${TARGET_BIN}" || true
    fi
    sudo visudo -c || true
}

if ! {
    sudo install -o root -g root -m 0755 "${SCRIPT_DIR}/veritas-rapl-read" "${TARGET_BIN}" &&
    sudo install -o root -g root -m 0440 "${TMP_SUDOERS}" "${SUDOERS_FILE}" &&
    sudo visudo -c &&
    sudo -n "${TARGET_BIN}" >/dev/null
}; then
    rollback
    exit 1
fi

echo "Installed ${TARGET_BIN} and validated ${SUDOERS_FILE} for '${OPERATOR_USER}'."
sudo -n "${TARGET_BIN}"

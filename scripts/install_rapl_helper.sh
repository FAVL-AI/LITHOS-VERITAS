#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_BIN="/usr/local/bin/veritas-rapl-read"
SUDOERS_FILE="/etc/sudoers.d/veritas-rapl"
USER_NAME="${SUDO_USER:-$USER}"

sudo install -o root -g root -m 0755 "${SCRIPT_DIR}/veritas-rapl-read" "${TARGET_BIN}"
printf '%s ALL=(root) NOPASSWD: %s ""\n' "${USER_NAME}" "${TARGET_BIN}" | sudo tee "${SUDOERS_FILE}" >/dev/null
sudo chmod 0440 "${SUDOERS_FILE}"
sudo visudo -cf "${SUDOERS_FILE}"

echo "Installed ${TARGET_BIN} and verified ${SUDOERS_FILE}. Testing unprivileged invocation:"
sudo -n "${TARGET_BIN}"


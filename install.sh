#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="${HOME}/.gemini/config/plugins/g-use"

echo "==> Installing g-use plugin into ${TARGET_DIR}"
mkdir -p "${TARGET_DIR}"

cp -r "${SCRIPT_DIR}/plugin.json" \
      "${SCRIPT_DIR}/mcp_config.json" \
      "${SCRIPT_DIR}/assets" \
      "${SCRIPT_DIR}/rules" \
      "${SCRIPT_DIR}/skills" \
      "${SCRIPT_DIR}/server" \
      "${TARGET_DIR}/"

chmod +x "${TARGET_DIR}/server/launcher.py" \
         "${TARGET_DIR}/server/computer_use_server.py" \
         "${TARGET_DIR}/server/codrive.py" \
         "${TARGET_DIR}/server/hud_overlay.py"

# Remove any stale bytecode from source tree copy
find "${TARGET_DIR}" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true

echo "==> Installed files cleanly."
echo ""

if [[ "$(uname -s)" == "Linux" ]]; then
    echo "Linux setup notes:"
    if [[ ! -w /dev/uinput ]]; then
        echo "  [!] /dev/uinput is not currently writable (needed for native Wayland/kernel input)."
        echo "      Run this once to grant persistent access:"
        echo "        python3 \"${TARGET_DIR}/server/launcher.py\" cli desktop_doctor '{\"fix\": true}'"
    else
        echo "  [ok] /dev/uinput is writable."
    fi
    if ! groups | grep -qw input; then
        echo "  [i] Optional: add your user to the 'input' group for kernel ESC & physical mouse pause:"
        echo "        sudo usermod -aG input \"\$USER\"   # then log out & back in"
    else
        echo "  [ok] User is in 'input' group (hardware ESC + human co-driving enabled)."
    fi
fi

echo ""
echo "Next steps:"
echo "  1. Restart or reload Google Antigravity."
echo "  2. Run a health check with: /g-use run desktop_doctor"

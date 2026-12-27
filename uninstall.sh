#!/usr/bin/env bash
set -euo pipefail

TARGET_DIR="${HOME}/.gemini/config/plugins/g-use"

if [[ -d "${TARGET_DIR}" ]]; then
    rm -rf "${TARGET_DIR}"
    echo "==> Removed ${TARGET_DIR}"
else
    echo "==> g-use is not installed at ${TARGET_DIR}"
fi

echo "Restart Google Antigravity to finish unloading the plugin."

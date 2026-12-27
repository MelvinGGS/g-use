#!/usr/bin/env python3
"""
Portable zero-config launcher for Antigravity Computer Use v2.0.
- Uses system Python directly when Pillow + mss are already installed (zero overhead,
  keeps native Linux bindings like python3-dbus, python3-gi/Atspi, python3-evdev).
- Automatically falls back to `uv run --script` (PEP 723) on fresh Windows/macOS/Linux
  machines that don't have Python packages installed globally.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

SERVER_SCRIPT = Path(__file__).resolve().parent / "computer_use_server.py"


def _has_core_deps() -> bool:
    try:
        import PIL  # noqa: F401
        import mss  # noqa: F401
        return True
    except Exception:
        return False


def main() -> None:
    args = sys.argv[1:]
    if _has_core_deps():
        os.execv(sys.executable, [sys.executable, str(SERVER_SCRIPT), *args])

    uv_bin = shutil.which("uv")
    if uv_bin:
        cmd = [uv_bin, "run", "--quiet", "--script", str(SERVER_SCRIPT), *args]
        raise SystemExit(subprocess.call(cmd))

    # Last resort: run with current interpreter (will report clean dependency error)
    os.execv(sys.executable, [sys.executable, str(SERVER_SCRIPT), *args])


if __name__ == "__main__":
    main()

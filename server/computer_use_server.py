#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "pillow>=10.0.0",
#   "mss>=9.0.0",
#   "pyperclip>=1.8.2",
# ]
# ///
"""
Antigravity Universal Computer Use v2.0 — MCP Server & CLI
===========================================================
"Best of 3 Worlds" Cross-Platform Desktop Automation Engine:
  - Native Wayland (KDE Plasma KWin DBus + /dev/uinput + spectacle + kscreen-doctor),
    Linux X11, Windows (Win32 ctypes/user32), and macOS (Quartz/osascript/screencapture).
  - Multi-Monitor & Viewport Engine: dynamic hot-plug detection, horizontal/vertical/
    negative layouts, mixed-DPI awareness, preserved aspect ratio, and 3 capture scopes:
    `monitor` (single selectable screen), `window` (active/target), and `region` (zoom).
  - Token-Efficiency Engine: native MCP `image` blocks (no extra view_file turn),
    smart JPEG default (1024px, Q78), 64-bit dHash frame deduplication, compact JSON,
    and pre-flight validated atomic `desktop_batch` (up to 12 steps).
  - Semantic Accessibility Layer (Linux AT-SPI 2): `desktop_inspect` & `desktop_act_element`
    for zero-vision-token UI discovery and background click/set_value without moving
    the physical mouse cursor when the target app exposes AT-SPI.
  - Triple Safety Engine: Top-left (0,0) failsafe, hardware ESC kill-switch (/dev/input
    evdev on Linux Wayland, GetAsyncKeyState on Windows), dangerous hotkey guard,
    clipboard preservation on desktop_type, sliding-window rate limiter, and JSONL audit log.
"""

from __future__ import annotations

import base64
import collections
import concurrent.futures
import dataclasses
import io
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

# Ensure user site-packages and system dist-packages (dbus, gi.Atspi, evdev) are importable
# even when executed inside an isolated `uv run` environment on Linux.
for _extra_path in (
    "/usr/lib/python3/dist-packages",
    "/usr/local/lib/python3/dist-packages",
):
    if os.path.isdir(_extra_path) and _extra_path not in sys.path:
        sys.path.append(_extra_path)
try:
    import site

    _user_site = site.getusersitepackages()
    if _user_site and os.path.isdir(_user_site) and _user_site not in sys.path:
        sys.path.append(_user_site)
except Exception:
    pass

from PIL import Image, ImageDraw

_SERVER_DIR = str(Path(__file__).resolve().parent)
if _SERVER_DIR not in sys.path:
    sys.path.insert(0, _SERVER_DIR)

from codrive import (
    HudClient,
    HumanPauseResumedError,
    HumanTakeoverMonitor,
    UserAbortedError,
    UserTookOverError,
)

# ---------------------------------------------------------------------------
# Constants & Runtime Config
# ---------------------------------------------------------------------------
VERSION = "2.2.0"
SCREENSHOT_PATH_JPG = "/tmp/agy_desktop_latest.jpg"
SCREENSHOT_PATH_PNG = "/tmp/agy_desktop_latest.png"
RAW_CAP_PATH = "/dev/shm/agy_desktop_raw.ppm" if (os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK)) else "/tmp/agy_desktop_raw.png"
FAILSAFE_THRESHOLD_NORM = 10  # Top-left corner (0..10, 0..10) in 0..1000 scale

TERMINAL_CLASSES = {
    "konsole", "org.kde.konsole", "kitty", "alacritty", "wezterm",
    "gnome-terminal", "xterm", "foot", "tilix", "terminator",
    "xfce4-terminal", "warp", "ghostty", "hyper", "windows terminal",
    "cmd.exe", "powershell.exe", "terminal", "iterm2",
}

DANGEROUS_HOTKEYS = {
    "ctrl+alt+del",
    "ctrl+alt+delete",
    "ctrl+alt+backspace",
    "super+l",
    "win+l",
    "meta+l",
    "cmd+ctrl+q",
    "ctrl+cmd+q",
}


def _env_bool(key: str, default: bool) -> bool:
    raw = os.environ.get(key)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_int(key: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(os.environ.get(key, default))))
    except Exception:
        return default


@dataclasses.dataclass
class ServerConfig:
    default_max_width: int = _env_int("COMPUTER_USE_MAX_WIDTH", 1024, 320, 2560)
    default_format: str = (
        "png" if os.environ.get("COMPUTER_USE_FORMAT", "jpeg").strip().lower() == "png" else "jpeg"
    )
    default_jpeg_quality: int = _env_int("COMPUTER_USE_JPEG_QUALITY", 75, 30, 95)
    default_settle_ms: int = _env_int("COMPUTER_USE_SETTLE_MS", 180, 0, 5000)
    draw_grid_default: bool = _env_bool("COMPUTER_USE_GRID", True)
    allow_dangerous_hotkeys: bool = _env_bool("COMPUTER_USE_ALLOW_DANGEROUS_HOTKEYS", False)
    failsafe_enabled: bool = _env_bool("COMPUTER_USE_FAILSAFE", True)
    esc_killswitch_enabled: bool = _env_bool("COMPUTER_USE_ESC_KILLSWITCH", True)
    hud_enabled: bool = _env_bool("COMPUTER_USE_HUD", True)
    pause_on_human_input: bool = _env_bool("COMPUTER_USE_PAUSE_ON_HUMAN", True)
    resume_idle_secs: int = _env_int("COMPUTER_USE_RESUME_IDLE_SECS", 15, 3, 120)
    max_pause_secs: int = _env_int("COMPUTER_USE_MAX_PAUSE_SECS", 60, 10, 180)
    preserve_clipboard: bool = _env_bool("COMPUTER_USE_PRESERVE_CLIPBOARD", True)
    max_batch_steps: int = _env_int("COMPUTER_USE_MAX_BATCH_STEPS", 15, 1, 30)
    max_type_length: int = _env_int("COMPUTER_USE_MAX_TYPE_LENGTH", 8000, 100, 50000)
    max_actions_per_minute: int = _env_int("COMPUTER_USE_MAX_APM", 240, 20, 2000)
    audit_log_path: Optional[Path] = None

    def __post_init__(self) -> None:
        raw_audit = os.environ.get("COMPUTER_USE_AUDIT_LOG")
        if raw_audit is not None:
            low = raw_audit.strip().lower()
            if low in ("", "0", "false", "off", "none"):
                self.audit_log_path = None
            else:
                self.audit_log_path = Path(raw_audit).expanduser()
        else:
            home = os.environ.get("HOME") or os.environ.get("USERPROFILE")
            if home:
                self.audit_log_path = Path(home) / ".computer-use" / "audit.jsonl"


# ---------------------------------------------------------------------------
# Data Models: Monitors & Viewport
# ---------------------------------------------------------------------------
@dataclasses.dataclass
class MonitorInfo:
    index: int
    name: str
    x: int
    y: int
    w: int
    h: int
    phys_w: int
    phys_h: int
    scale: float
    is_primary: bool
    is_internal: bool
    priority: int = 99

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "name": self.name,
            "logical": [self.x, self.y, self.w, self.h],
            "physical": [self.phys_w, self.phys_h],
            "scale": round(self.scale, 3),
            "primary": self.is_primary,
            "internal": self.is_internal,
        }


@dataclasses.dataclass
class DesktopLayout:
    monitors: List[MonitorInfo]
    min_x: int
    min_y: int
    total_w: int
    total_h: int


@dataclasses.dataclass
class CaptureViewport:
    scope: str  # "monitor" | "window" | "region"
    monitor_name: str
    logical_left: int
    logical_top: int
    logical_w: int
    logical_h: int
    image_w: int
    image_h: int
    desktop_min_x: int
    desktop_min_y: int
    desktop_total_w: int
    desktop_total_h: int
    window_title: str = ""

    def to_logical(self, x: float, y: float, coord_mode: str = "normalized") -> Tuple[float, float]:
        if not math.isfinite(x) or not math.isfinite(y):
            raise ValueError(f"Non-finite coordinates: ({x}, {y})")
        mode = (coord_mode or "normalized").strip().lower()
        if mode == "normalized":
            nx = max(0.0, min(1000.0, x))
            ny = max(0.0, min(1000.0, y))
            lx = self.logical_left + (nx / 1000.0) * max(1, self.logical_w)
            ly = self.logical_top + (ny / 1000.0) * max(1, self.logical_h)
            return lx, ly
        if mode == "image":
            ix = max(0.0, min(float(self.image_w), x))
            iy = max(0.0, min(float(self.image_h), y))
            lx = self.logical_left + (ix / max(1, self.image_w)) * max(1, self.logical_w)
            ly = self.logical_top + (iy / max(1, self.image_h)) * max(1, self.logical_h)
            return lx, ly
        if mode == "logical":
            return float(x), float(y)
        raise ValueError(
            f"Invalid coord_mode '{coord_mode}'. Use 'normalized' (0..1000), 'image', or 'logical'."
        )

    def logical_to_norm(self, lx: float, ly: float) -> Tuple[int, int]:
        nx = int(round(((lx - self.logical_left) / max(1, self.logical_w)) * 1000.0))
        ny = int(round(((ly - self.logical_top) / max(1, self.logical_h)) * 1000.0))
        return nx, ny

    def logical_to_image(self, lx: float, ly: float) -> Tuple[int, int]:
        ix = int(round(((lx - self.logical_left) / max(1, self.logical_w)) * self.image_w))
        iy = int(round(((ly - self.logical_top) / max(1, self.logical_h)) * self.image_h))
        return ix, iy

    def logical_to_uinput_global_norm(self, lx: float, ly: float) -> Tuple[float, float]:
        gnx = ((lx - self.desktop_min_x) / max(1, self.desktop_total_w)) * 1000.0
        gny = ((ly - self.desktop_min_y) / max(1, self.desktop_total_h)) * 1000.0
        return max(0.0, min(1000.0, gnx)), max(0.0, min(1000.0, gny))


# ---------------------------------------------------------------------------
# Safety Guard: Hardware ESC, Rate Limiter, Dangerous Hotkeys, Audit Log
# ---------------------------------------------------------------------------
class SafetyGuard:
    def __init__(self, cfg: ServerConfig):
        self.cfg = cfg
        self.action_timestamps: Deque[float] = collections.deque()
        self._evdev_kbds: Optional[List[Any]] = None
        self._evdev_scan_ts: float = 0.0

    def _get_evdev_keyboards(self) -> List[Any]:
        now = time.monotonic()
        if self._evdev_kbds is not None and (now - self._evdev_scan_ts) < 15.0:
            return self._evdev_kbds
        kbds: List[Any] = []
        try:
            import evdev
            from evdev import ecodes as e

            for path in evdev.list_devices():
                try:
                    dev = evdev.InputDevice(path)
                    name = (dev.name or "").lower()
                    if "antigravity" in name or "virtual" in name:
                        dev.close()
                        continue
                    keys = dev.capabilities().get(e.EV_KEY, [])
                    if e.KEY_ESC in keys:
                        kbds.append(dev)
                    else:
                        dev.close()
                except Exception:
                    pass
        except Exception:
            pass
        # Close previously cached devices before replacing
        if self._evdev_kbds:
            for old in self._evdev_kbds:
                try:
                    old.close()
                except Exception:
                    pass
        self._evdev_kbds = kbds
        self._evdev_scan_ts = now
        return kbds

    def is_escape_pressed(self) -> bool:
        if not self.cfg.esc_killswitch_enabled:
            return False
        sys_name = platform.system()
        if sys_name == "Linux":
            try:
                from evdev import ecodes as e

                for dev in self._get_evdev_keyboards():
                    try:
                        if e.KEY_ESC in dev.active_keys():
                            return True
                    except OSError:
                        # Device disconnected; force rescan next check
                        self._evdev_scan_ts = 0.0
            except Exception:
                pass
            return False
        if sys_name == "Windows":
            try:
                import ctypes

                return bool(ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000)
            except Exception:
                return False
        return False

    def check_escape(self) -> None:
        if self.is_escape_pressed():
            raise RuntimeError(
                "ESC KILL-SWITCH TRIGGERED: Escape key detected. "
                "Action aborted immediately for safety."
            )

    def check_rate_limit(self) -> None:
        now = time.monotonic()
        while self.action_timestamps and (now - self.action_timestamps[0]) > 60.0:
            self.action_timestamps.popleft()
        if len(self.action_timestamps) >= self.cfg.max_actions_per_minute:
            raise RuntimeError(
                f"Rate limit reached ({self.cfg.max_actions_per_minute} actions/min). "
                "Stopping to prevent runaway loops."
            )
        self.action_timestamps.append(now)

    def normalize_hotkey(self, combo: str) -> str:
        parts = [p.strip().lower() for p in re.split(r"[+-]", combo) if p.strip()]
        aliases = {
            "control": "ctrl", "lctrl": "ctrl", "rctrl": "ctrl",
            "lshift": "shift", "rshift": "shift",
            "lalt": "alt", "ralt": "alt", "option": "alt",
            "meta": "super", "win": "super", "windows": "super", "command": "cmd",
            "delete": "del",
        }
        norm = [aliases.get(p, p) for p in parts]
        return "+".join(norm)

    def validate_hotkey(self, combo: str) -> None:
        if not combo or "\x00" in combo:
            raise ValueError("Key combination is empty or contains NUL bytes.")
        if self.cfg.allow_dangerous_hotkeys:
            return
        norm = self.normalize_hotkey(combo)
        if norm in DANGEROUS_HOTKEYS:
            raise ValueError(
                f"Hotkey blocked for safety: '{combo}'. "
                "Set COMPUTER_USE_ALLOW_DANGEROUS_HOTKEYS=1 to override."
            )

    def validate_text(self, text: str) -> None:
        if "\x00" in text:
            raise ValueError("Text contains disallowed NUL characters.")
        if len(text) > self.cfg.max_type_length:
            raise ValueError(
                f"Text too long ({len(text)} chars, max {self.cfg.max_type_length})."
            )

    def audit(self, action: str, details: Dict[str, Any]) -> None:
        if not self.cfg.audit_log_path:
            return
        try:
            self.cfg.audit_log_path.parent.mkdir(parents=True, exist_ok=True)
            entry = {"ts": round(time.time(), 3), "action": action, **details}
            with open(self.cfg.audit_log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n")
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Perceptual 64-bit dHash for Zero-Token Unchanged Frame Deduplication
# ---------------------------------------------------------------------------
def compute_dhash64(img: Image.Image) -> int:
    """Computes a fast 64-bit difference hash (9x8 grayscale) for frame deduplication."""
    small = img.convert("L").resize((9, 8), Image.Resampling.BILINEAR)
    px = small.tobytes()
    h = 0
    bit = 0
    for row in range(8):
        row_off = row * 9
        for col in range(8):
            if px[row_off + col] > px[row_off + col + 1]:
                h |= 1 << bit
            bit += 1
    return h


# ---------------------------------------------------------------------------
# KWin DBus Scripting Bridge (KDE Plasma 6 Wayland)
# ---------------------------------------------------------------------------
class KWinHelper:
    """Talks directly to KDE Plasma KWin over DBus for cursor pos & native window control."""

    @staticmethod
    def is_available() -> bool:
        if platform.system() != "Linux":
            return False
        if "KDE" not in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
            return False
        try:
            import dbus
            import dbus.mainloop.glib

            dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
            bus = dbus.SessionBus()
            bus.get_object("org.kde.KWin", "/Scripting")
            return True
        except Exception:
            return False

    @staticmethod
    def run_js(js_body: str, timeout_ms: int = 1500) -> Optional[str]:
        try:
            import dbus
            import dbus.service
            import dbus.mainloop.glib
            from gi.repository import GLib

            dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
            bus = dbus.SessionBus()
            pid = os.getpid()
            ts_id = int(time.time() * 1000) % 1000000
            svc_name = f"org.antigravity.KWinBridge.p{pid}_{ts_id}"
            obj_path = "/Bridge"
            plugin_name = f"agy_kwin_{pid}_{ts_id}"

            loop = GLib.MainLoop()
            holder: Dict[str, Optional[str]] = {"result": None}

            class BridgeObj(dbus.service.Object):
                @dbus.service.method("org.antigravity.KWinBridge", in_signature="s", out_signature="")
                def report(self, payload: str):
                    holder["result"] = str(payload)
                    if loop.is_running():
                        loop.quit()

            bus_name = dbus.service.BusName(svc_name, bus)
            bridge = BridgeObj(bus, obj_path)

            full_js = f"""
            (function() {{
                var __res = "";
                try {{
                    {js_body}
                }} catch (e) {{
                    __res = JSON.stringify({{error: String(e)}});
                }}
                callDBus("{svc_name}", "{obj_path}", "org.antigravity.KWinBridge", "report", String(__res));
            }})();
            """
            js_file = f"/tmp/{plugin_name}.js"
            with open(js_file, "w", encoding="utf-8") as f:
                f.write(full_js)

            scripting = bus.get_object("org.kde.KWin", "/Scripting")
            try:
                scripting.unloadScript(plugin_name, dbus_interface="org.kde.kwin.Scripting")
            except Exception:
                pass

            sid = scripting.loadScript(
                js_file,
                plugin_name,
                dbus_interface="org.kde.kwin.Scripting",
                signature="ss",
            )
            script_obj = bus.get_object("org.kde.KWin", f"/Scripting/Script{sid}")
            script_obj.run(dbus_interface="org.kde.kwin.Script")

            timer_id = GLib.timeout_add(timeout_ms, lambda: (loop.quit(), False)[1])
            loop.run()
            try:
                GLib.source_remove(timer_id)
            except Exception:
                pass
            try:
                scripting.unloadScript(plugin_name, dbus_interface="org.kde.kwin.Scripting")
            except Exception:
                pass
            try:
                os.remove(js_file)
            except Exception:
                pass
            try:
                bridge.remove_from_connection()
                del bus_name
            except Exception:
                pass
            return holder["result"]
        except Exception:
            return None

    @classmethod
    def get_state(cls) -> Dict[str, Any]:
        js = """
        var wins = workspace.windowList();
        var list = [];
        for (var i = 0; i < wins.length; i++) {
            var w = wins[i];
            if (!w.normalWindow) continue;
            var outName = "";
            try { outName = String(w.output ? w.output.name : ""); } catch (e) {}
            list.push({
                id: String(w.internalId),
                pid: Number(w.pid || 0),
                title: String(w.caption || ""),
                app: String(w.resourceClass || ""),
                active: Boolean(w.active),
                minimized: Boolean(w.minimized),
                monitor: outName,
                x: Math.round(w.frameGeometry.x),
                y: Math.round(w.frameGeometry.y),
                w: Math.round(w.frameGeometry.width),
                h: Math.round(w.frameGeometry.height)
            });
        }
        __res = JSON.stringify({
            cursor_x: Math.round(workspace.cursorPos.x),
            cursor_y: Math.round(workspace.cursorPos.y),
            windows: list
        });
        """
        raw = cls.run_js(js)
        if not raw:
            return {"cursor_x": 0, "cursor_y": 0, "windows": []}
        try:
            return json.loads(raw)
        except Exception:
            return {"cursor_x": 0, "cursor_y": 0, "windows": []}

    @classmethod
    def window_action(
        cls,
        action: str,
        target: str = "",
        x: Optional[int] = None,
        y: Optional[int] = None,
        w: Optional[int] = None,
        h: Optional[int] = None,
    ) -> Dict[str, Any]:
        target_escaped = json.dumps((target or "").lower())
        js = f"""
        var target = {target_escaped};
        var action = {json.dumps(action)};
        var wins = workspace.windowList();
        var matched = null;
        for (var i = wins.length - 1; i >= 0; i--) {{
            var win = wins[i];
            if (!win.normalWindow) continue;
            var cap = String(win.caption || "").toLowerCase();
            var cls = String(win.resourceClass || "").toLowerCase();
            var wid = String(win.internalId || "").toLowerCase();
            if (!target && win.active) {{
                matched = win;
                break;
            }}
            if (target && (cap.indexOf(target) !== -1 || cls.indexOf(target) !== -1 || wid === target)) {{
                matched = win;
                break;
            }}
        }}
        if (!matched) {{
            __res = JSON.stringify({{ok: false, error: "Window not found matching: " + target}});
        }} else {{
            if (action === "focus") {{
                matched.minimized = false;
                workspace.activeWindow = matched;
            }} else if (action === "close") {{
                matched.closeWindow();
            }} else if (action === "minimize") {{
                matched.minimized = true;
            }} else if (action === "maximize") {{
                matched.minimized = false;
                matched.setMaximize(true, true);
                workspace.activeWindow = matched;
            }} else if (action === "restore") {{
                matched.minimized = false;
                matched.setMaximize(false, false);
                workspace.activeWindow = matched;
            }} else if (action === "move_resize") {{
                matched.minimized = false;
                matched.setMaximize(false, false);
                var g = matched.frameGeometry;
                matched.frameGeometry = {{
                    x: {x if x is not None else 'g.x'},
                    y: {y if y is not None else 'g.y'},
                    width: {w if w is not None else 'g.width'},
                    height: {h if h is not None else 'g.height'}
                }};
                workspace.activeWindow = matched;
            }}
            __res = JSON.stringify({{
                ok: true,
                action: action,
                window: {{
                    id: String(matched.internalId),
                    title: String(matched.caption),
                    app: String(matched.resourceClass)
                }}
            }});
        }}
        """
        raw = cls.run_js(js)
        if not raw:
            return {"ok": False, "error": "KWin script did not respond"}
        try:
            return json.loads(raw)
        except Exception as e:
            return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Cross-Platform Window Helpers (Linux X11, Windows ctypes, macOS osascript)
# ---------------------------------------------------------------------------
class MultiOSWindowHelper:
    @staticmethod
    def list_windows_x11() -> List[Dict[str, Any]]:
        wins: List[Dict[str, Any]] = []
        if shutil.which("wmctrl"):
            try:
                out = subprocess.check_output(["wmctrl", "-lGp"], text=True, stderr=subprocess.DEVNULL)
                active_id = ""
                if shutil.which("xprop"):
                    try:
                        ap = subprocess.check_output(
                            ["xprop", "-root", "_NET_ACTIVE_WINDOW"], text=True, stderr=subprocess.DEVNULL
                        )
                        m = re.search(r"0x[0-9a-fA-F]+", ap)
                        if m:
                            active_id = hex(int(m.group(0), 16))
                    except Exception:
                        pass
                for line in out.splitlines():
                    parts = line.split(None, 7)
                    if len(parts) < 8:
                        continue
                    wid_hex, _desk, pid_s, x, y, w, h, title = parts
                    wid_norm = hex(int(wid_hex, 16))
                    wins.append({
                        "id": wid_hex,
                        "pid": int(pid_s) if pid_s.isdigit() else 0,
                        "title": title,
                        "app": "",
                        "active": wid_norm == active_id,
                        "minimized": False,
                        "x": int(x),
                        "y": int(y),
                        "w": int(w),
                        "h": int(h),
                    })
                return wins
            except Exception:
                pass
        return wins

    @staticmethod
    def window_action_x11(action: str, target: str = "") -> Dict[str, Any]:
        if not shutil.which("wmctrl") and not shutil.which("xdotool"):
            return {"ok": False, "error": "Install wmctrl or xdotool for X11 window management."}
        if action == "focus" and shutil.which("wmctrl"):
            r = subprocess.run(["wmctrl", "-a", target], capture_output=True, text=True)
            return {"ok": r.returncode == 0, "action": action, "target": target}
        if action == "close" and shutil.which("wmctrl"):
            r = subprocess.run(["wmctrl", "-c", target], capture_output=True, text=True)
            return {"ok": r.returncode == 0, "action": action, "target": target}
        if action in ("maximize", "restore") and shutil.which("wmctrl"):
            op = "add" if action == "maximize" else "remove"
            r = subprocess.run(["wmctrl", "-r", target, "-b", f"{op},maximized_vert,maximized_horz"], capture_output=True)
            return {"ok": r.returncode == 0, "action": action, "target": target}
        if action == "minimize" and shutil.which("xdotool"):
            r = subprocess.run(["xdotool", "search", "--name", target, "windowminimize"], capture_output=True)
            return {"ok": r.returncode == 0, "action": action, "target": target}
        return {"ok": False, "error": f"Unsupported X11 window action '{action}'."}

    @staticmethod
    def list_windows_windows() -> List[Dict[str, Any]]:
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            fg = user32.GetForegroundWindow()
            results: List[Dict[str, Any]] = []

            class RECT(ctypes.Structure):
                _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

            WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

            def cb(hwnd, _lparam):
                if not user32.IsWindowVisible(hwnd):
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                rect = RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                w = rect.right - rect.left
                h = rect.bottom - rect.top
                if w < 10 or h < 10:
                    return True
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                results.append({
                    "id": str(hwnd),
                    "pid": int(pid.value),
                    "title": buf.value,
                    "app": "",
                    "active": hwnd == fg,
                    "minimized": bool(user32.IsIconic(hwnd)),
                    "x": int(rect.left),
                    "y": int(rect.top),
                    "w": int(w),
                    "h": int(h),
                })
                return True

            user32.EnumWindows(WNDENUMPROC(cb), 0)
            return results
        except Exception:
            return []

    @staticmethod
    def window_action_windows(
        action: str, target: str = "", x: Optional[int] = None, y: Optional[int] = None,
        w: Optional[int] = None, h: Optional[int] = None
    ) -> Dict[str, Any]:
        try:
            import ctypes

            user32 = ctypes.windll.user32
            wins = MultiOSWindowHelper.list_windows_windows()
            t = (target or "").lower()
            matched = next(
                (win for win in wins if (not t and win["active"]) or (t and (t in win["title"].lower() or win["id"] == t))),
                None,
            )
            if not matched:
                return {"ok": False, "error": f"Window not found: {target}"}
            hwnd = int(matched["id"])
            if action == "focus":
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
            elif action == "minimize":
                user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
            elif action == "maximize":
                user32.ShowWindow(hwnd, 3)  # SW_MAXIMIZE
            elif action == "restore":
                user32.ShowWindow(hwnd, 9)
            elif action == "close":
                user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
            elif action == "move_resize":
                nx = x if x is not None else matched["x"]
                ny = y if y is not None else matched["y"]
                nw = w if w is not None else matched["w"]
                nh = h if h is not None else matched["h"]
                user32.MoveWindow(hwnd, nx, ny, nw, nh, True)
            return {"ok": True, "action": action, "window": {"id": matched["id"], "title": matched["title"]}}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @staticmethod
    def list_windows_macos() -> List[Dict[str, Any]]:
        script = '''
        tell application "System Events"
            set frontApp to name of first application process whose frontmost is true
            set out to ""
            repeat with p in (application processes whose background only is false)
                set pname to name of p
                repeat with w in windows of p
                    try
                        set wt to name of w
                        set {px, py} to position of w
                        set {pw, ph} to size of w
                        set act to "0"
                        if pname is frontApp then set act to "1"
                        set out to out & pname & "\t" & wt & "\t" & act & "\t" & px & "\t" & py & "\t" & pw & "\t" & ph & "\n"
                    end try
                end repeat
            end repeat
            return out
        end tell
        '''
        try:
            raw = subprocess.check_output(["osascript", "-e", script], text=True, stderr=subprocess.DEVNULL)
            wins: List[Dict[str, Any]] = []
            for idx, line in enumerate(raw.splitlines()):
                parts = line.split("\t")
                if len(parts) < 7:
                    continue
                wins.append({
                    "id": str(idx),
                    "pid": 0,
                    "app": parts[0],
                    "title": parts[1],
                    "active": parts[2] == "1",
                    "minimized": False,
                    "x": int(float(parts[3])),
                    "y": int(float(parts[4])),
                    "w": int(float(parts[5])),
                    "h": int(float(parts[6])),
                })
            return wins
        except Exception:
            return []

    @staticmethod
    def window_action_macos(action: str, target: str = "") -> Dict[str, Any]:
        safe_t = target.replace('"', '\\"')
        if action == "focus":
            script = f'tell application "{safe_t}" to activate'
        elif action == "close":
            script = f'tell application "{safe_t}" to close front window'
        elif action == "minimize":
            script = f'tell application "System Events" to set miniaturized of front window of process "{safe_t}" to true'
        else:
            return {"ok": False, "error": f"Unsupported macOS window action '{action}'."}
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
        return {"ok": r.returncode == 0, "action": action, "target": target, "stderr": r.stderr.strip()}


# ---------------------------------------------------------------------------
# Linux AT-SPI 2 Semantic Accessibility Layer (Best of Cua Driver)
# ---------------------------------------------------------------------------
INTERACTIVE_ROLES = {
    "push button", "toggle button", "radio button", "check box", "menu item",
    "check menu item", "radio menu item", "menu", "menu bar", "combo box",
    "entry", "password text", "text", "document web", "link", "page tab",
    "slider", "spin button", "list item", "table cell", "tree item", "icon",
    "tool bar", "scroll bar",
}


class AtSpiInspector:
    """Reads Linux AT-SPI 2 accessibility trees and runs background actions without moving the mouse."""

    def __init__(self):
        self._snapshot_id: int = 0
        self._elements: Dict[str, Any] = {}
        self._element_meta: Dict[str, Dict[str, Any]] = {}

    @staticmethod
    def is_available() -> bool:
        if platform.system() != "Linux":
            return False
        try:
            import gi

            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi

            return Atspi.get_desktop_count() > 0
        except Exception:
            return False

    def inspect(
        self,
        viewport: CaptureViewport,
        app_filter: str = "",
        query: str = "",
        interactive_only: bool = True,
        max_elements: int = 80,
        max_depth: int = 12,
    ) -> Dict[str, Any]:
        if platform.system() != "Linux":
            return {"ok": False, "error": "AT-SPI is only available on Linux. Use desktop_screenshot on this OS."}
        try:
            import gi

            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi
        except Exception as e:
            return {"ok": False, "error": f"gi.Atspi unavailable: {e}"}

        self._snapshot_id += 1
        snap_prefix = f"s{self._snapshot_id}"
        self._elements.clear()
        self._element_meta.clear()

        desk = Atspi.get_desktop(0)
        app_sub = (app_filter or "").strip().lower()
        q_terms = [t.strip().lower() for t in (query or "").split("|") if t.strip()]
        max_elements = max(1, min(300, int(max_elements)))
        max_depth = max(1, min(25, int(max_depth)))

        matched_apps: List[Tuple[str, Any]] = []
        all_apps: List[str] = []
        for i in range(desk.get_child_count()):
            try:
                app = desk.get_child_at_index(i)
                if not app:
                    continue
                aname = app.get_name() or ""
                if app.get_child_count() <= 0:
                    continue
                all_apps.append(aname)
                if app_sub and app_sub not in aname.lower():
                    # Also check first window title
                    w0 = app.get_child_at_index(0)
                    w0_name = (w0.get_name() or "").lower() if w0 else ""
                    if app_sub not in w0_name:
                        continue
                matched_apps.append((aname, app))
            except Exception:
                continue

        # If no filter specified, prefer apps that have an ACTIVE frame
        if not app_sub and len(matched_apps) > 1:
            active_apps = []
            for aname, app in matched_apps:
                try:
                    for wi in range(app.get_child_count()):
                        w = app.get_child_at_index(wi)
                        if w and w.get_state_set().contains(Atspi.StateType.ACTIVE):
                            active_apps.append((aname, app))
                            break
                except Exception:
                    pass
            if active_apps:
                matched_apps = active_apps

        results: List[Dict[str, Any]] = []
        visited = 0
        max_visit = 2500
        t_start = time.monotonic()

        def walk(node: Any, app_name: str, depth: int) -> None:
            nonlocal visited
            if len(results) >= max_elements or visited >= max_visit or (time.monotonic() - t_start) > 2.5:
                return
            if depth > max_depth or node is None:
                return
            visited += 1

            try:
                states = node.get_state_set()
                is_showing = states.contains(Atspi.StateType.SHOWING)
                is_visible = states.contains(Atspi.StateType.VISIBLE)
                if not is_visible and depth > 1:
                    return
                role = (node.get_role_name() or "").lower()
                name = (node.get_name() or "").strip()
                desc = (node.get_description() or "").strip()
                text_val = ""
                try:
                    ti = node.get_text_iface()
                    if ti:
                        cc = min(120, ti.get_character_count())
                        if cc > 0:
                            text_val = ti.get_text(0, cc).strip()
                except Exception:
                    pass

                actions: List[str] = []
                try:
                    ai = node.get_action_iface()
                    if ai:
                        for k in range(min(4, ai.get_n_actions())):
                            an = ai.get_action_name(k)
                            if an:
                                actions.append(an)
                except Exception:
                    pass

                editable = states.contains(Atspi.StateType.EDITABLE)
                is_interactive = (role in INTERACTIVE_ROLES) or bool(actions) or editable

                bbox_norm = None
                center_norm = None
                try:
                    ci = node.get_component_iface()
                    if ci:
                        ext = ci.get_extents(Atspi.CoordType.SCREEN)
                        if ext.width > 0 and ext.height > 0:
                            nx1, ny1 = viewport.logical_to_norm(ext.x, ext.y)
                            nx2, ny2 = viewport.logical_to_norm(ext.x + ext.width, ext.y + ext.height)
                            bbox_norm = [nx1, ny1, nx2, ny2]
                            center_norm = [(nx1 + nx2) // 2, (ny1 + ny2) // 2]
                except Exception:
                    pass

                label = name or text_val or desc
                include = is_showing and (not interactive_only or is_interactive) and (bool(label) or editable or bool(actions))
                if include and q_terms:
                    haystack = f"{role} {name} {text_val} {desc}".lower()
                    include = any(term in haystack for term in q_terms)

                if include and depth > 0:
                    eid = f"{snap_prefix}:{len(results) + 1}"
                    item: Dict[str, Any] = {"id": eid, "role": role}
                    if name:
                        item["name"] = name[:100]
                    if text_val and text_val != name:
                        item["text"] = text_val[:120]
                    if actions:
                        item["actions"] = actions
                    if editable:
                        item["editable"] = True
                    if bbox_norm is not None:
                        item["bbox"] = bbox_norm
                        item["center"] = center_norm
                    self._elements[eid] = node
                    self._element_meta[eid] = item
                    results.append(item)

                child_count = node.get_child_count()
                for ci_idx in range(min(child_count, 200)):
                    if len(results) >= max_elements or visited >= max_visit:
                        break
                    walk(node.get_child_at_index(ci_idx), app_name, depth + 1)
            except Exception:
                return

        for aname, app in matched_apps[:3]:
            walk(app, aname, 0)

        return {
            "ok": True,
            "snapshot": snap_prefix,
            "viewport_scope": viewport.scope,
            "apps_inspected": [a for a, _ in matched_apps[:3]],
            "available_apps": all_apps,
            "count": len(results),
            "truncated": len(results) >= max_elements or visited >= max_visit,
            "elements": results,
        }

    def act_element(self, element_id: str, action: str = "click", text: str = "") -> Dict[str, Any]:
        node = self._elements.get(element_id)
        meta = self._element_meta.get(element_id, {})
        if node is None:
            return {
                "ok": False,
                "error": f"element_id '{element_id}' expired or not found. Run desktop_inspect first.",
            }
        act = (action or "click").strip().lower()
        try:
            if act == "set_value":
                ei = node.get_editable_text_iface()
                if not ei:
                    return {
                        "ok": False,
                        "error": "Element does not expose EditableText via AT-SPI.",
                        "fallback_center": meta.get("center"),
                    }
                ok = bool(ei.set_text_contents(text))
                return {"ok": ok, "mode": "atspi_background", "action": "set_value", "id": element_id}

            if act == "focus":
                ci = node.get_component_iface()
                ok = bool(ci.grab_focus()) if ci else False
                return {"ok": ok, "mode": "atspi_background", "action": "focus", "id": element_id}

            # Default: click / press / activate via AT-SPI Action interface (background, zero mouse movement)
            ai = node.get_action_iface()
            if ai and ai.get_n_actions() > 0:
                preferred = ("click", "press", "activate", "toggle", "open", "jump")
                chosen = 0
                chosen_name = ai.get_action_name(0)
                for idx in range(ai.get_n_actions()):
                    an = (ai.get_action_name(idx) or "").lower()
                    if an == act or an in preferred:
                        chosen = idx
                        chosen_name = an
                        break
                ok = bool(ai.do_action(chosen))
                return {
                    "ok": ok,
                    "mode": "atspi_background",
                    "action": chosen_name,
                    "id": element_id,
                    "note": "Executed via AT-SPI without moving the physical cursor.",
                }
            return {
                "ok": False,
                "error": "Element exposes no AT-SPI actions. Fall back to desktop_click using fallback_center.",
                "fallback_center": meta.get("center"),
            }
        except Exception as e:
            return {
                "ok": False,
                "error": f"AT-SPI error: {e}",
                "fallback_center": meta.get("center"),
            }


# ---------------------------------------------------------------------------
# Linux Kernel /dev/uinput Input Controller (Wayland & X11 Universal)
# ---------------------------------------------------------------------------
class UInputDriver:
    """
    Kernel-level virtual input device using python3-evdev (/dev/uinput).
    Creates:
      1. Absolute USB-Tablet Pointer (ABS_X/ABS_Y 0..32767)
      2. Virtual Keyboard + Relative Scroll Wheel device.
    """

    def __init__(self):
        self.abs_dev = None
        self.kbd_dev = None
        self._initialized = False

    @staticmethod
    def is_writable() -> bool:
        return os.path.exists("/dev/uinput") and os.access("/dev/uinput", os.W_OK)

    def ensure_open(self) -> None:
        if self._initialized and self.abs_dev is not None and self.kbd_dev is not None:
            return
        if not self.is_writable():
            raise PermissionError(
                "/dev/uinput is not writable. "
                "Run desktop_doctor with fix=true to grant persistent access."
            )
        from evdev import AbsInfo, UInput, ecodes as e

        abs_caps = {
            e.EV_KEY: [e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE],
            e.EV_ABS: [
                (e.ABS_X, AbsInfo(value=0, min=0, max=32767, fuzz=0, flat=0, resolution=0)),
                (e.ABS_Y, AbsInfo(value=0, min=0, max=32767, fuzz=0, flat=0, resolution=0)),
            ],
        }
        self.abs_dev = UInput(abs_caps, name="Antigravity-USB-Tablet")

        all_keys = [
            code
            for name, code in e.ecodes.items()
            if (name.startswith("KEY_") or name in ("BTN_LEFT", "BTN_RIGHT", "BTN_MIDDLE"))
            and isinstance(code, int)
            and 0 < code < 256
        ]
        kbd_caps = {
            e.EV_KEY: sorted(set(all_keys)),
            e.EV_REL: [e.REL_X, e.REL_Y, e.REL_WHEEL, e.REL_HWHEEL],
        }
        self.kbd_dev = UInput(kbd_caps, name="Antigravity-Virtual-Keyboard-Mouse")
        self._initialized = True
        time.sleep(0.5)

    def move_global_norm(self, gnx: float, gny: float) -> None:
        self.ensure_open()
        from evdev import ecodes as e

        ax = int(round((max(0.0, min(1000.0, gnx)) / 1000.0) * 32767))
        ay = int(round((max(0.0, min(1000.0, gny)) / 1000.0) * 32767))
        self.abs_dev.write(e.EV_ABS, e.ABS_X, ax)
        self.abs_dev.write(e.EV_ABS, e.ABS_Y, ay)
        self.abs_dev.syn()
        time.sleep(0.012)

    def click_button(self, button: str = "left", count: int = 1) -> None:
        self.ensure_open()
        from evdev import ecodes as e

        btn_code = {"left": e.BTN_LEFT, "right": e.BTN_RIGHT, "middle": e.BTN_MIDDLE}.get(
            button.lower(), e.BTN_LEFT
        )
        for i in range(max(1, min(3, count))):
            self.abs_dev.write(e.EV_KEY, btn_code, 1)
            self.abs_dev.syn()
            time.sleep(0.018)
            self.abs_dev.write(e.EV_KEY, btn_code, 0)
            self.abs_dev.syn()
            if i + 1 < count:
                time.sleep(0.04)

    def drag_global_norm(
        self,
        sgnx: float,
        sgny: float,
        egnx: float,
        egny: float,
        button: str = "left",
        steps: int = 18,
        step_guard=None,
    ) -> None:
        self.ensure_open()
        from evdev import ecodes as e

        btn_code = {"left": e.BTN_LEFT, "right": e.BTN_RIGHT, "middle": e.BTN_MIDDLE}.get(
            button.lower(), e.BTN_LEFT
        )
        self.move_global_norm(sgnx, sgny)
        time.sleep(0.04)
        self.abs_dev.write(e.EV_KEY, btn_code, 1)
        self.abs_dev.syn()
        time.sleep(0.04)
        try:
            for s in range(1, steps + 1):
                if step_guard:
                    step_guard()
                t = s / float(steps)
                # Smoothstep easing
                eased = 3.0 * t * t - 2.0 * t * t * t
                cx = sgnx + (egnx - sgnx) * eased
                cy = sgny + (egny - sgny) * eased
                self.move_global_norm(cx, cy)
                time.sleep(0.01)
        finally:
            # Always release mouse button even on ESC/failsafe abort!
            time.sleep(0.03)
            self.abs_dev.write(e.EV_KEY, btn_code, 0)
            self.abs_dev.syn()

    def scroll(self, dy: int = 0, dx: int = 0) -> None:
        self.ensure_open()
        from evdev import ecodes as e

        if dy != 0:
            step = 1 if dy > 0 else -1
            for _ in range(min(50, abs(int(dy)))):
                self.kbd_dev.write(e.EV_REL, e.REL_WHEEL, step)
                self.kbd_dev.syn()
                time.sleep(0.012)
        if dx != 0:
            step = 1 if dx > 0 else -1
            for _ in range(min(50, abs(int(dx)))):
                self.kbd_dev.write(e.EV_REL, e.REL_HWHEEL, step)
                self.kbd_dev.syn()
                time.sleep(0.012)

    def press_combo(self, combo: str) -> None:
        self.ensure_open()
        from evdev import ecodes as e

        alias_map = {
            "ctrl": e.KEY_LEFTCTRL, "control": e.KEY_LEFTCTRL, "lctrl": e.KEY_LEFTCTRL, "rctrl": e.KEY_RIGHTCTRL,
            "shift": e.KEY_LEFTSHIFT, "lshift": e.KEY_LEFTSHIFT, "rshift": e.KEY_RIGHTSHIFT,
            "alt": e.KEY_LEFTALT, "lalt": e.KEY_LEFTALT, "ralt": e.KEY_RIGHTALT, "altgr": e.KEY_RIGHTALT,
            "super": e.KEY_LEFTMETA, "meta": e.KEY_LEFTMETA, "win": e.KEY_LEFTMETA, "cmd": e.KEY_LEFTMETA,
            "enter": e.KEY_ENTER, "return": e.KEY_ENTER,
            "esc": e.KEY_ESC, "escape": e.KEY_ESC,
            "tab": e.KEY_TAB, "space": e.KEY_SPACE,
            "backspace": e.KEY_BACKSPACE, "bs": e.KEY_BACKSPACE,
            "delete": e.KEY_DELETE, "del": e.KEY_DELETE, "insert": e.KEY_INSERT,
            "up": e.KEY_UP, "down": e.KEY_DOWN, "left": e.KEY_LEFT, "right": e.KEY_RIGHT,
            "home": e.KEY_HOME, "end": e.KEY_END,
            "pageup": e.KEY_PAGEUP, "pgup": e.KEY_PAGEUP,
            "pagedown": e.KEY_PAGEDOWN, "pgdn": e.KEY_PAGEDOWN,
            "minus": e.KEY_MINUS, "-": e.KEY_MINUS,
            "equal": e.KEY_EQUAL, "=": e.KEY_EQUAL,
            "slash": e.KEY_SLASH, "/": e.KEY_SLASH,
            "dot": e.KEY_DOT, ".": e.KEY_DOT,
            "comma": e.KEY_COMMA, ",": e.KEY_COMMA,
        }
        parts = [p.strip().lower() for p in combo.replace("-", "+").split("+") if p.strip()]
        codes = []
        for p in parts:
            if p in alias_map:
                codes.append(alias_map[p])
            else:
                code = getattr(e, f"KEY_{p.upper()}", None)
                if code is None:
                    raise ValueError(f"Unknown key: '{p}'")
                codes.append(code)
        for c in codes:
            self.kbd_dev.write(e.EV_KEY, c, 1)
            self.kbd_dev.syn()
            time.sleep(0.01)
        time.sleep(0.015)
        for c in reversed(codes):
            self.kbd_dev.write(e.EV_KEY, c, 0)
            self.kbd_dev.syn()
            time.sleep(0.008)


# ---------------------------------------------------------------------------
# Main Universal Desktop Controller v2.0
# ---------------------------------------------------------------------------
class DesktopController:
    def __init__(self, cfg: Optional[ServerConfig] = None):
        self.cfg = cfg or ServerConfig()
        self.os_name = platform.system()
        self.session_type = os.environ.get("XDG_SESSION_TYPE", "").lower()
        self.desktop_env = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
        self.uinput = UInputDriver()
        self.safety = SafetyGuard(self.cfg)
        self.atspi = AtSpiInspector()
        self.hud = HudClient(enabled=self.cfg.hud_enabled)
        self.takeover = HumanTakeoverMonitor(
            self.hud,
            resume_idle_secs=self.cfg.resume_idle_secs,
            max_pause_secs=self.cfg.max_pause_secs,
            esc_enabled=self.cfg.esc_killswitch_enabled,
            pause_on_human_input=self.cfg.pause_on_human_input,
        )

        self.active_monitor_selector: str = "auto"
        self.last_viewport: Optional[CaptureViewport] = None
        self.last_frame_hash: Optional[int] = None
        self.last_action_logical: Optional[Tuple[float, float]] = None
        self.last_intentionally_zero: bool = False
        self._layout_cache: Optional[DesktopLayout] = None
        self._layout_cache_ts: float = 0.0
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)

    # --- Dynamic Multi-Monitor Detection (3s TTL Cached + Hot-Plug Refresh) ---
    def detect_layout(self, force_refresh: bool = False) -> DesktopLayout:
        now = time.monotonic()
        if not force_refresh and self._layout_cache is not None and (now - self._layout_cache_ts) < 3.0:
            return self._layout_cache
        monitors: List[MonitorInfo] = []

        if self.os_name == "Linux" and "KDE" in self.desktop_env and shutil.which("kscreen-doctor"):
            try:
                out = subprocess.check_output(["kscreen-doctor", "-o"], stderr=subprocess.DEVNULL, text=True)
                clean = re.sub(r"\x1b\[[0-9;]*m", "", out)
                raw_outputs: List[Dict[str, Any]] = []
                cur: Optional[Dict[str, Any]] = None
                for line in clean.splitlines():
                    s = line.strip()
                    m_out = re.match(r"^Output:\s*\d+\s+([A-Za-z0-9_.-]+)", s)
                    if m_out:
                        if cur:
                            raw_outputs.append(cur)
                        cur = {
                            "name": m_out.group(1),
                            "enabled": False,
                            "connected": False,
                            "x": 0, "y": 0, "w": 1920, "h": 1080,
                            "phys_w": 0, "phys_h": 0,
                            "scale": 1.0, "priority": 99,
                        }
                        continue
                    if cur is None:
                        continue
                    if s == "enabled":
                        cur["enabled"] = True
                    elif s == "connected":
                        cur["connected"] = True
                    elif s.startswith("priority"):
                        mp = re.search(r"priority\s+(\d+)", s)
                        if mp:
                            cur["priority"] = int(mp.group(1))
                    elif s.startswith("Geometry:"):
                        mg = re.search(r"Geometry:\s*(-?\d+),(-?\d+)\s+(\d+)x(\d+)", s)
                        if mg:
                            cur["x"] = int(mg.group(1))
                            cur["y"] = int(mg.group(2))
                            cur["w"] = int(mg.group(3))
                            cur["h"] = int(mg.group(4))
                    elif s.startswith("Scale:"):
                        ms = re.search(r"Scale:\s*([0-9.]+)", s)
                        if ms:
                            cur["scale"] = float(ms.group(1))
                    elif s.startswith("Modes:"):
                        # Active mode carries `*` e.g. `1:1920x1080@144*!`
                        mm = re.search(r"(\d+)x(\d+)@[0-9.]+\*", s)
                        if mm:
                            cur["phys_w"] = int(mm.group(1))
                            cur["phys_h"] = int(mm.group(2))
                if cur:
                    raw_outputs.append(cur)

                active = [o for o in raw_outputs if o["enabled"] and o["connected"] and o["w"] > 0 and o["h"] > 0]
                if not active:
                    active = [o for o in raw_outputs if o["w"] > 0 and o["h"] > 0]

                for idx, o in enumerate(active, start=1):
                    pw = o["phys_w"] or int(round(o["w"] * o["scale"]))
                    ph = o["phys_h"] or int(round(o["h"] * o["scale"]))
                    name_low = o["name"].lower()
                    is_int = name_low.startswith(("edp", "lvds", "dsi"))
                    monitors.append(MonitorInfo(
                        index=idx,
                        name=o["name"],
                        x=o["x"], y=o["y"], w=o["w"], h=o["h"],
                        phys_w=pw, phys_h=ph,
                        scale=o["scale"],
                        is_primary=(o["priority"] == 1),
                        is_internal=is_int,
                        priority=o["priority"],
                    ))
            except Exception:
                pass

        if not monitors and self.os_name == "Linux" and shutil.which("xrandr"):
            try:
                out = subprocess.check_output(["xrandr", "--query"], stderr=subprocess.DEVNULL, text=True)
                idx = 1
                for line in out.splitlines():
                    m = re.match(
                        r"^([A-Za-z0-9_.-]+)\s+connected\s+(primary\s+)?(\d+)x(\d+)\+(-?\d+)\+(-?\d+)",
                        line,
                    )
                    if m:
                        name = m.group(1)
                        is_prim = bool(m.group(2))
                        w, h, x, y = int(m.group(3)), int(m.group(4)), int(m.group(5)), int(m.group(6))
                        monitors.append(MonitorInfo(
                            index=idx, name=name, x=x, y=y, w=w, h=h,
                            phys_w=w, phys_h=h, scale=1.0,
                            is_primary=is_prim,
                            is_internal=name.lower().startswith(("edp", "lvds", "dsi")),
                            priority=1 if is_prim else idx + 1,
                        ))
                        idx += 1
            except Exception:
                pass

        if not monitors:
            try:
                import mss

                with mss.mss() as sct:
                    for idx, m in enumerate(sct.monitors[1:], start=1):
                        w, h = int(m["width"]), int(m["height"])
                        x, y = int(m.get("left", 0)), int(m.get("top", 0))
                        monitors.append(MonitorInfo(
                            index=idx, name=f"Display-{idx}",
                            x=x, y=y, w=w, h=h, phys_w=w, phys_h=h, scale=1.0,
                            is_primary=(idx == 1), is_internal=(idx == 1), priority=idx,
                        ))
            except Exception:
                pass

        if not monitors:
            monitors = [MonitorInfo(1, "Primary", 0, 0, 1920, 1080, 1920, 1080, 1.0, True, True, 1)]

        if not any(m.is_primary for m in monitors):
            monitors[0].is_primary = True

        min_x = min(m.x for m in monitors)
        min_y = min(m.y for m in monitors)
        max_x = max(m.x + m.w for m in monitors)
        max_y = max(m.y + m.h for m in monitors)
        layout = DesktopLayout(
            monitors=monitors,
            min_x=min_x,
            min_y=min_y,
            total_w=max(1, max_x - min_x),
            total_h=max(1, max_y - min_y),
        )
        self._layout_cache = layout
        self._layout_cache_ts = time.monotonic()
        return layout

    def resolve_monitor(
        self, layout: DesktopLayout, selector: Optional[str] = None, cursor_xy: Optional[Tuple[int, int]] = None
    ) -> MonitorInfo:
        sel = (selector or self.active_monitor_selector or "auto").strip()
        sel_low = sel.lower()

        if sel_low == "primary":
            return next((m for m in layout.monitors if m.is_primary), layout.monitors[0])
        if sel_low == "external":
            ext = [m for m in layout.monitors if not m.is_internal]
            if ext:
                ext.sort(key=lambda m: (not m.is_primary, m.priority, m.index))
                return ext[0]
            return next((m for m in layout.monitors if m.is_primary), layout.monitors[0])
        if sel_low == "internal":
            return next((m for m in layout.monitors if m.is_internal), layout.monitors[0])
        if sel_low == "cursor" and cursor_xy is not None:
            cx, cy = cursor_xy
            for m in layout.monitors:
                if m.x <= cx < (m.x + m.w) and m.y <= cy < (m.y + m.h):
                    return m
            return layout.monitors[0]
        if sel_low == "auto":
            # Prefer external primary, else any external, else primary
            ext = [m for m in layout.monitors if not m.is_internal]
            if ext:
                ext.sort(key=lambda m: (not m.is_primary, m.priority, m.index))
                return ext[0]
            return next((m for m in layout.monitors if m.is_primary), layout.monitors[0])
        if sel_low.isdigit():
            idx = int(sel_low)
            for m in layout.monitors:
                if m.index == idx:
                    return m
        for m in layout.monitors:
            if m.name.lower() == sel_low or sel_low in m.name.lower():
                return m
        return layout.monitors[0]

    # --- Raw Cursor & Windows Query ---
    def get_raw_state(self) -> Dict[str, Any]:
        if KWinHelper.is_available():
            return KWinHelper.get_state()
        if self.os_name == "Windows":
            wins = MultiOSWindowHelper.list_windows_windows()
            cx, cy = 0, 0
            try:
                import ctypes

                class POINT(ctypes.Structure):
                    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

                pt = POINT()
                ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
                cx, cy = int(pt.x), int(pt.y)
            except Exception:
                pass
            return {"cursor_x": cx, "cursor_y": cy, "windows": wins}
        if self.os_name == "Darwin":
            wins = MultiOSWindowHelper.list_windows_macos()
            cx, cy = 0, 0
            try:
                import pyautogui

                p = pyautogui.position()
                cx, cy = int(p.x), int(p.y)
            except Exception:
                pass
            return {"cursor_x": cx, "cursor_y": cy, "windows": wins}

        # Linux X11 / fallback
        wins = MultiOSWindowHelper.list_windows_x11()
        cx, cy = 0, 0
        try:
            from Xlib import display

            d = display.Display()
            qp = d.screen().root.query_pointer()
            cx, cy = int(qp.root_x), int(qp.root_y)
        except Exception:
            pass
        return {"cursor_x": cx, "cursor_y": cy, "windows": wins}

    def ensure_viewport(self) -> CaptureViewport:
        if self.last_viewport is not None:
            return self.last_viewport
        layout = self.detect_layout()
        mon = self.resolve_monitor(layout)
        img_w = min(mon.phys_w, self.cfg.default_max_width)
        img_h = max(1, int(round(mon.phys_h * (img_w / max(1, mon.phys_w)))))
        vp = CaptureViewport(
            scope="monitor",
            monitor_name=mon.name,
            logical_left=mon.x,
            logical_top=mon.y,
            logical_w=mon.w,
            logical_h=mon.h,
            image_w=img_w,
            image_h=img_h,
            desktop_min_x=layout.min_x,
            desktop_min_y=layout.min_y,
            desktop_total_w=layout.total_w,
            desktop_total_h=layout.total_h,
        )
        self.last_viewport = vp
        return vp

    # --- Safety Kill-Switches, Human Co-Driving Pause & HUD ---
    def check_safety(self) -> Dict[str, Any]:
        # 1. Human co-driving monitor (ESC -> RED permanent stop; mouse/key -> AMBER 15s countdown -> fresh screenshot)
        self.takeover.check_and_wait_if_paused()
        self.safety.check_escape()
        self.safety.check_rate_limit()

        st = self.get_raw_state()
        vp = self.ensure_viewport()
        active_win = next((w for w in st.get("windows", []) if w.get("active")), None)
        active_app = (active_win.get("app", "") if active_win else "")
        active_title = (active_win.get("title", "") if active_win else "")

        # 2. Top-left (0,0) corner emergency failsafe
        if self.cfg.failsafe_enabled:
            cx, cy = int(st.get("cursor_x", 500)), int(st.get("cursor_y", 500))
            nx, ny = vp.logical_to_norm(cx, cy)
            at_global_corner = (
                abs(cx - vp.desktop_min_x) <= 8 and abs(cy - vp.desktop_min_y) <= 8
            )
            at_viewport_corner = (
                0 <= nx <= FAILSAFE_THRESHOLD_NORM and 0 <= ny <= FAILSAFE_THRESHOLD_NORM
            )
            if (at_global_corner or at_viewport_corner) and not self.last_intentionally_zero:
                self.takeover.trigger_abort("Failsafe (0,0) triggered  ·  Control returned")
                raise UserAbortedError(
                    f"FAILSAFE TRIGGERED: Cursor is in the top-left corner ({cx},{cy}). "
                    "Move the pointer away from (0,0) before resuming."
                )

        # 3. Arm glowing BLUE HUD on the exact target monitor being controlled
        label = active_title or active_app
        self.takeover.arm(monitor=vp.monitor_name, app=label)
        return st

    # --- Capture Helpers ---
    def _capture_raw_image(
        self,
        layout: DesktopLayout,
        target_mon: MonitorInfo,
        cursor_xy: Tuple[int, int],
        want_single_mon_native: bool,
    ) -> Tuple[Image.Image, bool]:
        """
        Captures raw desktop or single-monitor image.
        Returns (PIL.Image RGBA, already_cropped_to_monitor: bool).
        """
        cx, cy = cursor_xy
        cursor_on_target = (
            target_mon.x <= cx < target_mon.x + target_mon.w
            and target_mon.y <= cy < target_mon.y + target_mon.h
        )

        # KDE Wayland: spectacle
        if self.os_name == "Linux" and shutil.which("spectacle") and self.session_type == "wayland":
            # If cursor is on target monitor and we want a single monitor, `spectacle -m` captures
            # ONLY that monitor at exact native resolution (immune to mixed-DPI scaling issues!).
            if want_single_mon_native and (len(layout.monitors) == 1 or cursor_on_target):
                flag = "-m" if len(layout.monitors) > 1 else "-f"
                res = subprocess.run(
                    ["spectacle", flag, "-b", "-n", "-o", RAW_CAP_PATH],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                if res.returncode == 0 and os.path.exists(RAW_CAP_PATH):
                    return Image.open(RAW_CAP_PATH).convert("RGBA"), True

            res = subprocess.run(
                ["spectacle", "-f", "-b", "-n", "-o", RAW_CAP_PATH],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            if res.returncode == 0 and os.path.exists(RAW_CAP_PATH):
                return Image.open(RAW_CAP_PATH).convert("RGBA"), False

        # wlroots Wayland: grim
        if self.os_name == "Linux" and shutil.which("grim") and self.session_type == "wayland":
            cmd = ["grim", "-o", target_mon.name, RAW_CAP_PATH] if want_single_mon_native else ["grim", RAW_CAP_PATH]
            res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if res.returncode == 0 and os.path.exists(RAW_CAP_PATH):
                return Image.open(RAW_CAP_PATH).convert("RGBA"), want_single_mon_native

        # GNOME Wayland: gnome-screenshot
        if self.os_name == "Linux" and shutil.which("gnome-screenshot") and self.session_type == "wayland":
            res = subprocess.run(["gnome-screenshot", "-f", RAW_CAP_PATH], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if res.returncode == 0 and os.path.exists(RAW_CAP_PATH):
                return Image.open(RAW_CAP_PATH).convert("RGBA"), False

        # macOS: screencapture
        if self.os_name == "Darwin" and shutil.which("screencapture"):
            res = subprocess.run(["screencapture", "-x", RAW_CAP_PATH], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if res.returncode == 0 and os.path.exists(RAW_CAP_PATH):
                return Image.open(RAW_CAP_PATH).convert("RGBA"), False

        # Universal fallback (Windows / Linux X11 / macOS): mss
        import mss

        with mss.mss() as sct:
            if want_single_mon_native and target_mon.index < len(sct.monitors):
                raw_sct = sct.grab(sct.monitors[target_mon.index])
                return Image.frombytes("RGBA", raw_sct.size, raw_sct.bgra, "raw", "BGRA"), True
            raw_sct = sct.grab(sct.monitors[0])
            return Image.frombytes("RGBA", raw_sct.size, raw_sct.bgra, "raw", "BGRA"), False

    def take_screenshot(
        self,
        scope: str = "monitor",
        monitor: Optional[str] = None,
        window_target: str = "",
        region: Optional[List[float]] = None,
        max_width: Optional[int] = None,
        image_format: Optional[str] = None,
        jpeg_quality: Optional[int] = None,
        draw_overlay: bool = True,
        draw_grid: Optional[bool] = None,
        dedup: bool = False,
        force: bool = True,
    ) -> Tuple[Dict[str, Any], Optional[Tuple[str, str]]]:
        """
        Turbo capture: runs spectacle (/dev/shm .ppm) in parallel with KWin DBus state,
        crops to monitor/window/region, preserves aspect ratio, applies fast BILINEAR +
        JPEG(optimize=False) + 64-bit dHash dedup + subtle 100-unit Low-Effort grid.
        """
        layout = self.detect_layout()
        sc = (scope or "monitor").strip().lower()
        if region is not None:
            sc = "region"
        if monitor:
            self.active_monitor_selector = monitor

        # Parallelize KWin DBus state fetch with Spectacle capture when safe (saves ~35ms every turn!)
        can_parallel = (
            self.os_name == "Linux"
            and self.session_type == "wayland"
            and bool(shutil.which("spectacle"))
            and not (sc == "monitor" and len(layout.monitors) > 1 and (self.active_monitor_selector or "").lower() == "cursor")
        )
        if can_parallel:
            pre_mon = self.resolve_monitor(layout, monitor, None)
            pre_single = (sc == "monitor" and len(layout.monitors) == 1)
            fut_state = self._pool.submit(self.get_raw_state)
            img, already_cropped = self._capture_raw_image(layout, pre_mon, (pre_mon.x, pre_mon.y), pre_single)
            raw_state = fut_state.result()
        else:
            raw_state = self.get_raw_state()
            img, already_cropped = None, False  # type: ignore[assignment]

        cx, cy = int(raw_state.get("cursor_x", 0)), int(raw_state.get("cursor_y", 0))
        wins = raw_state.get("windows", [])
        target_mon = self.resolve_monitor(layout, monitor, (cx, cy))

        logical_left, logical_top, logical_w, logical_h = target_mon.x, target_mon.y, target_mon.w, target_mon.h
        win_title = ""
        want_single_native = (sc == "monitor")

        if sc == "window":
            t_low = (window_target or "").strip().lower()
            matched = next(
                (
                    w for w in wins
                    if not w.get("minimized")
                    and (
                        (not t_low and w.get("active"))
                        or (t_low and (t_low in w.get("title", "").lower() or t_low in w.get("app", "").lower()))
                    )
                ),
                None,
            )
            if matched and matched.get("w", 0) > 20 and matched.get("h", 0) > 20:
                logical_left = int(matched["x"])
                logical_top = int(matched["y"])
                logical_w = int(matched["w"])
                logical_h = int(matched["h"])
                win_title = matched.get("title", "")
                want_single_native = False
            else:
                sc = "monitor"
                want_single_native = True

        elif sc == "region":
            if not region or len(region) != 4:
                raise ValueError("region must be [x1, y1, x2, y2] in normalized 0..1000 coordinates.")
            rx1, ry1, rx2, ry2 = [float(v) for v in region]
            if not all(math.isfinite(v) for v in (rx1, ry1, rx2, ry2)):
                raise ValueError("region contains non-finite values.")
            base_vp = self.ensure_viewport()
            lx1, ly1 = base_vp.to_logical(min(rx1, rx2), min(ry1, ry2), "normalized")
            lx2, ly2 = base_vp.to_logical(max(rx1, rx2), max(ry1, ry2), "normalized")
            logical_left = int(round(lx1))
            logical_top = int(round(ly1))
            logical_w = max(20, int(round(lx2 - lx1)))
            logical_h = max(20, int(round(ly2 - ly1)))
            want_single_native = False

        if img is None:
            img, already_cropped = self._capture_raw_image(layout, target_mon, (cx, cy), want_single_native)
        raw_w, raw_h = img.size

        if not already_cropped:
            need_crop = (
                logical_left != layout.min_x
                or logical_top != layout.min_y
                or logical_w != layout.total_w
                or logical_h != layout.total_h
            )
            if need_crop:
                sx = raw_w / float(max(1, layout.total_w))
                sy = raw_h / float(max(1, layout.total_h))
                cx1 = max(0, min(raw_w - 1, int(round((logical_left - layout.min_x) * sx))))
                cy1 = max(0, min(raw_h - 1, int(round((logical_top - layout.min_y) * sy))))
                cx2 = max(cx1 + 1, min(raw_w, int(round((logical_left + logical_w - layout.min_x) * sx))))
                cy2 = max(cy1 + 1, min(raw_h, int(round((logical_top + logical_h - layout.min_y) * sy))))
                img = img.crop((cx1, cy1, cx2, cy2))

        phys_w, phys_h = img.size
        cap_w = max(320, min(2560, int(max_width or self.cfg.default_max_width)))
        if phys_w > cap_w:
            img_w = cap_w
            img_h = max(1, int(round(phys_h * (cap_w / float(phys_w)))))
            img = img.resize((img_w, img_h), Image.Resampling.BILINEAR)
        else:
            img_w, img_h = phys_w, phys_h

        frame_hash = compute_dhash64(img)
        unchanged = bool(dedup and not force and self.last_frame_hash == frame_hash)
        self.last_frame_hash = frame_hash

        vp = CaptureViewport(
            scope=sc,
            monitor_name=target_mon.name,
            logical_left=logical_left,
            logical_top=logical_top,
            logical_w=logical_w,
            logical_h=logical_h,
            image_w=img_w,
            image_h=img_h,
            desktop_min_x=layout.min_x,
            desktop_min_y=layout.min_y,
            desktop_total_w=layout.total_w,
            desktop_total_h=layout.total_h,
            window_title=win_title,
        )
        self.last_viewport = vp

        nx, ny = vp.logical_to_norm(cx, cy)
        ix, iy = vp.logical_to_image(cx, cy)
        active_win = next((w for w in wins if w.get("active")), None)
        active_title = (active_win.get("title", "")[:60] if active_win else "")

        if unchanged:
            return {
                "ok": True,
                "unchanged": True,
                "scope": sc,
                "mon": target_mon.name,
                "cur": [nx, ny],
                "win": win_title or active_title,
            }, None

        if draw_overlay:
            use_grid = self.cfg.draw_grid_default if draw_grid is None else bool(draw_grid)
            overlay = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)

            # Subtle 100-unit translucent gridlines (huge accuracy boost for Low-Effort / Flash models!)
            if use_grid:
                for val in range(100, 1000, 100):
                    px = int(round((val / 1000.0) * img_w))
                    py = int(round((val / 1000.0) * img_h))
                    draw.line((px, 16, px, img_h), fill=(255, 255, 130, 42), width=1)
                    draw.line((26, py, img_w, py), fill=(255, 255, 130, 42), width=1)

            # Slim normalized 0..1000 coordinate rulers
            draw.rectangle((0, 0, img_w, 16), fill=(0, 0, 0, 130))
            draw.rectangle((0, 16, 26, img_h), fill=(0, 0, 0, 130))
            for val in range(50, 1000, 50):
                px = int(round((val / 1000.0) * img_w))
                py = int(round((val / 1000.0) * img_h))
                if val % 100 == 0:
                    draw.line((px, 0, px, 14), fill=(255, 255, 100, 230), width=1)
                    draw.text((px + 2, 2), str(val), fill=(255, 255, 100, 245))
                    draw.line((0, py, 24, py), fill=(255, 255, 100, 230), width=1)
                    draw.text((2, py + 1), str(val), fill=(255, 255, 100, 245))
                else:
                    draw.line((px, 0, px, 7), fill=(200, 200, 200, 150), width=1)
                    draw.line((0, py, 9, py), fill=(200, 200, 200, 150), width=1)

            # Green target ring at last clicked point
            if self.last_action_logical is not None:
                alx, aly = self.last_action_logical
                aix, aiy = vp.logical_to_image(alx, aly)
                if 0 <= aix <= img_w and 0 <= aiy <= img_h:
                    draw.ellipse((aix - 16, aiy - 16, aix + 16, aiy + 16), outline=(0, 255, 110, 220), width=2)

            # Red crosshair at current cursor position if inside viewport
            if 0 <= nx <= 1000 and 0 <= ny <= 1000:
                draw.ellipse((ix - 13, iy - 13, ix + 13, iy + 13), outline=(255, 255, 255, 230), width=3)
                draw.ellipse((ix - 13, iy - 13, ix + 13, iy + 13), outline=(255, 30, 30, 255), width=2)
                draw.line((ix - 20, iy, ix + 20, iy), fill=(255, 30, 30, 255), width=2)
                draw.line((ix, iy - 20, ix, iy + 20), fill=(255, 30, 30, 255), width=2)
                lbl = f"({nx},{ny})"
                lx = ix + 16 if ix < img_w - 85 else ix - 74
                ly = iy + 10 if iy < img_h - 26 else iy - 22
                draw.rectangle((lx - 2, ly - 1, lx + 60, ly + 13), fill=(0, 0, 0, 210), outline=(255, 45, 45, 255))
                draw.text((lx + 2, ly), lbl, fill=(255, 255, 255, 255))

            img = Image.alpha_composite(img, overlay)

        fmt = (image_format or self.cfg.default_format).strip().lower()
        rgb = img.convert("RGB")
        buf = io.BytesIO()
        if fmt == "png":
            rgb.save(buf, format="PNG", compress_level=1)
            mime = "image/png"
            out_path = SCREENSHOT_PATH_PNG
        else:
            q = max(30, min(95, int(jpeg_quality or self.cfg.default_jpeg_quality)))
            rgb.save(buf, format="JPEG", quality=q, optimize=False)
            mime = "image/jpeg"
            out_path = SCREENSHOT_PATH_JPG

        raw_bytes = buf.getvalue()
        try:
            with open(out_path, "wb") as f:
                f.write(raw_bytes)
        except Exception:
            pass

        b64 = base64.b64encode(raw_bytes).decode("ascii")
        meta = {
            "ok": True,
            "scope": sc,
            "mon": target_mon.name,
            "monitors_count": len(layout.monitors),
            "img": [img_w, img_h],
            "cur": [nx, ny],
            "win": win_title or active_title,
            "path": out_path,
            "bytes": len(raw_bytes),
        }
        return meta, (b64, mime)

    # --- Low-level Pointer & Keyboard Dispatch ---
    def _use_uinput(self) -> bool:
        return self.os_name == "Linux" and (self.session_type == "wayland" or self.uinput.is_writable())

    def _hud_track_logical(self, lx: float, ly: float, ripple: bool = False) -> None:
        layout = self.detect_layout()
        mon = self.resolve_monitor(layout)
        mx = ((lx - mon.x) / max(1, mon.w)) * 1000.0
        my = ((ly - mon.y) / max(1, mon.h)) * 1000.0
        self.hud.update_cursor(mx, my, ripple=ripple)

    def _move_logical(self, lx: float, ly: float, vp: CaptureViewport, ripple: bool = False) -> None:
        self._hud_track_logical(lx, ly, ripple=ripple)
        if self._use_uinput():
            gnx, gny = vp.logical_to_uinput_global_norm(lx, ly)
            self.uinput.move_global_norm(gnx, gny)
        else:
            import pyautogui

            pyautogui.moveTo(int(round(lx)), int(round(ly)))

    def _interruptible_sleep(self, ms: int) -> None:
        if ms <= 0:
            return
        end = time.monotonic() + (ms / 1000.0)
        while True:
            self.takeover.consume_abort_if_any()
            self.safety.check_escape()
            rem = end - time.monotonic()
            if rem <= 0:
                break
            time.sleep(min(0.05, rem))

    def move(
        self, x: float, y: float, coord_mode: str = "normalized",
        settle_ms: int = 180, return_screenshot: bool = True,
    ) -> Tuple[Dict[str, Any], Optional[Tuple[str, str]]]:
        self.check_safety()
        vp = self.ensure_viewport()
        lx, ly = vp.to_logical(x, y, coord_mode)
        nx, ny = vp.logical_to_norm(lx, ly)
        self.last_intentionally_zero = (nx <= FAILSAFE_THRESHOLD_NORM and ny <= FAILSAFE_THRESHOLD_NORM)
        self.last_action_logical = (lx, ly)

        self._move_logical(lx, ly, vp)
        self._interruptible_sleep(settle_ms)
        self.safety.audit("move", {"norm": [nx, ny]})

        res: Dict[str, Any] = {"ok": True, "action": "move", "pos": [nx, ny]}
        img_pair = None
        if return_screenshot:
            vmeta, img_pair = self.take_screenshot(scope=vp.scope, dedup=True, force=False)
            res["val"] = vmeta
        return res, img_pair

    def click(
        self,
        x: Optional[float] = None,
        y: Optional[float] = None,
        button: str = "left",
        count: int = 1,
        coord_mode: str = "normalized",
        settle_ms: Optional[int] = None,
        return_screenshot: bool = True,
    ) -> Tuple[Dict[str, Any], Optional[Tuple[str, str]]]:
        self.check_safety()
        vp = self.ensure_viewport()
        if x is not None and y is not None:
            lx, ly = vp.to_logical(x, y, coord_mode)
            nx, ny = vp.logical_to_norm(lx, ly)
            self.last_intentionally_zero = (nx <= FAILSAFE_THRESHOLD_NORM and ny <= FAILSAFE_THRESHOLD_NORM)
            self.last_action_logical = (lx, ly)
            self._move_logical(lx, ly, vp, ripple=True)
            time.sleep(0.03)
        else:
            st = self.get_raw_state()
            lx, ly = float(st["cursor_x"]), float(st["cursor_y"])
            nx, ny = vp.logical_to_norm(lx, ly)
            self.last_action_logical = (lx, ly)
            self._hud_track_logical(lx, ly, ripple=True)

        if self._use_uinput():
            self.uinput.click_button(button=button, count=count)
        else:
            import pyautogui

            pyautogui.click(button=button, clicks=count)

        self._interruptible_sleep(self.cfg.default_settle_ms if settle_ms is None else settle_ms)
        self.safety.audit("click", {"norm": [nx, ny], "button": button, "count": count})

        res: Dict[str, Any] = {"ok": True, "action": "click", "pos": [nx, ny], "btn": button, "n": count}
        img_pair = None
        if return_screenshot:
            vmeta, img_pair = self.take_screenshot(scope=vp.scope, dedup=True, force=False)
            res["val"] = vmeta
        return res, img_pair

    def drag(
        self,
        start_x: float, start_y: float, end_x: float, end_y: float,
        button: str = "left", coord_mode: str = "normalized",
        settle_ms: Optional[int] = None, return_screenshot: bool = True,
    ) -> Tuple[Dict[str, Any], Optional[Tuple[str, str]]]:
        self.check_safety()
        vp = self.ensure_viewport()
        slx, sly = vp.to_logical(start_x, start_y, coord_mode)
        elx, ely = vp.to_logical(end_x, end_y, coord_mode)
        snx, sny = vp.logical_to_norm(slx, sly)
        enx, eny = vp.logical_to_norm(elx, ely)
        self.last_action_logical = (elx, ely)

        if self._use_uinput():
            sgnx, sgny = vp.logical_to_uinput_global_norm(slx, sly)
            egnx, egny = vp.logical_to_uinput_global_norm(elx, ely)
            self.uinput.drag_global_norm(
                sgnx, sgny, egnx, egny, button=button,
                step_guard=lambda: (self.takeover.consume_abort_if_any(), self.safety.check_escape()),
            )
        else:
            import pyautogui

            pyautogui.moveTo(int(round(slx)), int(round(sly)))
            pyautogui.dragTo(int(round(elx)), int(round(ely)), duration=0.25, button=button)

        self._interruptible_sleep(self.cfg.default_settle_ms if settle_ms is None else settle_ms)
        self.safety.audit("drag", {"from": [snx, sny], "to": [enx, eny]})

        res: Dict[str, Any] = {"ok": True, "action": "drag", "from": [snx, sny], "to": [enx, eny]}
        img_pair = None
        if return_screenshot:
            vmeta, img_pair = self.take_screenshot(scope=vp.scope, dedup=True, force=False)
            res["val"] = vmeta
        return res, img_pair

    def scroll(
        self,
        dy: int = -3, dx: int = 0,
        x: Optional[float] = None, y: Optional[float] = None,
        coord_mode: str = "normalized", settle_ms: int = 300,
        return_screenshot: bool = True,
    ) -> Tuple[Dict[str, Any], Optional[Tuple[str, str]]]:
        self.check_safety()
        vp = self.ensure_viewport()
        if x is not None and y is not None:
            lx, ly = vp.to_logical(x, y, coord_mode)
            self._move_logical(lx, ly, vp)
            time.sleep(0.03)

        if self._use_uinput():
            self.uinput.scroll(dy=dy, dx=dx)
        else:
            import pyautogui

            pyautogui.scroll(dy * 100)

        self._interruptible_sleep(settle_ms)
        self.safety.audit("scroll", {"dy": dy, "dx": dx})

        res: Dict[str, Any] = {"ok": True, "action": "scroll", "dy": dy, "dx": dx}
        img_pair = None
        if return_screenshot:
            vmeta, img_pair = self.take_screenshot(scope=vp.scope, dedup=True, force=False)
            res["val"] = vmeta
        return res, img_pair

    # --- Direct D-Bus Clipboard Read / Write (~1ms on KDE!) with Preservation ---
    def get_clipboard(self) -> Optional[str]:
        if self.os_name == "Linux":
            if "KDE" in self.desktop_env:
                try:
                    import dbus

                    klip = dbus.SessionBus().get_object("org.kde.klipper", "/klipper")
                    return str(klip.getClipboardContents(dbus_interface="org.kde.klipper.klipper"))
                except Exception:
                    pass
            if shutil.which("wl-paste"):
                r = subprocess.run(["wl-paste", "--no-newline"], capture_output=True, text=True)
                if r.returncode == 0:
                    return r.stdout
            if shutil.which("xclip"):
                r = subprocess.run(["xclip", "-o", "-selection", "clipboard"], capture_output=True, text=True)
                if r.returncode == 0:
                    return r.stdout
        try:
            import pyperclip

            return pyperclip.paste()
        except Exception:
            return None

    def set_clipboard(self, text: str) -> bool:
        if self.os_name == "Linux":
            if "KDE" in self.desktop_env:
                try:
                    import dbus

                    klip = dbus.SessionBus().get_object("org.kde.klipper", "/klipper")
                    klip.setClipboardContents(text, dbus_interface="org.kde.klipper.klipper")
                    return True
                except Exception:
                    pass
            if shutil.which("wl-copy"):
                r = subprocess.run(["wl-copy", "--", text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if r.returncode == 0:
                    return True
            if shutil.which("xclip"):
                r = subprocess.run(
                    ["xclip", "-i", "-selection", "clipboard"],
                    input=text, text=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                if r.returncode == 0:
                    return True
        try:
            import pyperclip

            pyperclip.copy(text)
            return True
        except Exception:
            return False

    def type_text(
        self,
        text: str,
        x: Optional[float] = None,
        y: Optional[float] = None,
        coord_mode: str = "normalized",
        submit: bool = False,
        clear_first: bool = False,
        settle_ms: Optional[int] = None,
        return_screenshot: bool = True,
    ) -> Tuple[Dict[str, Any], Optional[Tuple[str, str]]]:
        raw_st = self.check_safety()
        self.safety.validate_text(text)
        vp = self.ensure_viewport()

        # Optional 1-call compound click + type (saves a full LLM turn!)
        if x is not None and y is not None:
            lx, ly = vp.to_logical(x, y, coord_mode)
            self.last_action_logical = (lx, ly)
            self._move_logical(lx, ly, vp, ripple=True)
            if self._use_uinput():
                self.uinput.click_button("left", 1)
            else:
                import pyautogui

                pyautogui.click(button="left", clicks=1)
            time.sleep(0.05)

        active_win = next((w for w in raw_st.get("windows", []) if w.get("active")), None)
        active_app = ((active_win.get("app", "") + " " + active_win.get("title", "")) if active_win else "").lower()
        is_terminal = any(t in active_app for t in TERMINAL_CLASSES)

        if clear_first and not is_terminal:
            self.uinput.press_combo("ctrl+a") if self._use_uinput() else self.press_key("ctrl+a", settle_ms=0, return_screenshot=False)
            time.sleep(0.025)
            self.uinput.press_combo("backspace") if self._use_uinput() else self.press_key("backspace", settle_ms=0, return_screenshot=False)
            time.sleep(0.025)

        prev_clip = self.get_clipboard() if self.cfg.preserve_clipboard else None
        if not self.set_clipboard(text):
            raise RuntimeError("Failed to write text to system clipboard.")

        time.sleep(0.02)
        paste_combo = "ctrl+shift+v" if is_terminal else ("cmd+v" if self.os_name == "Darwin" else "ctrl+v")
        if self._use_uinput():
            self.uinput.press_combo(paste_combo)
        else:
            self.press_key(paste_combo, settle_ms=0, return_screenshot=False)
        time.sleep(0.045)

        if submit:
            if self._use_uinput():
                self.uinput.press_combo("enter")
            else:
                self.press_key("enter", settle_ms=0, return_screenshot=False)
            time.sleep(0.03)

        if prev_clip is not None and prev_clip != text:
            time.sleep(0.04)
            self.set_clipboard(prev_clip)

        self._interruptible_sleep(self.cfg.default_settle_ms if settle_ms is None else settle_ms)
        self.safety.audit("type_text", {"len": len(text), "submit": submit, "clicked": x is not None})

        res: Dict[str, Any] = {"ok": True, "action": "type", "len": len(text), "submit": submit}
        img_pair = None
        if return_screenshot:
            vmeta, img_pair = self.take_screenshot(scope=vp.scope, dedup=True, force=False)
            res["val"] = vmeta
        return res, img_pair

    def press_key(
        self,
        key: str,
        repeat: int = 1,
        settle_ms: Optional[int] = None,
        return_screenshot: bool = True,
    ) -> Tuple[Dict[str, Any], Optional[Tuple[str, str]]]:
        self.check_safety()
        self.safety.validate_hotkey(key)
        vp = self.ensure_viewport()

        for i in range(max(1, min(30, repeat))):
            self.safety.check_escape()
            if self._use_uinput():
                self.uinput.press_combo(key)
            else:
                import pyautogui

                parts = [p.strip().lower() for p in key.split("+") if p.strip()]
                pyautogui.hotkey(*parts)
            if i + 1 < repeat:
                time.sleep(0.04)

        self._interruptible_sleep(self.cfg.default_settle_ms if settle_ms is None else settle_ms)
        self.safety.audit("key", {"key": key, "repeat": repeat})

        res: Dict[str, Any] = {"ok": True, "action": "key", "key": key, "n": repeat}
        img_pair = None
        if return_screenshot:
            vmeta, img_pair = self.take_screenshot(scope=vp.scope, dedup=True, force=False)
            res["val"] = vmeta
        return res, img_pair

    def wait(self, seconds: float = 1.0, return_screenshot: bool = True) -> Tuple[Dict[str, Any], Optional[Tuple[str, str]]]:
        secs = max(0.05, min(30.0, float(seconds)))
        self._interruptible_sleep(int(round(secs * 1000)))
        vp = self.ensure_viewport()
        res: Dict[str, Any] = {"ok": True, "action": "wait", "s": round(secs, 2)}
        img_pair = None
        if return_screenshot:
            vmeta, img_pair = self.take_screenshot(scope=vp.scope, dedup=True, force=False)
            res["val"] = vmeta
        return res, img_pair

    # --- Window & Monitor Management ---
    def manage_windows(
        self,
        action: str = "list",
        target: str = "",
        command: str = "",
        x: Optional[int] = None,
        y: Optional[int] = None,
        w: Optional[int] = None,
        h: Optional[int] = None,
        settle_ms: int = 400,
        return_screenshot: bool = True,
    ) -> Tuple[Dict[str, Any], Optional[Tuple[str, str]]]:
        act = (action or "list").strip().lower()
        layout = self.detect_layout()

        if act == "list_monitors":
            layout = self.detect_layout(force_refresh=True)
            cur_mon = self.resolve_monitor(layout)
            return {
                "ok": True,
                "active_selector": self.active_monitor_selector,
                "selected_monitor": cur_mon.name,
                "desktop_bounds": [layout.min_x, layout.min_y, layout.total_w, layout.total_h],
                "monitors": [m.to_dict() for m in layout.monitors],
            }, None

        if act == "list":
            raw = self.get_raw_state()
            vp = self.ensure_viewport()
            out_wins = []
            for win in raw.get("windows", []):
                nx1, ny1 = vp.logical_to_norm(win["x"], win["y"])
                nx2, ny2 = vp.logical_to_norm(win["x"] + win["w"], win["y"] + win["h"])
                out_wins.append({
                    "id": win.get("id", ""),
                    "app": win.get("app", ""),
                    "title": win.get("title", "")[:80],
                    "active": bool(win.get("active")),
                    "min": bool(win.get("minimized")),
                    "mon": win.get("monitor", ""),
                    "bbox": [nx1, ny1, nx2, ny2],
                    "center": [(nx1 + nx2) // 2, (ny1 + ny2) // 2],
                })
            return {"ok": True, "mon": vp.monitor_name, "windows": out_wins}, None

        if act == "launch":
            cmd_to_run = (command or target).strip()
            if not cmd_to_run:
                raise ValueError("Specify 'command' or 'target' to launch an application.")
            if self.os_name == "Linux" and shutil.which("systemd-run"):
                subprocess.Popen(
                    ["systemd-run", "--user", "--collect", "sh", "-c", cmd_to_run],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            else:
                subprocess.Popen(
                    cmd_to_run, shell=True,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            self._interruptible_sleep(max(1000, settle_ms))
            res: Dict[str, Any] = {"ok": True, "action": "launch", "cmd": cmd_to_run}
            img_pair = None
            if return_screenshot:
                vmeta, img_pair = self.take_screenshot(dedup=False, force=True)
                res["val"] = vmeta
            return res, img_pair

        # OS-specific window control
        vp = self.ensure_viewport()
        gx = (x + vp.logical_left) if x is not None else None
        gy = (y + vp.logical_top) if y is not None else None

        if KWinHelper.is_available():
            kres = KWinHelper.window_action(act, target=target, x=gx, y=gy, w=w, h=h)
        elif self.os_name == "Windows":
            kres = MultiOSWindowHelper.window_action_windows(act, target=target, x=gx, y=gy, w=w, h=h)
        elif self.os_name == "Darwin":
            kres = MultiOSWindowHelper.window_action_macos(act, target=target)
        else:
            kres = MultiOSWindowHelper.window_action_x11(act, target=target)

        self._interruptible_sleep(settle_ms)
        img_pair = None
        if return_screenshot and kres.get("ok"):
            vmeta, img_pair = self.take_screenshot(dedup=True, force=False)
            kres["val"] = vmeta
        return kres, img_pair

    # --- Pre-Flight Validated Atomic Batch ---
    def run_batch(self, steps: List[Dict[str, Any]], settle_ms: Optional[int] = None) -> Tuple[Dict[str, Any], Optional[Tuple[str, str]]]:
        if not isinstance(steps, list) or not steps:
            raise ValueError("steps must be a non-empty list.")
        if len(steps) > self.cfg.max_batch_steps:
            raise ValueError(f"desktop_batch allows at most {self.cfg.max_batch_steps} steps.")

        allowed_subtools = {
            "desktop_click", "desktop_move", "desktop_drag", "desktop_scroll",
            "desktop_type", "desktop_key", "desktop_wait", "desktop_act_element",
        }
        # Pre-flight validation: fail cleanly BEFORE step 0 executes!
        for idx, st in enumerate(steps):
            if not isinstance(st, dict):
                raise ValueError(f"Step {idx} invalid: must be an object.")
            tname = st.get("tool", "")
            sargs = st.get("args", {}) or {}
            if tname not in allowed_subtools:
                raise ValueError(f"Step {idx}: tool '{tname}' is not allowed inside desktop_batch.")
            if tname == "desktop_key":
                self.safety.validate_hotkey(str(sargs.get("key", "")))
            elif tname == "desktop_type":
                self.safety.validate_text(str(sargs.get("text", "")))
            elif tname in ("desktop_click", "desktop_move"):
                for k in ("x", "y"):
                    if k in sargs and sargs[k] is not None and not math.isfinite(float(sargs[k])):
                        raise ValueError(f"Step {idx}: non-finite coordinate '{k}'.")

        executed = 0
        for st in steps:
            self.takeover.check_and_wait_if_paused()
            self.safety.check_escape()
            tname = st["tool"]
            sargs = dict(st.get("args", {}) or {})
            sargs["return_screenshot"] = False
            sargs.setdefault("settle_ms", 35)
            dispatch_tool(self, tname, sargs)
            executed += 1

        self._interruptible_sleep(self.cfg.default_settle_ms if settle_ms is None else settle_ms)
        vp = self.ensure_viewport()
        vmeta, img_pair = self.take_screenshot(scope=vp.scope, dedup=True, force=False)
        return {"ok": True, "action": "batch", "n": executed, "val": vmeta}, img_pair

    # --- System Doctor ---
    @staticmethod
    def _detect_linux_distro() -> Tuple[str, str]:
        """Return (distro_id, pretty_name) from /etc/os-release."""
        distro_id = "linux"
        pretty = platform.platform()
        try:
            text = Path("/etc/os-release").read_text(encoding="utf-8", errors="ignore")
            kv: Dict[str, str] = {}
            for line in text.splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    kv[k.strip()] = v.strip().strip('"').strip("'")
            distro_id = kv.get("ID", "linux").lower()
            pretty = kv.get("PRETTY_NAME", pretty)
        except Exception:
            pass
        return distro_id, pretty

    def _detect_environment(self) -> Dict[str, Any]:
        if self.os_name == "Linux":
            distro_id, pretty = self._detect_linux_distro()
            if shutil.which("apt-get") or shutil.which("apt"):
                pkg_mgr = "apt"
            elif shutil.which("dnf"):
                pkg_mgr = "dnf"
            elif shutil.which("pacman"):
                pkg_mgr = "pacman"
            elif shutil.which("zypper"):
                pkg_mgr = "zypper"
            else:
                pkg_mgr = "unknown"

            de = self.desktop_env.lower()
            if self.session_type == "wayland":
                if "kde" in de or "plasma" in de or KWinHelper.is_available():
                    compositor = "kwin_wayland"
                elif "gnome" in de or "ubuntu" in de:
                    compositor = "gnome_wayland"
                elif any(k in de for k in ("hyprland", "sway", "wlroots", "river", "niri", "wayfire")) or os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") or os.environ.get("SWAYSOCK"):
                    compositor = "wlroots"
                else:
                    compositor = "wayland_other"
            elif self.session_type == "x11":
                compositor = "x11"
            else:
                compositor = self.session_type or "unknown"
        elif self.os_name == "Darwin":
            distro_id, pretty = "macos", f"macOS {platform.mac_ver()[0]}"
            pkg_mgr = "brew" if shutil.which("brew") else "pip"
            compositor = "quartz_macos"
        elif self.os_name == "Windows":
            distro_id, pretty = "windows", f"Windows {platform.release()}"
            pkg_mgr = "winget" if shutil.which("winget") else "pip"
            compositor = "dwm_windows"
        else:
            distro_id, pretty = self.os_name.lower(), platform.platform()
            pkg_mgr = "unknown"
            compositor = "unknown"

        return {
            "distro_id": distro_id,
            "distro": pretty,
            "package_manager": pkg_mgr,
            "compositor": compositor,
            "python": platform.python_version(),
            "uv_available": bool(shutil.which("uv")),
        }

    @staticmethod
    def _pkg_install_cmd(pkg_mgr: str, pkgs: List[str]) -> str:
        clean = [p for p in pkgs if p]
        if not clean:
            return ""
        joined = " ".join(clean)
        if pkg_mgr == "apt":
            return f"sudo apt update && sudo apt install -y {joined}"
        if pkg_mgr == "dnf":
            return f"sudo dnf install -y {joined}"
        if pkg_mgr == "pacman":
            return f"sudo pacman -S --needed {joined}"
        if pkg_mgr == "zypper":
            return f"sudo zypper install -y {joined}"
        if pkg_mgr == "brew":
            return f"brew install {joined}"
        return f"pip install {joined}"

    def doctor(self, fix: bool = False) -> Dict[str, Any]:
        import importlib.util

        uinput_ok = UInputDriver.is_writable()
        kwin_ok = KWinHelper.is_available()
        atspi_ok = AtSpiInspector.is_available()
        esc_kbds = len(self.safety._get_evdev_keyboards()) if self.os_name == "Linux" else (1 if self.os_name == "Windows" else 0)
        spectacle_ok = bool(shutil.which("spectacle"))
        grim_ok = bool(shutil.which("grim"))
        gnome_shot_ok = bool(shutil.which("gnome-screenshot"))
        klipper_ok = bool(shutil.which("qdbus6"))
        wlcopy_ok = bool(shutil.which("wl-copy"))
        x11_win_ok = bool(shutil.which("wmctrl") or shutil.which("xdotool"))
        x11_clip_ok = bool(shutil.which("xclip") or shutil.which("xsel"))
        pyqt6_ok = importlib.util.find_spec("PyQt6") is not None
        evdev_ok = importlib.util.find_spec("evdev") is not None
        mss_ok = importlib.util.find_spec("mss") is not None
        pyautogui_ok = importlib.util.find_spec("pyautogui") is not None
        hud_script_ok = bool((Path(__file__).resolve().parent / "hud_overlay.py").exists())

        input_group_ok: Optional[bool] = None
        if self.os_name == "Linux":
            try:
                import grp
                user_gids = set(os.getgroups())
                input_gid = grp.getgrnam("input").gr_gid
                input_group_ok = input_gid in user_gids
            except Exception:
                input_group_ok = False

        fixed_actions = []
        if fix and self.os_name == "Linux" and not uinput_ok and shutil.which("pkexec"):
            cmd = (
                "modprobe uinput || true; "
                "chmod 0666 /dev/uinput && "
                "printf 'KERNEL==\"uinput\", MODE=\"0666\", OPTIONS+=\"static_node=uinput\"\\n' "
                "> /etc/udev/rules.d/99-antigravity-uinput.rules"
            )
            r = subprocess.run(["pkexec", "sh", "-c", cmd], capture_output=True, text=True)
            uinput_ok = UInputDriver.is_writable()
            fixed_actions.append({"step": "pkexec_uinput", "rc": r.returncode, "uinput_writable": uinput_ok})

        env_info = self._detect_environment()
        pkg_mgr = env_info["package_manager"]
        compositor = env_info["compositor"]

        # Determine backend readiness
        if self.os_name == "Linux":
            if self.session_type == "wayland":
                capture_ready = spectacle_ok or grim_ok or gnome_shot_ok
                input_ready = uinput_ok and evdev_ok
            else:
                capture_ready = mss_ok or spectacle_ok or gnome_shot_ok
                input_ready = (uinput_ok and evdev_ok) or pyautogui_ok
        elif self.os_name == "Darwin":
            capture_ready = bool(shutil.which("screencapture")) or mss_ok
            input_ready = pyautogui_ok
        else:
            capture_ready = mss_ok
            input_ready = pyautogui_ok

        # Build actionable, OS/distro-aware recommendations for AI agents & users
        recommendations: List[Dict[str, str]] = []
        if self.os_name == "Linux":
            missing_req_pkgs: List[str] = []
            missing_opt_pkgs: List[str] = []

            pkg_map = {
                "apt": {
                    "evdev": "python3-evdev", "mss": "python3-mss", "pyqt6": "python3-pyqt6",
                    "atspi": "python3-gi gir1.2-atspi-2.0", "wlcopy": "wl-clipboard",
                    "spectacle": "spectacle", "grim": "grim", "gnome_shot": "gnome-screenshot",
                    "x11_win": "wmctrl xdotool", "x11_clip": "xclip",
                },
                "dnf": {
                    "evdev": "python3-evdev", "mss": "python3-mss", "pyqt6": "python3-pyqt6",
                    "atspi": "python3-gobject at-spi2-core", "wlcopy": "wl-clipboard",
                    "spectacle": "spectacle", "grim": "grim", "gnome_shot": "gnome-screenshot",
                    "x11_win": "wmctrl xdotool", "x11_clip": "xclip",
                },
                "pacman": {
                    "evdev": "python-evdev", "mss": "python-mss", "pyqt6": "python-pyqt6",
                    "atspi": "python-gobject at-spi2-core", "wlcopy": "wl-clipboard",
                    "spectacle": "spectacle", "grim": "grim", "gnome_shot": "gnome-screenshot",
                    "x11_win": "wmctrl xdotool", "x11_clip": "xclip",
                },
                "zypper": {
                    "evdev": "python3-evdev", "mss": "python3-mss", "pyqt6": "python3-qt6",
                    "atspi": "python3-gobject typelib-1_0-Atspi-2_0", "wlcopy": "wl-clipboard",
                    "spectacle": "spectacle", "grim": "grim", "gnome_shot": "gnome-screenshot",
                    "x11_win": "wmctrl xdotool", "x11_clip": "xclip",
                },
            }
            pm = pkg_map.get(pkg_mgr, {})

            if not evdev_ok and (self.session_type == "wayland" or not pyautogui_ok):
                missing_req_pkgs.append(pm.get("evdev", "evdev"))
            if not capture_ready:
                if self.session_type == "wayland":
                    if compositor == "kwin_wayland":
                        missing_req_pkgs.append(pm.get("spectacle", "spectacle"))
                    elif compositor == "gnome_wayland":
                        missing_req_pkgs.append(pm.get("gnome_shot", "gnome-screenshot"))
                    else:
                        missing_req_pkgs.append(pm.get("grim", "grim"))
                elif not mss_ok:
                    missing_req_pkgs.append(pm.get("mss", "mss"))

            if self.session_type == "wayland" and not (wlcopy_ok or klipper_ok):
                missing_opt_pkgs.append(pm.get("wlcopy", "wl-clipboard"))
            if self.session_type == "x11":
                if not x11_win_ok:
                    missing_opt_pkgs.append(pm.get("x11_win", "wmctrl"))
                if not x11_clip_ok:
                    missing_opt_pkgs.append(pm.get("x11_clip", "xclip"))
            if not atspi_ok:
                missing_opt_pkgs.append(pm.get("atspi", ""))
            if self.cfg.hud_enabled and not pyqt6_ok:
                missing_opt_pkgs.append(pm.get("pyqt6", "PyQt6"))

            if missing_req_pkgs:
                recommendations.append({
                    "severity": "required",
                    "issue": "Missing core Linux capture/input packages",
                    "command": self._pkg_install_cmd(pkg_mgr, missing_req_pkgs),
                    "note": "Required for native input and screenshots on this session.",
                })
            if not uinput_ok:
                recommendations.append({
                    "severity": "required" if self.session_type == "wayland" else "recommended",
                    "issue": "/dev/uinput is not writable",
                    "command": "python3 ~/.gemini/config/plugins/g-use/server/launcher.py cli desktop_doctor '{\"fix\": true}'",
                    "note": "Creates /etc/udev/rules.d/99-antigravity-uinput.rules and unlocks /dev/uinput.",
                })
            if missing_opt_pkgs:
                recommendations.append({
                    "severity": "recommended",
                    "issue": "Optional packages missing (HUD, AT-SPI 2, clipboard, or window tools)",
                    "command": self._pkg_install_cmd(pkg_mgr, missing_opt_pkgs),
                    "note": "If PyQt6 cannot be installed, set COMPUTER_USE_HUD=0 in mcp_config.json env.",
                })
            if input_group_ok is False and not self.takeover.is_available:
                recommendations.append({
                    "severity": "recommended",
                    "issue": "User is not in the 'input' group (hardware ESC & physical mouse pause disabled)",
                    "command": 'sudo usermod -aG input "$USER"',
                    "note": "Log out and back in once after adding the group.",
                })
            if compositor in ("gnome_wayland", "wlroots"):
                recommendations.append({
                    "severity": "info",
                    "issue": f"Non-KDE Wayland compositor ({compositor})",
                    "command": "",
                    "note": "Window focus/geometry queries are limited by Wayland security outside KDE KWin; prefer scope='monitor' and app launch/shortcuts.",
                })
        elif self.os_name == "Darwin":
            if not input_ready:
                recommendations.append({
                    "severity": "required",
                    "issue": "pyautogui is not installed",
                    "command": "pip3 install pillow mss pyautogui pyperclip PyQt6",
                    "note": "Or install uv (https://docs.astral.sh/uv/) for automatic PEP 723 dependency resolution.",
                })
            recommendations.append({
                "severity": "info",
                "issue": "macOS privacy permissions required",
                "command": "",
                "note": "Grant Screen Recording and Accessibility permissions to Antigravity / Terminal in System Settings -> Privacy & Security.",
            })
        elif self.os_name == "Windows":
            if not input_ready or not capture_ready:
                recommendations.append({
                    "severity": "required",
                    "issue": "Core Python GUI packages missing",
                    "command": "pip install pillow mss pyautogui pyperclip PyQt6",
                    "note": "Or install uv (https://docs.astral.sh/uv/) so launcher.py resolves dependencies automatically.",
                })
            if self.cfg.hud_enabled and not pyqt6_ok:
                recommendations.append({
                    "severity": "recommended",
                    "issue": "PyQt6 not installed (ambient HUD disabled)",
                    "command": "pip install PyQt6",
                    "note": "Or set COMPUTER_USE_HUD=0 in mcp_config.json env.",
                })

        has_required = any(r["severity"] == "required" for r in recommendations)
        has_recommended = any(r["severity"] == "recommended" for r in recommendations)
        ready_tier = "blocked" if (not capture_ready or not input_ready or has_required) else ("degraded" if has_recommended else "full")

        layout = self.detect_layout(force_refresh=True)
        selected = self.resolve_monitor(layout)
        return {
            "ok": capture_ready and input_ready,
            "ready_tier": ready_tier,
            "version": VERSION,
            "os": self.os_name,
            "session_type": self.session_type,
            "desktop_env": self.desktop_env,
            "environment": env_info,
            "selected_monitor": selected.name,
            "monitors": [m.to_dict() for m in layout.monitors],
            "checks": {
                "capture_backend_ready": capture_ready,
                "input_backend_ready": input_ready,
                "uinput_writable": uinput_ok,
                "evdev_available": evdev_ok,
                "mss_available": mss_ok,
                "pyautogui_available": pyautogui_ok,
                "kwin_dbus_scripting": kwin_ok,
                "atspi_semantic_control": atspi_ok,
                "hardware_esc_killswitch": esc_kbds > 0,
                "physical_human_watcher": self.takeover.is_available,
                "input_group_member": input_group_ok,
                "pyqt6_available": pyqt6_ok,
                "hud_overlay_available": hud_script_ok and pyqt6_ok,
                "ramdisk_capture": RAW_CAP_PATH.startswith("/dev/shm"),
                "spectacle_capture": spectacle_ok,
                "grim_capture": grim_ok,
                "gnome_screenshot_capture": gnome_shot_ok,
                "klipper_clipboard": klipper_ok,
                "wl_copy_clipboard": wlcopy_ok,
                "x11_window_tools": x11_win_ok,
                "x11_clipboard": x11_clip_ok,
            },
            "recommendations": recommendations,
            "codrive": {
                "hud": self.hud.status(),
                "takeover": self.takeover.status(),
            },
            "config": {
                "max_width": self.cfg.default_max_width,
                "format": self.cfg.default_format,
                "jpeg_quality": self.cfg.default_jpeg_quality,
                "settle_ms": self.cfg.default_settle_ms,
                "draw_grid": self.cfg.draw_grid_default,
                "preserve_clipboard": self.cfg.preserve_clipboard,
                "resume_idle_secs": self.cfg.resume_idle_secs,
            },
            "fixed_actions": fixed_actions,
        }


# ---------------------------------------------------------------------------
# Lean MCP Tool Schemas (Token-Optimized)
# ---------------------------------------------------------------------------
TOOLS_SCHEMA = [
    {
        "name": "desktop_screenshot",
        "description": (
            "Capture a single monitor, focused/target window, or zoomed region. Preserves real aspect ratio, "
            "draws 0..1000 rulers + red cursor crosshair, and returns the image directly (no extra view_file needed). "
            "All subsequent 0..1000 clicks map automatically to this captured viewport."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "enum": ["monitor", "window", "region"], "default": "monitor"},
                "monitor": {"type": "string", "description": "'auto', 'primary', 'external', 'internal', 'cursor', index ('1','2'), or name ('eDP-1','HDMI-A-1')."},
                "window_target": {"type": "string", "description": "Window title/app substring when scope='window' (omit for active window)."},
                "region": {
                    "type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4,
                    "description": "Zoom box [x1, y1, x2, y2] in 0..1000 of current viewport.",
                },
                "max_width": {"type": "integer", "description": "Max image width in px (default 1024; aspect ratio preserved)."},
                "format": {"type": "string", "enum": ["jpeg", "png"], "default": "jpeg"},
                "draw_overlay": {"type": "boolean", "default": True},
                "draw_grid": {"type": "boolean", "default": True, "description": "Subtle 100-unit translucent gridlines for fast/low-effort precision."},
                "force": {"type": "boolean", "default": True, "description": "Set false to skip re-sending unchanged frames."},
            },
        },
    },
    {
        "name": "desktop_inspect",
        "description": (
            "Read the Linux AT-SPI 2 accessibility tree of the active or target app (0 vision tokens). "
            "Returns interactive elements with ids, text, actions, and exact 0..1000 coordinates."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "app": {"type": "string", "description": "App or window title substring (omit for active app)."},
                "query": {"type": "string", "description": "Case-insensitive filter (use 'a|b' for OR)."},
                "interactive_only": {"type": "boolean", "default": True},
                "max_elements": {"type": "integer", "default": 80},
            },
        },
    },
    {
        "name": "desktop_act_element",
        "description": (
            "Act on an element_id from desktop_inspect via AT-SPI in the background (without moving the physical mouse). "
            "If unsupported by the app, returns fallback_center for desktop_click."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "element_id": {"type": "string", "description": "ID returned by desktop_inspect (e.g. 's1:5')."},
                "action": {"type": "string", "enum": ["click", "set_value", "focus"], "default": "click"},
                "text": {"type": "string", "description": "Text value when action='set_value'."},
                "return_screenshot": {"type": "boolean", "default": False},
            },
            "required": ["element_id"],
        },
    },
    {
        "name": "desktop_click",
        "description": "Click at (x, y) in 0..1000 coords of the current viewport. Returns deduplicated validation screenshot.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "number"},
                "y": {"type": "number"},
                "button": {"type": "string", "enum": ["left", "right", "middle"], "default": "left"},
                "count": {"type": "integer", "default": 1},
                "coord_mode": {"type": "string", "enum": ["normalized", "image", "logical"], "default": "normalized"},
                "settle_ms": {"type": "integer"},
                "return_screenshot": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "desktop_move",
        "description": "Move cursor to (x, y) in 0..1000 coords without clicking.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "number"},
                "y": {"type": "number"},
                "coord_mode": {"type": "string", "enum": ["normalized", "image", "logical"], "default": "normalized"},
                "settle_ms": {"type": "integer", "default": 180},
                "return_screenshot": {"type": "boolean", "default": True},
            },
            "required": ["x", "y"],
        },
    },
    {
        "name": "desktop_drag",
        "description": "Smooth ESC-interruptible drag from (start_x, start_y) to (end_x, end_y) in 0..1000 coords.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "start_x": {"type": "number"},
                "start_y": {"type": "number"},
                "end_x": {"type": "number"},
                "end_y": {"type": "number"},
                "button": {"type": "string", "enum": ["left", "right", "middle"], "default": "left"},
                "coord_mode": {"type": "string", "enum": ["normalized", "image", "logical"], "default": "normalized"},
                "settle_ms": {"type": "integer"},
                "return_screenshot": {"type": "boolean", "default": True},
            },
            "required": ["start_x", "start_y", "end_x", "end_y"],
        },
    },
    {
        "name": "desktop_scroll",
        "description": "Scroll wheel vertically (dy: negative=down, positive=up) or horizontally (dx) at optional (x, y).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "dy": {"type": "integer", "default": -3},
                "dx": {"type": "integer", "default": 0},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "coord_mode": {"type": "string", "enum": ["normalized", "image", "logical"], "default": "normalized"},
                "settle_ms": {"type": "integer", "default": 300},
                "return_screenshot": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "desktop_type",
        "description": "Type UTF-8 text via fast clipboard paste (preserves previous clipboard; Ctrl+Shift+V in terminals). Pass optional (x, y) to click the field and type in ONE call.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "x": {"type": "number", "description": "Optional X (0..1000) to click the field before typing."},
                "y": {"type": "number", "description": "Optional Y (0..1000) to click the field before typing."},
                "coord_mode": {"type": "string", "enum": ["normalized", "image", "logical"], "default": "normalized"},
                "submit": {"type": "boolean", "default": False},
                "clear_first": {"type": "boolean", "default": False},
                "settle_ms": {"type": "integer"},
                "return_screenshot": {"type": "boolean", "default": True},
            },
            "required": ["text"],
        },
    },
    {
        "name": "desktop_key",
        "description": "Press key or hotkey combo (e.g. 'enter', 'esc', 'tab', 'ctrl+s', 'alt+f4', 'super'). Blocks dangerous combos by default.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "key": {"type": "string"},
                "repeat": {"type": "integer", "default": 1},
                "settle_ms": {"type": "integer"},
                "return_screenshot": {"type": "boolean", "default": True},
            },
            "required": ["key"],
        },
    },
    {
        "name": "desktop_wait",
        "description": "ESC-interruptible wait (up to 30s) followed by a deduplicated screenshot.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "seconds": {"type": "number", "default": 1.0},
                "return_screenshot": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "desktop_windows",
        "description": "Manage windows & monitors across KDE Wayland, X11, Windows, and macOS.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "list_monitors", "focus", "close", "maximize", "minimize", "restore", "move_resize", "launch"],
                    "default": "list",
                },
                "target": {"type": "string"},
                "command": {"type": "string"},
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "w": {"type": "integer"},
                "h": {"type": "integer"},
                "settle_ms": {"type": "integer", "default": 400},
                "return_screenshot": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "desktop_clipboard",
        "description": "Read or write UTF-8 text on the system clipboard.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["read", "write"], "default": "read"},
                "text": {"type": "string"},
            },
        },
    },
    {
        "name": "desktop_batch",
        "description": "Pre-flight validated atomic sequence of up to 15 GUI actions with one final deduplicated screenshot.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "steps": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "Each item: {'tool': 'desktop_click'|'desktop_type'|'desktop_key'|..., 'args': {...}}",
                },
                "settle_ms": {"type": "integer"},
            },
            "required": ["steps"],
        },
    },
    {
        "name": "desktop_hud",
        "description": "Control the live glowing monitor HUD (blue=active, amber=human pause 15s, red=ESC abort, green=done). Call action='done' when finishing a task to flash green and release the screen cleanly.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["start", "done", "hide", "status"], "default": "status"},
                "monitor": {"type": "string", "description": "Optional monitor name to anchor the glowing border."},
                "app": {"type": "string", "description": "Optional app label shown on the top status pill."},
            },
        },
    },
    {
        "name": "desktop_doctor",
        "description": "Diagnose OS, monitors, /dev/uinput, KWin DBus, AT-SPI 2, hardware ESC, human takeover watcher, HUD, and optionally fix /dev/uinput.",
        "inputSchema": {
            "type": "object",
            "properties": {"fix": {"type": "boolean", "default": False}},
        },
    },
]


def dispatch_tool(
    ctrl: DesktopController, name: str, args: Dict[str, Any]
) -> Tuple[Dict[str, Any], Optional[Tuple[str, str]]]:
    if name == "desktop_screenshot":
        return ctrl.take_screenshot(
            scope=args.get("scope", "monitor"),
            monitor=args.get("monitor"),
            window_target=args.get("window_target", ""),
            region=args.get("region"),
            max_width=args.get("max_width"),
            image_format=args.get("format"),
            jpeg_quality=args.get("jpeg_quality"),
            draw_overlay=bool(args.get("draw_overlay", True)),
            draw_grid=args.get("draw_grid"),
            dedup=not bool(args.get("force", True)),
            force=bool(args.get("force", True)),
        )
    if name == "desktop_inspect":
        vp = ctrl.ensure_viewport()
        out = ctrl.atspi.inspect(
            viewport=vp,
            app_filter=args.get("app", ""),
            query=args.get("query", ""),
            interactive_only=bool(args.get("interactive_only", True)),
            max_elements=int(args.get("max_elements", 80)),
        )
        return out, None
    if name == "desktop_act_element":
        ctrl.takeover.consume_abort_if_any()
        out = ctrl.atspi.act_element(
            element_id=str(args["element_id"]),
            action=str(args.get("action", "click")),
            text=str(args.get("text", "")),
        )
        img_pair = None
        if bool(args.get("return_screenshot", False)) and out.get("ok"):
            vmeta, img_pair = ctrl.take_screenshot(dedup=True, force=False)
            out["val"] = vmeta
        return out, img_pair
    if name == "desktop_click":
        return ctrl.click(
            x=args.get("x"),
            y=args.get("y"),
            button=args.get("button", "left"),
            count=int(args.get("count", 1)),
            coord_mode=args.get("coord_mode", "normalized"),
            settle_ms=args.get("settle_ms"),
            return_screenshot=bool(args.get("return_screenshot", True)),
        )
    if name == "desktop_move":
        return ctrl.move(
            x=float(args["x"]),
            y=float(args["y"]),
            coord_mode=args.get("coord_mode", "normalized"),
            settle_ms=int(args.get("settle_ms", 180)),
            return_screenshot=bool(args.get("return_screenshot", True)),
        )
    if name == "desktop_drag":
        return ctrl.drag(
            start_x=float(args["start_x"]),
            start_y=float(args["start_y"]),
            end_x=float(args["end_x"]),
            end_y=float(args["end_y"]),
            button=args.get("button", "left"),
            coord_mode=args.get("coord_mode", "normalized"),
            settle_ms=args.get("settle_ms"),
            return_screenshot=bool(args.get("return_screenshot", True)),
        )
    if name == "desktop_scroll":
        return ctrl.scroll(
            dy=int(args.get("dy", -3)),
            dx=int(args.get("dx", 0)),
            x=args.get("x"),
            y=args.get("y"),
            coord_mode=args.get("coord_mode", "normalized"),
            settle_ms=int(args.get("settle_ms", 300)),
            return_screenshot=bool(args.get("return_screenshot", True)),
        )
    if name == "desktop_type":
        return ctrl.type_text(
            text=str(args["text"]),
            x=args.get("x"),
            y=args.get("y"),
            coord_mode=args.get("coord_mode", "normalized"),
            submit=bool(args.get("submit", False)),
            clear_first=bool(args.get("clear_first", False)),
            settle_ms=args.get("settle_ms"),
            return_screenshot=bool(args.get("return_screenshot", True)),
        )
    if name == "desktop_key":
        return ctrl.press_key(
            key=str(args["key"]),
            repeat=int(args.get("repeat", 1)),
            settle_ms=args.get("settle_ms"),
            return_screenshot=bool(args.get("return_screenshot", True)),
        )
    if name == "desktop_wait":
        return ctrl.wait(
            seconds=float(args.get("seconds", 1.0)),
            return_screenshot=bool(args.get("return_screenshot", True)),
        )
    if name == "desktop_windows":
        return ctrl.manage_windows(
            action=args.get("action", "list"),
            target=args.get("target", ""),
            command=args.get("command", ""),
            x=args.get("x"),
            y=args.get("y"),
            w=args.get("w"),
            h=args.get("h"),
            settle_ms=int(args.get("settle_ms", 400)),
            return_screenshot=bool(args.get("return_screenshot", True)),
        )
    if name == "desktop_clipboard":
        act = str(args.get("action", "read")).strip().lower()
        if act == "write":
            txt = str(args.get("text", ""))
            ctrl.safety.validate_text(txt)
            ok = ctrl.set_clipboard(txt)
            return {"ok": ok, "action": "write", "len": len(txt)}, None
        txt = ctrl.get_clipboard()
        return {"ok": txt is not None, "action": "read", "text": txt or ""}, None
    if name == "desktop_batch":
        return ctrl.run_batch(steps=args.get("steps", []), settle_ms=args.get("settle_ms"))
    if name == "desktop_hud":
        act = str(args.get("action", "status")).strip().lower()
        mon = str(args.get("monitor", "") or ctrl.ensure_viewport().monitor_name)
        app_lbl = str(args.get("app", "") or "")
        if act == "start":
            ctrl.takeover.arm(monitor=mon, app=app_lbl)
        elif act == "done":
            ctrl.takeover.disarm(show_done=True)
        elif act == "hide":
            ctrl.takeover.disarm(show_done=False)
        return {"ok": True, "hud": ctrl.hud.status(), "takeover": ctrl.takeover.status()}, None
    if name == "desktop_doctor":
        return ctrl.doctor(fix=bool(args.get("fix", False))), None
    raise ValueError(f"Unknown tool: {name}")


# ---------------------------------------------------------------------------
# Pure Stdlib JSON-RPC 2.0 MCP Server (Native Image Blocks + Compact JSON)
# ---------------------------------------------------------------------------
def run_mcp_stdio() -> None:
    ctrl = DesktopController()
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue

        method = msg.get("method", "")
        req_id = msg.get("id")
        if req_id is None:
            continue

        try:
            if method == "initialize":
                proto = msg.get("params", {}).get("protocolVersion", "2024-11-05")
                result = {
                    "protocolVersion": proto,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "computer-use", "version": VERSION},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS_SCHEMA}
            elif method == "tools/call":
                params = msg.get("params", {})
                tname = params.get("name", "")
                targs = params.get("arguments", {}) or {}
                try:
                    meta, img_pair = dispatch_tool(ctrl, tname, targs)
                    content: List[Dict[str, Any]] = [
                        {"type": "text", "text": json.dumps(meta, ensure_ascii=False, separators=(",", ":"))}
                    ]
                    if img_pair is not None:
                        b64_data, mime_type = img_pair
                        content.append({"type": "image", "data": b64_data, "mimeType": mime_type})
                    result = {"content": content, "isError": False}
                except HumanPauseResumedError as hpr:
                    # Mandatory fresh screenshot after human pause so the agent re-validates UI!
                    vmeta, fresh_img = ctrl.take_screenshot(dedup=False, force=True)
                    payload = {
                        "ok": False,
                        "status": "resumed_after_user_pause",
                        "paused_seconds": hpr.paused_seconds,
                        "message": str(hpr),
                        "val": vmeta,
                    }
                    content = [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))}]
                    if fresh_img is not None:
                        content.append({"type": "image", "data": fresh_img[0], "mimeType": fresh_img[1]})
                    result = {"content": content, "isError": False}
                except UserAbortedError as uae:
                    payload = {"ok": False, "status": "aborted_by_user", "error": str(uae)}
                    result = {
                        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))}],
                        "isError": True,
                    }
                except UserTookOverError as uto:
                    payload = {"ok": False, "status": "user_took_over", "error": str(uto)}
                    result = {
                        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))}],
                        "isError": True,
                    }
                except Exception as tool_err:
                    result = {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(
                                    {"ok": False, "error": str(tool_err)},
                                    ensure_ascii=False,
                                    separators=(",", ":"),
                                ),
                            }
                        ],
                        "isError": True,
                    }
            else:
                result = {}
            resp: Dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as e:
            resp = {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32603, "message": str(e)}}

        sys.stdout.write(json.dumps(resp, ensure_ascii=False, separators=(",", ":")) + "\n")
        sys.stdout.flush()


def main() -> None:
    if len(sys.argv) >= 2 and sys.argv[1] == "cli":
        ctrl = DesktopController()
        tname = sys.argv[2] if len(sys.argv) >= 3 else "desktop_doctor"
        targs = json.loads(sys.argv[3]) if len(sys.argv) >= 4 else {}
        try:
            meta, _img = dispatch_tool(ctrl, tname, targs)
            print(json.dumps(meta, ensure_ascii=False, indent=2))
        except Exception as e:
            print(
                json.dumps(
                    {"ok": False, "error": str(e), "trace": traceback.format_exc()},
                    ensure_ascii=False,
                    indent=2,
                )
            )
            sys.exit(1)
    else:
        run_mcp_stdio()


if __name__ == "__main__":
    main()

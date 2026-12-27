#!/usr/bin/env python3
"""
Antigravity Computer Use v2.2 — Human Co-Driving & Glowing HUD Client
=====================================================================
Provides:
  1. HudClient: controls the native Wayland/Cross-Platform PyQt6 glowing border overlay.
  2. HumanTakeoverMonitor: kernel-level /dev/input/event* watcher (Linux) that detects
     physical human mouse/touchpad/keyboard activity vs. virtual Antigravity devices:
       - Physical mouse/key during active session -> AMBER pause + live 15s inactivity
         countdown (resets on every human input), followed by mandatory fresh screenshot
         re-validation when idle reaches 0.
       - Physical ESC -> RED permanent abort (NEVER auto-resumes) + desktop notification.
"""

from __future__ import annotations

import atexit
import json
import os
import platform
import select
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional


class UserAbortedError(RuntimeError):
    """Raised on explicit ESC or (0,0) emergency stop — must NEVER auto-resume."""


class HumanPauseResumedError(RuntimeError):
    """Raised when user paused and then went idle for resume_idle_secs -> forces fresh screenshot."""

    def __init__(self, paused_seconds: float):
        self.paused_seconds = round(paused_seconds, 1)
        super().__init__(
            f"User paused automation ({self.paused_seconds}s) and then left input idle. "
            "A fresh screenshot is attached: inspect the updated screen state before continuing."
        )


class UserTookOverError(RuntimeError):
    """Raised when user stays active continuously past max_pause_secs so MCP never times out."""


def send_desktop_notification(title: str, body: str, urgency: str = "normal") -> None:
    if platform.system() == "Linux" and shutil.which("notify-send"):
        try:
            subprocess.Popen(
                ["notify-send", "-a", "g-use", "-u", urgency, "-t", "3500", title, body],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Glowing HUD Subprocess Controller
# ---------------------------------------------------------------------------
class HudClient:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._hud_script = Path(__file__).resolve().parent / "hud_overlay.py"
        self._current_state: str = "hidden"
        self._current_monitor: str = ""
        self._current_app: str = ""
        atexit.register(self.shutdown)

    def _ensure_started(self) -> bool:
        if not self.enabled or not self._hud_script.exists():
            return False
        if self._proc is not None and self._proc.poll() is None:
            return True
        try:
            self._proc = subprocess.Popen(
                [sys.executable, str(self._hud_script)],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
                start_new_session=True,
            )
            return True
        except Exception:
            self._proc = None
            return False

    def _pin_kwin_above(self) -> None:
        if platform.system() != "Linux" or "KDE" not in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
            return
        try:
            import dbus
            import dbus.mainloop.glib

            dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
            bus = dbus.SessionBus()
            scripting = bus.get_object("org.kde.KWin", "/Scripting")
            js_path = f"/tmp/agy_hud_pin_{os.getpid()}.js"
            js = (
                'var wins = workspace.windowList();'
                'for (var i = 0; i < wins.length; i++) {'
                '  var w = wins[i];'
                '  if (String(w.caption || "").indexOf("AntigravityComputerUseHUD") !== -1) {'
                '    w.keepAbove = true; w.skipTaskbar = true; w.skipPager = true; w.skipSwitcher = true;'
                '  }'
                '}'
            )
            with open(js_path, "w", encoding="utf-8") as f:
                f.write(js)
            pname = f"agy_hud_pin_{os.getpid()}"
            try:
                scripting.unloadScript(pname, dbus_interface="org.kde.kwin.Scripting")
            except Exception:
                pass
            sid = scripting.loadScript(js_path, pname, dbus_interface="org.kde.kwin.Scripting", signature="ss")
            bus.get_object("org.kde.KWin", f"/Scripting/Script{sid}").run(dbus_interface="org.kde.kwin.Script")
            try:
                scripting.unloadScript(pname, dbus_interface="org.kde.kwin.Scripting")
                os.remove(js_path)
            except Exception:
                pass
        except Exception:
            pass

    def send(self, payload: Dict[str, Any]) -> bool:
        was_hidden = (self._current_state == "hidden")
        with self._lock:
            if not self._ensure_started():
                return False
            try:
                assert self._proc is not None and self._proc.stdin is not None
                self._proc.stdin.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
                self._proc.stdin.flush()
                if "state" in payload:
                    self._current_state = str(payload["state"])
                elif payload.get("cmd") == "hide":
                    self._current_state = "hidden"
                if payload.get("monitor"):
                    self._current_monitor = str(payload["monitor"])
                if "app" in payload:
                    self._current_app = str(payload["app"] or "")
                should_pin = was_hidden and self._current_state not in ("hidden",)
            except Exception:
                self._proc = None
                return False
        if should_pin:
            threading.Timer(0.18, self._pin_kwin_above).start()
        return True

    def set_active(self, monitor: str = "", app: str = "", idle_hide: float = 25.0) -> None:
        self.send({"cmd": "state", "state": "active", "monitor": monitor or self._current_monitor, "app": app, "idle_hide": idle_hide})

    def set_paused(self, remaining_s: float, monitor: str = "") -> None:
        self.send({"cmd": "state", "state": "paused", "monitor": monitor or self._current_monitor, "countdown": remaining_s})

    def set_aborted(self, monitor: str = "", reason: str = "Stopped by user (ESC)  ·  Control returned") -> None:
        self.send({"cmd": "state", "state": "aborted", "monitor": monitor or self._current_monitor, "text": reason, "duration": 2.6})

    def set_done(self, monitor: str = "") -> None:
        self.send({"cmd": "state", "state": "done", "monitor": monitor or self._current_monitor, "duration": 1.4})

    def update_cursor(self, x: float, y: float, ripple: bool = False, snap: bool = False) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self.send({"cmd": "cursor", "x": round(x, 1), "y": round(y, 1), "ripple": ripple, "snap": snap})

    def hide(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self.send({"cmd": "hide"})

    def status(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "running": self._proc is not None and self._proc.poll() is None,
            "state": self._current_state,
            "monitor": self._current_monitor,
            "app": self._current_app,
        }

    def shutdown(self) -> None:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                try:
                    if self._proc.stdin:
                        self._proc.stdin.write('{"cmd":"quit"}\n')
                        self._proc.stdin.flush()
                    self._proc.wait(timeout=1.0)
                except Exception:
                    try:
                        self._proc.terminate()
                    except Exception:
                        pass
            self._proc = None


# ---------------------------------------------------------------------------
# Kernel-Level Physical Human Takeover Watcher (Linux evdev)
# ---------------------------------------------------------------------------
class HumanTakeoverMonitor:
    """
    Watches ONLY real physical keyboards/mice/touchpads on Linux (/dev/input/event*),
    completely ignoring Antigravity's own virtual /dev/uinput devices.
    """

    def __init__(
        self,
        hud: HudClient,
        resume_idle_secs: float = 15.0,
        max_pause_secs: float = 60.0,
        esc_enabled: bool = True,
        pause_on_human_input: bool = True,
    ):
        self.hud = hud
        self.resume_idle_secs = max(3.0, min(120.0, float(resume_idle_secs)))
        self.max_pause_secs = max(self.resume_idle_secs + 5.0, min(180.0, float(max_pause_secs)))
        self.esc_enabled = esc_enabled
        self.pause_on_human_input = pause_on_human_input

        self._lock = threading.Lock()
        self._session_armed: bool = False
        self._session_monitor: str = ""
        self._session_app: str = ""
        self._armed_until: float = 0.0

        self._aborted: bool = False
        self._paused: bool = False
        self._pause_started_ts: float = 0.0
        self._last_human_ts: float = 0.0
        self._mouse_accum: int = 0
        self._last_rel_ts: float = 0.0

        self._stop_evt = threading.Event()
        self._available = False
        self._device_count = 0
        self._thread: Optional[threading.Thread] = None

        if platform.system() == "Linux":
            self._start_watcher()

    @property
    def is_available(self) -> bool:
        return self._available

    @property
    def device_count(self) -> int:
        return self._device_count

    def arm(self, monitor: str = "", app: str = "", window_secs: float = 25.0) -> None:
        now = time.monotonic()
        with self._lock:
            self._session_armed = True
            if monitor:
                self._session_monitor = monitor
            if app:
                self._session_app = app
            self._armed_until = now + window_secs
            paused = self._paused
            aborted = self._aborted
        if not paused and not aborted:
            self.hud.set_active(monitor=self._session_monitor, app=self._session_app, idle_hide=window_secs)

    def disarm(self, show_done: bool = False) -> None:
        with self._lock:
            self._session_armed = False
            self._paused = False
            self._aborted = False
            mon = self._session_monitor
        if show_done:
            self.hud.set_done(monitor=mon)
        else:
            self.hud.hide()

    def trigger_abort(self, reason: str = "Stopped by user (ESC)  ·  Control returned") -> None:
        with self._lock:
            self._aborted = True
            self._paused = False
            self._session_armed = False
            mon = self._session_monitor
        self.hud.set_aborted(monitor=mon, reason=reason)
        send_desktop_notification("g-use Stopped", reason, urgency="critical")

    def consume_abort_if_any(self) -> None:
        with self._lock:
            aborted = self._aborted
            if aborted:
                self._aborted = False
                self._paused = False
                self._session_armed = False
        if aborted:
            raise UserAbortedError(
                "ESC KILL-SWITCH TRIGGERED: Automation was stopped by the user. "
                "Do not auto-resume; ask the user before taking further desktop actions."
            )

    def check_and_wait_if_paused(self) -> None:
        self.consume_abort_if_any()
        with self._lock:
            if not self._paused:
                return
            pause_start = self._pause_started_ts
            mon = self._session_monitor

        while True:
            self.consume_abort_if_any()
            now = time.monotonic()
            with self._lock:
                if not self._paused:
                    return
                idle_for = now - self._last_human_ts
                total_paused = now - pause_start
                remaining = self.resume_idle_secs - idle_for

            if remaining <= 0:
                with self._lock:
                    self._paused = False
                    self._session_armed = True
                    self._armed_until = time.monotonic() + 25.0
                self.hud.set_active(monitor=mon, app=self._session_app)
                raise HumanPauseResumedError(total_paused)

            if total_paused >= self.max_pause_secs:
                with self._lock:
                    self._paused = False
                    self._session_armed = False
                self.hud.hide()
                send_desktop_notification(
                    "g-use Standing By",
                    "You kept desktop control. Message the agent when you want to resume.",
                )
                raise UserTookOverError(
                    f"User maintained desktop control for {int(total_paused)}s. "
                    "Task yielded cleanly; ask the user when they want to resume."
                )

            self.hud.set_paused(remaining_s=remaining, monitor=mon)
            time.sleep(0.35)

    def status(self) -> Dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            rem = max(0.0, self.resume_idle_secs - (now - self._last_human_ts)) if self._paused else 0.0
            return {
                "evdev_watcher": self._available,
                "physical_devices": self._device_count,
                "armed": self._session_armed,
                "paused": self._paused,
                "aborted": self._aborted,
                "resume_idle_secs": self.resume_idle_secs,
                "pause_remaining_secs": round(rem, 1),
            }

    def _discover_physical_devices(self) -> List[Any]:
        devices: List[Any] = []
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
                    caps = dev.capabilities()
                    key_caps = caps.get(e.EV_KEY, [])
                    rel_caps = caps.get(e.EV_REL, [])
                    abs_caps = caps.get(e.EV_ABS, [])
                    is_kbd = e.KEY_ESC in key_caps
                    is_mouse = (e.REL_X in rel_caps) or (e.BTN_LEFT in key_caps)
                    is_touchpad = (e.BTN_TOOL_FINGER in key_caps) or (e.ABS_MT_POSITION_X in abs_caps)
                    if is_kbd or is_mouse or is_touchpad:
                        devices.append(dev)
                    else:
                        dev.close()
                except Exception:
                    pass
        except Exception:
            pass
        return devices

    def _start_watcher(self) -> None:
        devs = self._discover_physical_devices()
        if not devs:
            return
        self._available = True
        self._device_count = len(devs)
        self._thread = threading.Thread(target=self._watch_loop, args=(devs,), daemon=True)
        self._thread.start()

    def _watch_loop(self, devices: List[Any]) -> None:
        from evdev import ecodes as e

        last_hud_push = 0.0
        try:
            while not self._stop_evt.is_set():
                rlist, _, _ = select.select(devices, [], [], 0.35)
                now = time.monotonic()

                with self._lock:
                    if self._session_armed and not self._paused and now > self._armed_until:
                        self._session_armed = False

                for dev in rlist:
                    try:
                        for ev in dev.read():
                            self._handle_ev(ev, e, now)
                    except OSError:
                        pass

                with self._lock:
                    if self._paused and (now - last_hud_push) >= 0.45:
                        rem = self.resume_idle_secs - (now - self._last_human_ts)
                        mon = self._session_monitor
                        self.hud.set_paused(remaining_s=max(0.0, rem), monitor=mon)
                        last_hud_push = now
        finally:
            for d in devices:
                try:
                    d.close()
                except Exception:
                    pass

    def _handle_ev(self, ev: Any, e: Any, now: float) -> None:
        if self.esc_enabled and ev.type == e.EV_KEY and ev.code == e.KEY_ESC and ev.value == 1:
            with self._lock:
                should_abort = self._session_armed or self._paused
            if should_abort:
                self.trigger_abort("Stopped by user (ESC)  ·  Control returned")
            return

        if not self.pause_on_human_input:
            return

        human_event = False
        if ev.type == e.EV_KEY and ev.value == 1:
            human_event = True
        elif ev.type == e.EV_REL and ev.code in (e.REL_X, e.REL_Y, e.REL_WHEEL):
            if (now - self._last_rel_ts) > 0.4:
                self._mouse_accum = 0
            self._last_rel_ts = now
            self._mouse_accum += abs(int(ev.value))
            if self._mouse_accum >= 14 or ev.code == e.REL_WHEEL:
                human_event = True
                self._mouse_accum = 0

        if not human_event:
            return

        trigger_notify = False
        mon = ""
        with self._lock:
            if not self._session_armed and not self._paused:
                return
            self._last_human_ts = now
            mon = self._session_monitor
            if not self._paused:
                self._paused = True
                self._pause_started_ts = now
                trigger_notify = True

        if trigger_notify:
            self.hud.set_paused(remaining_s=self.resume_idle_secs, monitor=mon)
            send_desktop_notification(
                "g-use Paused",
                f"You took control. Resuming after {int(self.resume_idle_secs)}s of inactivity (press ESC to cancel).",
                urgency="low",
            )

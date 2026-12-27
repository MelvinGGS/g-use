#!/usr/bin/env python3
"""
Antigravity Computer Use v2.1 — Live Glowing HUD Overlay (PyQt6 Native Wayland / X11 / Win / Mac)
=================================================================================================
Click-through, focus-free glowing monitor border + status pill controlled via stdin JSON lines.

States:
  - active  (Blue):   AI is driving the active monitor
  - paused  (Amber):  Human moved mouse/keyboard — live countdown before auto-resume + re-check
  - aborted (Red):    Human pressed ESC or (0,0) failsafe — permanent stop (auto-hides after 2.6s)
  - done    (Green):  Task completed — brief 1.3s fade-out then hides
  - hidden:           Overlay hidden
"""

from __future__ import annotations

import json
import math
import os
import sys
import threading
import time
from typing import Any, Dict, Optional

# Allow system PyQt6 when invoked from isolated environments on Linux
for _p in ("/usr/lib/python3/dist-packages", "/usr/local/lib/python3/dist-packages"):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.append(_p)

from PyQt6.QtCore import QObject, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QApplication, QWidget


PALETTES = {
    "active": {
        "border": (59, 130, 246),     # Electric blue (#3B82F6)
        "accent": (56, 189, 248),     # Cyan-blue (#38BDF8)
        "dot": (56, 189, 248),
        "default_text": "g-use active  ·  Move mouse to pause  ·  ESC to stop",
    },
    "paused": {
        "border": (245, 158, 11),     # Warm amber (#F59E0B)
        "accent": (251, 191, 36),     # Bright amber (#FBBF24)
        "dot": (251, 191, 36),
        "default_text": "Paused by user  ·  ESC to cancel",
    },
    "aborted": {
        "border": (239, 68, 68),      # Vivid red (#EF4444)
        "accent": (248, 113, 113),    # Light red (#F87171)
        "dot": (248, 113, 113),
        "default_text": "Stopped by user (ESC)  ·  Control returned",
    },
    "done": {
        "border": (16, 185, 129),     # Emerald green (#10B981)
        "accent": (52, 211, 153),     # Mint (#34D399)
        "dot": (52, 211, 153),
        "default_text": "Task complete  ·  Desktop ready",
    },
}


class CommandBridge(QObject):
    command_received = pyqtSignal(dict)
    eof_received = pyqtSignal()


class HudOverlayWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("AntigravityComputerUseHUD")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.ToolTip
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self.state: str = "hidden"
        self.target_monitor: str = ""
        self.pill_text: str = ""
        self.phase: float = 0.0
        self.last_update_ts: float = time.monotonic()
        self.auto_hide_at: Optional[float] = None
        self.active_idle_timeout_s: float = 25.0

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(33)  # ~30 FPS lightweight breathing pulse
        self._anim_timer.timeout.connect(self._on_tick)

        self._pin_to_monitor("")

    def _find_screen(self, monitor_name: str):
        screens = QGuiApplication.screens()
        if not screens:
            return QGuiApplication.primaryScreen()
        if monitor_name:
            low = monitor_name.strip().lower()
            for scr in screens:
                if scr.name().lower() == low or low in scr.name().lower():
                    return scr
        return QGuiApplication.primaryScreen() or screens[0]

    def _pin_to_monitor(self, monitor_name: str) -> None:
        scr = self._find_screen(monitor_name)
        if scr is None:
            return
        self.target_monitor = scr.name()
        g = scr.geometry()
        if self.windowHandle() is not None:
            self.windowHandle().setScreen(scr)
        self.setGeometry(g)

    def apply_command(self, msg: Dict[str, Any]) -> None:
        cmd = str(msg.get("cmd", "state")).lower()
        if cmd == "quit":
            self._anim_timer.stop()
            self.hide()
            QApplication.quit()
            return

        if cmd == "hide":
            self.state = "hidden"
            self.auto_hide_at = None
            self._anim_timer.stop()
            self.hide()
            return

        new_state = str(msg.get("state", "active")).lower()
        if new_state == "hidden":
            self.state = "hidden"
            self.auto_hide_at = None
            self._anim_timer.stop()
            self.hide()
            return

        if new_state not in PALETTES:
            new_state = "active"

        mon = str(msg.get("monitor", "") or "")
        if mon and mon != self.target_monitor:
            self._pin_to_monitor(mon)
        elif not self.isVisible():
            self._pin_to_monitor(mon or self.target_monitor)

        self.state = new_state
        self.last_update_ts = time.monotonic()

        custom_text = str(msg.get("text", "") or "").strip()
        app_title = str(msg.get("app", "") or "").strip()
        countdown = msg.get("countdown")

        if custom_text:
            self.pill_text = custom_text
        elif new_state == "paused" and countdown is not None:
            secs = max(0, int(math.ceil(float(countdown))))
            self.pill_text = f"Paused by user  ·  Resuming in {secs}s  ·  ESC to cancel"
        elif new_state == "active" and app_title:
            self.pill_text = f"g-use active  ·  {app_title[:36]}  ·  Move mouse: pause  ·  ESC: stop"
        else:
            self.pill_text = PALETTES[new_state]["default_text"]

        if new_state == "aborted":
            self.auto_hide_at = time.monotonic() + float(msg.get("duration", 2.6))
        elif new_state == "done":
            self.auto_hide_at = time.monotonic() + float(msg.get("duration", 1.4))
        elif new_state == "active":
            self.active_idle_timeout_s = float(msg.get("idle_hide", 25.0))
            self.auto_hide_at = None
        else:
            self.auto_hide_at = None

        if not self.isVisible():
            self.show()
            if self.windowHandle() is not None:
                scr = self._find_screen(mon or self.target_monitor)
                if scr is not None:
                    self.windowHandle().setScreen(scr)
                    self.setGeometry(scr.geometry())
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()

    def _on_tick(self) -> None:
        now = time.monotonic()
        if self.auto_hide_at is not None and now >= self.auto_hide_at:
            self.state = "hidden"
            self.auto_hide_at = None
            self._anim_timer.stop()
            self.hide()
            return
        if self.state == "active" and (now - self.last_update_ts) > self.active_idle_timeout_s:
            self.state = "hidden"
            self._anim_timer.stop()
            self.hide()
            return

        speed = 0.24 if self.state == "aborted" else (0.14 if self.state == "paused" else 0.08)
        self.phase = (self.phase + speed) % (2.0 * math.pi)
        self.update()

    def paintEvent(self, _event) -> None:
        if self.state not in PALETTES:
            return
        pal = PALETTES[self.state]
        br, bg, bb = pal["border"]
        ar, ag, ab = pal["accent"]
        dr, dg, db = pal["dot"]

        pulse = 0.72 + 0.28 * math.sin(self.phase)

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect()
        w, h = rect.width(), rect.height()

        # Layered soft neon glow border around the active monitor edges
        layers = [
            (14, int(28 * pulse)),
            (9, int(62 * pulse)),
            (5, int(135 * pulse)),
            (2.5, int(235 * pulse)),
        ]
        for pen_w, alpha in layers:
            pen = QPen(QColor(br, bg, bb, max(0, min(255, alpha))), pen_w)
            pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
            p.setPen(pen)
            inset = pen_w / 2.0
            p.drawRect(QRectF(inset, inset, w - pen_w, h - pen_w))

        # Top-center sleek floating status pill
        font = QFont("Sans Serif", 9)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        fm = QFontMetrics(font)
        text = self.pill_text or pal["default_text"]
        text_w = fm.horizontalAdvance(text)
        pill_h = 28
        pill_w = min(w - 40, text_w + 44)
        pill_x = (w - pill_w) / 2.0
        pill_y = 10.0

        pill_rect = QRectF(pill_x, pill_y, pill_w, pill_h)
        path = QPainterPath()
        path.addRoundedRect(pill_rect, pill_h / 2.0, pill_h / 2.0)

        # Dark frosted pill fill
        p.fillPath(path, QColor(15, 23, 42, 224))
        # Glowing colored rim
        p.setPen(QPen(QColor(ar, ag, ab, int(210 * pulse)), 1.6))
        p.drawPath(path)

        # Pulsing status indicator dot
        dot_r = 4.5
        dot_cx = pill_x + 16.0
        dot_cy = pill_y + pill_h / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(dr, dg, db, int(90 * pulse)))
        p.drawEllipse(QRectF(dot_cx - dot_r * 1.7, dot_cy - dot_r * 1.7, dot_r * 3.4, dot_r * 3.4))
        p.setBrush(QColor(dr, dg, db, 255))
        p.drawEllipse(QRectF(dot_cx - dot_r, dot_cy - dot_r, dot_r * 2.0, dot_r * 2.0))

        # Pill text
        p.setPen(QColor(248, 250, 252, 245))
        text_rect = QRectF(pill_x + 28.0, pill_y, pill_w - 38.0, pill_h)
        p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        p.end()


def _stdin_reader(bridge: CommandBridge) -> None:
    try:
        for raw in sys.stdin:
            line = raw.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
                if isinstance(msg, dict):
                    bridge.command_received.emit(msg)
            except Exception:
                continue
    finally:
        bridge.eof_received.emit()


def main() -> None:
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    hud = HudOverlayWindow()
    bridge = CommandBridge()
    bridge.command_received.connect(hud.apply_command)
    bridge.eof_received.connect(app.quit)

    t = threading.Thread(target=_stdin_reader, args=(bridge,), daemon=True)
    t.start()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
g-use — Live Ambient Glowing HUD Overlay (PyQt6 Native Wayland / X11 / Win / Mac)
=================================================================================
Click-through, focus-free ambient monitor edge gradient + radial cursor halo +
click ripples + status pill controlled via stdin JSON lines.

States:
  - active  (Blue):   AI is driving the active monitor
  - paused  (Amber):  Human moved mouse/keyboard — live countdown before auto-resume + re-check
  - aborted (Red):    Human pressed ESC or (0,0) failsafe — permanent stop (auto-hides after 2.6s)
  - done    (Green):  Task completed — brief 1.4s fade-out then hides
  - hidden:           Overlay hidden
"""

from __future__ import annotations

import json
import math
import os
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

# Allow system PyQt6 when invoked from isolated environments on Linux
for _p in ("/usr/lib/python3/dist-packages", "/usr/local/lib/python3/dist-packages"):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.append(_p)

from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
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
            | Qt.WindowType.Tool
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

        # Smooth cursor ambient halo tracking (normalized 0..1000 on active monitor)
        self.has_cursor: bool = False
        self.cur_x: float = 500.0
        self.cur_y: float = 500.0
        self.target_cur_x: float = 500.0
        self.target_cur_y: float = 500.0
        # Click ripples: list of (px_x, px_y, start_ts)
        self.ripples: List[Tuple[float, float, float]] = []

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(25)  # ~40 FPS silky glide & breathing glow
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

    def _pin_to_monitor(self, monitor_name: str, avail_only: bool = False) -> None:
        scr = self._find_screen(monitor_name)
        if scr is None:
            return
        changed = (scr.name() != self.target_monitor)
        self.target_monitor = scr.name()
        g = scr.availableGeometry() if avail_only else scr.geometry()
        if changed and self.isVisible():
            self.hide()
        self.winId()
        if self.windowHandle() is not None:
            self.windowHandle().setScreen(scr)
        self.setGeometry(g)

    def _update_cursor_from_msg(self, msg: Dict[str, Any]) -> None:
        if "x" in msg and "y" in msg and msg["x"] is not None and msg["y"] is not None:
            nx = max(0.0, min(1000.0, float(msg["x"])))
            ny = max(0.0, min(1000.0, float(msg["y"])))
            if not self.has_cursor or bool(msg.get("snap", False)):
                self.cur_x, self.cur_y = nx, ny
            self.target_cur_x, self.target_cur_y = nx, ny
            self.has_cursor = True
            if bool(msg.get("ripple", False)):
                px = (nx / 1000.0) * max(1, self.width())
                py = (ny / 1000.0) * max(1, self.height())
                self.ripples.append((px, py, time.monotonic()))
                if len(self.ripples) > 6:
                    self.ripples = self.ripples[-6:]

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
            self.has_cursor = False
            self.ripples.clear()
            self._anim_timer.stop()
            self.hide()
            return

        if cmd == "cursor":
            self._update_cursor_from_msg(msg)
            self.last_update_ts = time.monotonic()
            if self.isVisible():
                self.update()
            return

        new_state = str(msg.get("state", "active")).lower()
        if new_state == "hidden":
            self.state = "hidden"
            self.auto_hide_at = None
            self.has_cursor = False
            self.ripples.clear()
            self._anim_timer.stop()
            self.hide()
            return

        if new_state not in PALETTES:
            new_state = "active"

        mon = str(msg.get("monitor", "") or "")
        avail_only = bool(msg.get("avail", False))
        if mon and mon != self.target_monitor:
            self._pin_to_monitor(mon, avail_only=avail_only)
        elif not self.isVisible() or avail_only:
            self._pin_to_monitor(mon or self.target_monitor, avail_only=avail_only)

        self.state = new_state
        self.last_update_ts = time.monotonic()
        self._update_cursor_from_msg(msg)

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
            scr = self._find_screen(mon or self.target_monitor)
            self.winId()
            if scr is not None and self.windowHandle() is not None:
                self.windowHandle().setScreen(scr)
                self.setGeometry(scr.availableGeometry() if avail_only else scr.geometry())
            if avail_only:
                self.show()
            else:
                self.showFullScreen()
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()

    def _on_tick(self) -> None:
        now = time.monotonic()
        if self.auto_hide_at is not None and now >= self.auto_hide_at:
            self.state = "hidden"
            self.auto_hide_at = None
            self.has_cursor = False
            self.ripples.clear()
            self._anim_timer.stop()
            self.hide()
            return
        if self.state == "active" and (now - self.last_update_ts) > self.active_idle_timeout_s:
            self.state = "hidden"
            self.has_cursor = False
            self.ripples.clear()
            self._anim_timer.stop()
            self.hide()
            return

        # Smooth exponential glide for cursor aura
        if self.has_cursor:
            self.cur_x += (self.target_cur_x - self.cur_x) * 0.42
            self.cur_y += (self.target_cur_y - self.cur_y) * 0.42

        # Expire old click ripples (>0.42s)
        if self.ripples:
            self.ripples = [(rx, ry, ts) for (rx, ry, ts) in self.ripples if (now - ts) < 0.42]

        speed = 0.22 if self.state == "aborted" else (0.12 if self.state == "paused" else 0.065)
        self.phase = (self.phase + speed) % (2.0 * math.pi)
        self.update()

    def _paint_inward_edge_aura(self, p: QPainter, w: float, h: float, r: int, g: int, b: int, pulse: float) -> None:
        """Draws a crisp 1.5px luminous outer rim with a smooth inward-fading gradient aura on all 4 edges."""
        depth = 30.0
        a0 = int(120 * pulse)
        a1 = int(46 * pulse)
        a2 = int(12 * pulse)

        def make_grad(x1: float, y1: float, x2: float, y2: float) -> QLinearGradient:
            gr = QLinearGradient(x1, y1, x2, y2)
            gr.setColorAt(0.00, QColor(r, g, b, a0))
            gr.setColorAt(0.28, QColor(r, g, b, a1))
            gr.setColorAt(0.65, QColor(r, g, b, a2))
            gr.setColorAt(1.00, QColor(r, g, b, 0))
            return gr

        p.setPen(Qt.PenStyle.NoPen)
        # Top edge fading downward
        p.fillRect(QRectF(0, 0, w, depth), make_grad(0, 0, 0, depth))
        # Bottom edge fading upward
        p.fillRect(QRectF(0, h - depth, w, depth), make_grad(0, h, 0, h - depth))
        # Left edge fading rightward
        p.fillRect(QRectF(0, 0, depth, h), make_grad(0, 0, depth, 0))
        # Right edge fading leftward
        p.fillRect(QRectF(w - depth, 0, depth, h), make_grad(w, 0, w - depth, 0))

        # Subtle crisp 1.5px solid luminous hairline right on the screen perimeter
        rim_pen = QPen(QColor(r, g, b, int(220 * pulse)), 1.6)
        rim_pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        p.setPen(rim_pen)
        p.drawRect(QRectF(0.8, 0.8, w - 1.6, h - 1.6))

    def _paint_cursor_aura(self, p: QPainter, w: float, h: float, r: int, g: int, b: int, ar: int, ag: int, ab: int, pulse: float) -> None:
        """Draws a soft outward-fading radial glow around the live pointer + expanding click ripples."""
        now = time.monotonic()

        # Expanding click ripples
        for rx, ry, ts in self.ripples:
            t = max(0.0, min(1.0, (now - ts) / 0.42))
            eased = 1.0 - (1.0 - t) * (1.0 - t)
            rad = 10.0 + 38.0 * eased
            alpha = int(200 * (1.0 - t))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(ar, ag, ab, alpha), 2.0 * (1.0 - 0.5 * t)))
            p.drawEllipse(QPointF(rx, ry), rad, rad)

        if not self.has_cursor:
            return

        cx = (self.cur_x / 1000.0) * w
        cy = (self.cur_y / 1000.0) * h
        radius = 46.0 + 4.0 * math.sin(self.phase)

        rad_grad = QRadialGradient(QPointF(cx, cy), radius)
        rad_grad.setColorAt(0.00, QColor(ar, ag, ab, int(115 * pulse)))
        rad_grad.setColorAt(0.32, QColor(r, g, b, int(68 * pulse)))
        rad_grad.setColorAt(0.68, QColor(r, g, b, int(22 * pulse)))
        rad_grad.setColorAt(1.00, QColor(r, g, b, 0))

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(rad_grad)
        p.drawEllipse(QPointF(cx, cy), radius, radius)

        # Delicate thin luminous ring close to cursor center
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(ar, ag, ab, int(155 * pulse)), 1.3))
        p.drawEllipse(QPointF(cx, cy), 13.5, 13.5)

    def paintEvent(self, _event) -> None:
        if self.state not in PALETTES:
            return
        pal = PALETTES[self.state]
        br, bg, bb = pal["border"]
        ar, ag, ab = pal["accent"]
        dr, dg, db = pal["dot"]

        pulse = 0.78 + 0.22 * math.sin(self.phase)

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect()
        w, h = float(rect.width()), float(rect.height())

        # 1. Soft inward-fading ambient edge aura + crisp hairline rim
        self._paint_inward_edge_aura(p, w, h, br, bg, bb, pulse)

        # 2. Outward-fading radial cursor glow + click ripples
        self._paint_cursor_aura(p, w, h, br, bg, bb, ar, ag, ab, pulse)

        # 3. Top-center sleek floating status pill
        font = QFont("Sans Serif", 9)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        fm = QFontMetrics(font)
        text = self.pill_text or pal["default_text"]
        text_w = fm.horizontalAdvance(text)
        pill_h = 28.0
        pill_w = min(w - 40.0, float(text_w) + 44.0)
        pill_x = (w - pill_w) / 2.0
        pill_y = 12.0

        pill_rect = QRectF(pill_x, pill_y, pill_w, pill_h)
        path = QPainterPath()
        path.addRoundedRect(pill_rect, pill_h / 2.0, pill_h / 2.0)

        p.fillPath(path, QColor(15, 23, 42, 224))
        p.setPen(QPen(QColor(ar, ag, ab, int(205 * pulse)), 1.4))
        p.drawPath(path)

        dot_r = 4.2
        dot_cx = pill_x + 16.0
        dot_cy = pill_y + pill_h / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(dr, dg, db, int(85 * pulse)))
        p.drawEllipse(QRectF(dot_cx - dot_r * 1.8, dot_cy - dot_r * 1.8, dot_r * 3.6, dot_r * 3.6))
        p.setBrush(QColor(dr, dg, db, 255))
        p.drawEllipse(QRectF(dot_cx - dot_r, dot_cy - dot_r, dot_r * 2.0, dot_r * 2.0))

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

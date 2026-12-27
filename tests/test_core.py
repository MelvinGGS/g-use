"""Unit tests for g-use core coordinate math, multi-monitor layouts, safety guards, and co-driving."""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

from PIL import Image

SERVER_DIR = Path(__file__).resolve().parent.parent / "server"
sys.path.insert(0, str(SERVER_DIR))

import codrive  # noqa: E402
import computer_use_server as cus  # noqa: E402


class TestMultiMonitorAndCoordinates(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = cus.ServerConfig(hud_enabled=False, pause_on_human_input=False)
        self.ctrl = cus.DesktopController(self.cfg)
        self.layout = cus.DesktopLayout(
            monitors=[
                cus.MonitorInfo(1, "eDP-1", 0, 1080, 1670, 940, 1920, 1080, 1.15, False, True, 2),
                cus.MonitorInfo(2, "HDMI-A-1", -200, 0, 2560, 1080, 2560, 1080, 1.0, True, False, 1),
            ],
            min_x=-200,
            min_y=0,
            total_w=2560,
            total_h=2020,
        )

    def test_monitor_selectors(self) -> None:
        self.assertEqual(self.ctrl.resolve_monitor(self.layout, "auto").name, "HDMI-A-1")
        self.assertEqual(self.ctrl.resolve_monitor(self.layout, "external").name, "HDMI-A-1")
        self.assertEqual(self.ctrl.resolve_monitor(self.layout, "internal").name, "eDP-1")
        self.assertEqual(self.ctrl.resolve_monitor(self.layout, "primary").name, "HDMI-A-1")
        self.assertEqual(self.ctrl.resolve_monitor(self.layout, "1").name, "eDP-1")
        self.assertEqual(self.ctrl.resolve_monitor(self.layout, "cursor", (100, 1500)).name, "eDP-1")
        self.assertEqual(self.ctrl.resolve_monitor(self.layout, "cursor", (-100, 500)).name, "HDMI-A-1")

    def test_ultrawide_negative_offset_mapping(self) -> None:
        vp = cus.CaptureViewport(
            scope="monitor",
            monitor_name="HDMI-A-1",
            logical_left=-200,
            logical_top=0,
            logical_w=2560,
            logical_h=1080,
            image_w=1024,
            image_h=432,
            desktop_min_x=-200,
            desktop_min_y=0,
            desktop_total_w=2560,
            desktop_total_h=2020,
        )
        lx, ly = vp.to_logical(500, 500, "normalized")
        self.assertAlmostEqual(lx, 1080.0, delta=1.0)
        self.assertAlmostEqual(ly, 540.0, delta=1.0)
        gnx, gny = vp.logical_to_uinput_global_norm(lx, ly)
        self.assertAlmostEqual(gnx, 500.0, delta=1.0)
        self.assertAlmostEqual(gny, (540.0 / 2020.0) * 1000.0, delta=1.0)

    def test_non_finite_coordinates_rejected(self) -> None:
        vp = cus.CaptureViewport("monitor", "eDP-1", 0, 0, 1920, 1080, 1024, 576, 0, 0, 1920, 1080)
        with self.assertRaises(ValueError):
            vp.to_logical(float("nan"), 100.0)
        with self.assertRaises(ValueError):
            vp.to_logical(100.0, float("inf"))


class TestDHashAndSafety(unittest.TestCase):
    def test_dhash_dedup(self) -> None:
        im1 = Image.new("RGB", (128, 72), color=(20, 40, 80))
        im2 = Image.new("RGB", (128, 72), color=(20, 40, 80))
        self.assertEqual(cus.compute_dhash64(im1), cus.compute_dhash64(im2))

    def test_dangerous_hotkeys_blocked(self) -> None:
        guard = cus.SafetyGuard(cus.ServerConfig(allow_dangerous_hotkeys=False))
        with self.assertRaises(ValueError):
            guard.validate_hotkey("ctrl+alt+del")
        with self.assertRaises(ValueError):
            guard.validate_hotkey("super+l")
        guard.validate_hotkey("ctrl+s")  # allowed

    def test_codrive_state_machine(self) -> None:
        hud = codrive.HudClient(enabled=False)
        tm = codrive.HumanTakeoverMonitor(hud, resume_idle_secs=3.0, max_pause_secs=10.0, pause_on_human_input=False)
        tm.arm(monitor="eDP-1", app="TestApp")
        tm.trigger_abort("Test ESC")
        with self.assertRaises(codrive.UserAbortedError):
            tm.check_and_wait_if_paused()

        tm.arm(monitor="eDP-1", app="TestApp")
        with tm._lock:
            tm._paused = True
            tm._pause_started_ts = time.monotonic() - 4.0
            tm._last_human_ts = time.monotonic() - 3.5
        with self.assertRaises(codrive.HumanPauseResumedError):
            tm.check_and_wait_if_paused()

    def test_doctor_returns_environment_and_recommendations(self) -> None:
        cfg = cus.ServerConfig(hud_enabled=False, pause_on_human_input=False)
        ctrl = cus.DesktopController(cfg)
        report = ctrl.doctor(fix=False)
        self.assertIn("ready_tier", report)
        self.assertIn(report["ready_tier"], ("full", "degraded", "blocked"))
        self.assertIn("environment", report)
        self.assertIn("package_manager", report["environment"])
        self.assertIn("compositor", report["environment"])
        self.assertIn("checks", report)
        self.assertIn("capture_backend_ready", report["checks"])
        self.assertIn("input_backend_ready", report["checks"])
        self.assertIsInstance(report["recommendations"], list)
        self.assertEqual(
            cus.DesktopController._pkg_install_cmd("apt", ["grim", "wl-clipboard"]),
            "sudo apt update && sudo apt install -y grim wl-clipboard",
        )
        self.assertEqual(
            cus.DesktopController._pkg_install_cmd("pacman", ["grim"]),
            "sudo pacman -S --needed grim",
        )


if __name__ == "__main__":
    unittest.main()

<p align="center">
  <img src="assets/logo.svg" alt="g-use" width="76" />
</p>

<h1 align="center">g-use</h1>

<p align="center">
  Linux-first desktop automation for Google Antigravity.<br/>
  Native Wayland &amp; X11 (with Windows &amp; macOS support), ambient co-driving HUD, and zero external API keys.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Linux-Wayland%20%7C%20X11-10B981?style=flat-square" alt="Linux Wayland & X11" />
  <img src="https://img.shields.io/badge/Cross--Platform-Windows%20%7C%20macOS-6366F1?style=flat-square" alt="Windows & macOS" />
  <img src="https://img.shields.io/badge/MCP-stdio%20%7C%20PEP%20723-38BDF8?style=flat-square" alt="MCP PEP 723" />
  <img src="https://img.shields.io/badge/License-MIT-F59E0B?style=flat-square" alt="MIT License" />
</p>

<p align="center">
  <img src="docs/images/demo.gif" alt="g-use automating ONLYOFFICE on Linux Wayland" width="94%" />
</p>

---

## Quick Start

### Install with an AI Agent (Recommended)

Paste this prompt into Google Antigravity (or any coding agent) — it will inspect your OS, display server, compositor, and permissions, install only what your machine needs, adapt the config, and verify live capture automatically using [`AGENT_SETUP.md`](AGENT_SETUP.md):

```text
Clone https://github.com/MelvinGGS/g-use.git, read AGENT_SETUP.md, inspect my system to check compatibility, install and adapt everything needed for my OS and display setup, and verify it with desktop_doctor before finishing.
```

### Manual Install · Linux & macOS

```bash
git clone https://github.com/MelvinGGS/g-use.git
cd g-use
./install.sh
```

On Debian / Ubuntu (for native Wayland, HUD, and AT-SPI 2):

```bash
sudo apt install python3-pil python3-mss python3-evdev python3-dbus python3-gi gir1.2-atspi-2.0 python3-pyqt6 wl-clipboard libnotify-bin
python3 ~/.gemini/config/plugins/g-use/server/launcher.py cli desktop_doctor '{"fix": true}'
sudo usermod -aG input "$USER"   # log out & back in once for kernel ESC / mouse takeover
```

### Manual Install · Windows

```powershell
git clone https://github.com/MelvinGGS/g-use.git
cd g-use
.\install.ps1
```

Install [`uv`](https://docs.astral.sh/uv/) for zero-config dependency resolution (or `pip install pillow mss pyautogui pyperclip PyQt6`).

Restart Antigravity and invoke `/g-use`.

---

## Highlights

- **Native Wayland & Multi-Monitor:** Injects input at kernel level via `/dev/uinput` (`evdev`) — works across Wayland and XWayland apps with no `ydotoold` daemon. Dynamically handles hot-plug monitors, mixed DPI scaling, vertical layouts, and negative offsets without squashing screens.
- **Built for Fast / Low-Effort Models:** Parallel RAM-disk capture (`/dev/shm` + `KWin DBus`, ~330 ms), inline native MCP JPEG frames, 64-bit perceptual deduplication (`unchanged: true`), subtle `100`-unit coordinate guides, 1-call compound `desktop_type(x, y, text)`, and 15-step atomic batches.
- **Zero-Mouse Background Actions (Linux AT-SPI 2):** Inspect accessible Qt/GTK controls with `0` vision tokens (`desktop_inspect`) and trigger buttons or text values without moving your cursor (`desktop_act_element`).
- **Ambient Co-Driving HUD:** Click-through inward edge gradient + radial cursor halo that pauses automatically when you touch your physical mouse/keyboard and yields permanently on `ESC`.
- **Zero External API Keys & Zero Telemetry:** Runs 100% locally over `stdio` MCP using the active model in Antigravity, while preserving your clipboard on paste.

---

## Ambient Co-Driving HUD

<p align="center">
  <img src="docs/images/hud-states.jpg" alt="g-use ambient HUD states: Active, Paused, Aborted, Done" width="96%" />
</p>

| State | Glow | Trigger | Behavior |
| :--- | :--- | :--- | :--- |
| **Active** | **Blue** | Agent driving visual input | Soft inward edge gradient, radial cursor aura, and click ripples on the target monitor only. |
| **Paused** | **Amber** | Physical mouse or key input | Kernel `/dev/input` listener pauses immediately with a live **15s inactivity countdown** (resets on every input). Resumes with a mandatory fresh screenshot (`resumed_after_user_pause`). |
| **Aborted** | **Red** | **`ESC`** or top-left **`(0, 0)`** | Permanent emergency stop (never auto-resumes), releases held drag buttons, and notifies desktop. |
| **Done** | **Green** | `desktop_hud(action="done")` | Brief 1.4s completion glow, then hides cleanly. |

---

## How It Works

```mermaid
flowchart LR
    Agent["Antigravity Agent"] -->|JSON-RPC 2.0 MCP stdio| Server["g-use Server"]

    Server --> T1["Tier 1 · AT-SPI 2<br/>0 vision tokens · Background"]
    Server --> T2["Tier 2 · Window / Region<br/>Cropped viewport · Exact aspect"]
    Server --> T3["Tier 3 · Single Monitor<br/>Dynamic multi-monitor · 100-grid"]

    T2 & T3 --> Cap["Parallel Capture<br/>/dev/shm .ppm + KWin DBus<br/>BILINEAR · JPEG · dHash dedup"]
    Server --> In["Kernel /dev/uinput<br/>USB-Tablet + Virtual Keyboard<br/>Direct DBus Klipper"]
    Server <--> HUD["Co-Driving Layer<br/>Physical /dev/input Watcher<br/>+ PyQt6 Ambient HUD"]
```

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Active : Visual action
    Active --> Paused : Physical mouse/key (evdev)
    Paused --> Paused : Human input resets 15s timer
    Paused --> Active : 15s idle → Fresh screenshot
    Paused --> Idle : >60s active → Yield to chat
    Active --> Aborted : ESC or (0,0)
    Paused --> Aborted : ESC during pause
    Aborted --> Idle : Permanent stop
    Active --> Done : desktop_hud(done)
    Done --> Idle : 1.4s fade-out
```

- **Why `/dev/uinput`:** Wayland compositors isolate windows from X11 synthetic input (`xdotool`/`XTest`). A virtual USB-tablet device works identically across Wayland, XWayland, and fractional-scaled displays.
- **Why `/dev/shm` + parallel DBus:** Writing raw `.ppm` to RAM avoids SSD writes and PNG encoding latency while window geometry is fetched concurrently.
- **Why kernel `/dev/input`:** Physical mice/keyboards and virtual `uinput` devices live on separate event nodes, separating your hand from agent motion with zero false positives.

---

## Example Prompts

```text
/g-use Open Q4_Budget.xlsx in ONLYOFFICE, enter the pending invoices from invoices.csv, add =SUM(D2:D5) in bold, and save
```
```text
/g-use Focus the CRM window on HDMI-A-1, update the 6 onboarding rows from clients.json using desktop_batch, and stop before sending any emails
```
```text
/g-use Inspect the active desktop window with desktop_inspect and trigger Export without moving my cursor
```

---

## Platform Support

| Capability | Linux Wayland (KDE 6) | Linux Wayland (GNOME / wlroots) | Linux X11 | Windows | macOS |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Capture** | `spectacle` (`/dev/shm` `.ppm`) | `grim` / `gnome-screenshot` | `mss` | `mss` | `screencapture` / `mss` |
| **Input** | Kernel `/dev/uinput` | Kernel `/dev/uinput` | `/dev/uinput` / `pyautogui` | `pyautogui` | `pyautogui` |
| **Windows** | KWin DBus Scripting | Launch / shortcuts | `wmctrl` / `xdotool` | `ctypes` (`user32.dll`) | `osascript` |
| **Multi-Monitor** | `kscreen-doctor -o` | `xrandr` / `mss` | `xrandr` / `mss` | `mss` | `mss` |
| **Accessibility** | AT-SPI 2 (`gi.Atspi`) | AT-SPI 2 (`gi.Atspi`) | AT-SPI 2 | Visual fallback | Visual fallback |
| **HUD & Co-Driving** | `PyQt6` + `evdev` | `PyQt6` + `evdev` | `PyQt6` + `evdev` | `PyQt6` + `GetAsyncKeyState` | `PyQt6` |

---

## Reference

<details>
<summary><strong>MCP Tools (15)</strong></summary>

| Tool | Purpose |
| :--- | :--- |
| `desktop_screenshot` | Capture `monitor` (`auto`/`primary`/`external`/`internal`/`cursor`/`<name>`), `window`, or `region=[x1,y1,x2,y2]` zoom |
| `desktop_inspect` | Read Linux AT-SPI 2 accessibility tree with `0` vision tokens |
| `desktop_act_element` | Trigger `click`, `set_value`, or `focus` via AT-SPI in the background without moving the physical cursor |
| `desktop_click` | Left / right / middle / double / triple click in `normalized` (`0..1000`), `image`, or `logical` space |
| `desktop_move` | Move pointer with ambient cursor halo tracking |
| `desktop_drag` | Smooth eased drag with `ESC` checks on every step |
| `desktop_scroll` | Vertical / horizontal scroll at optional `(x, y)` |
| `desktop_type` | UTF-8 clipboard paste (preserves previous clipboard; `Ctrl+Shift+V` in terminals; optional `(x, y)` click-and-type in 1 call) |
| `desktop_key` | Key or shortcut (`enter`, `tab`, `ctrl+s`, `alt+f4`, `super`); blocks dangerous combos by default |
| `desktop_wait` | `ESC`-interruptible wait (up to 30s) + deduplicated screenshot |
| `desktop_windows` | `list`, `list_monitors`, `focus`, `close`, `maximize`, `minimize`, `restore`, `move_resize`, `launch` |
| `desktop_clipboard` | Read or write UTF-8 clipboard text |
| `desktop_batch` | Pre-flight validated atomic sequence of up to 15 GUI steps + 1 final screenshot |
| `desktop_hud` | Control the ambient HUD (`start`, `done`, `hide`, `status`) |
| `desktop_doctor` | Environment diagnostics + one-click Linux `/dev/uinput` setup |

</details>

<details>
<summary><strong>Environment Variables</strong></summary>

| Variable | Default | Description |
| :--- | :--- | :--- |
| `COMPUTER_USE_HUD` | `1` | Enable (`1`) or disable (`0`) the ambient PyQt6 HUD |
| `COMPUTER_USE_GRID` | `1` | Draw subtle `100`-unit coordinate guides for vision models |
| `COMPUTER_USE_PAUSE_ON_HUMAN` | `1` | Pause automatically on physical mouse/keyboard input |
| `COMPUTER_USE_RESUME_IDLE_SECS` | `15` | Inactivity seconds before resuming with a fresh screenshot |
| `COMPUTER_USE_MAX_PAUSE_SECS` | `60` | Max continuous human takeover duration before yielding |
| `COMPUTER_USE_SETTLE_MS` | `180` | Default post-action settle delay (ms) |
| `COMPUTER_USE_MAX_WIDTH` | `1024` | Max screenshot width in pixels (aspect ratio preserved) |
| `COMPUTER_USE_FORMAT` | `jpeg` | Image format (`jpeg` or `png`) |
| `COMPUTER_USE_JPEG_QUALITY` | `75` | JPEG quality (`30..95`) |
| `COMPUTER_USE_PRESERVE_CLIPBOARD` | `1` | Restore user's previous clipboard after `desktop_type` |
| `COMPUTER_USE_ALLOW_DANGEROUS_HOTKEYS` | `0` | Allow `ctrl+alt+del`, `super+l`, etc. when set to `1` |
| `COMPUTER_USE_AUDIT_LOG` | `~/.computer-use/audit.jsonl` | JSONL audit log path (`0` to disable) |

</details>

<details>
<summary><strong>Uninstall</strong></summary>

- **Linux / macOS:** `./uninstall.sh`
- **Windows:** `.\uninstall.ps1`

</details>

---

## License

[MIT](LICENSE)

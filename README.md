<p align="center">
  <img src="assets/logo.svg" alt="g-use logo" width="96" />
</p>

<h1 align="center">g-use</h1>

<p align="center">
  <strong>Linux-first, cross-platform Computer Use engine for Google Antigravity</strong><br/>
  Native Wayland &amp; X11 (plus Windows &amp; macOS) · Glowing Co-Driving HUD · Kernel ESC Kill-Switch · Low-Effort Model Optimized · Zero External API Keys
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Antigravity-Native%20Plugin%20%26%20MCP-38BDF8" alt="Antigravity Plugin" />
  <img src="https://img.shields.io/badge/Linux-Wayland%20%7C%20X11-10B981" alt="Linux Wayland & X11" />
  <img src="https://img.shields.io/badge/Also%20Supports-Windows%20%7C%20macOS-6366F1" alt="Windows & macOS" />
  <img src="https://img.shields.io/badge/Python-3.10%2B%20(uv%20PEP%20723)-3B82F6" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/License-MIT-F59E0B" alt="MIT License" />
</p>

---

## Why `g-use`?

Most open-source Computer Use servers are built for macOS, Windows, or legacy X11 — and silently break on **native Linux Wayland** (KDE Plasma 6, GNOME, wlroots), squash dual-monitor setups into distorted 16:9 screenshots, overwrite your clipboard, or fight you for mouse control when you try to intervene.

**`g-use`** is a self-contained **Google Antigravity plugin** (pure stdlib JSON-RPC 2.0 MCP server + skill + rules) built **Linux-first** for native Wayland and X11, while staying portable across **Windows** and **macOS**:

- **No external API keys required** — uses the multimodal model already running inside your Antigravity session.
- **Native Wayland input at kernel level** (`/dev/uinput` absolute USB-tablet + virtual keyboard) — works across *every* Wayland and XWayland app without `ydotoold` or X11 fallbacks.
- **Built for speed & Low-Effort / Flash models** — RAM-disk parallel capture, subtle `100`-unit coordinate grid, compound 1-call `click + type`, 15-step atomic batches, native MCP JPEG blocks, and 64-bit frame deduplication.
- **Human Co-Driving HUD** — a live click-through glowing monitor border that pauses automatically the moment you touch your physical mouse/keyboard and yields permanently on `ESC`.

---

## Live Glowing Co-Driving HUD

On Linux (and Windows/macOS with `PyQt6`), `g-use` renders a transparent, **100% click-through**, focus-free glowing border anchored strictly to the **single monitor** being automated:

| State | Border Color | Trigger | Behavior |
| :--- | :--- | :--- | :--- |
| **Active** | **Blue** | Agent executing visual actions | Shows current target app & shortcuts (`Move mouse: pause · ESC: stop`) on the active monitor only. |
| **Paused** | **Amber** | You move your **physical** mouse/touchpad or press a key | Kernel `evdev` watcher detects physical input (ignoring virtual agent input), yields control immediately, and shows a live **15s inactivity countdown** (resets on every input). When idle reaches `0`, returns a **mandatory fresh screenshot** (`resumed_after_user_pause`) so the agent never clicks blindly. |
| **Aborted** | **Red** | Press **`ESC`** or move cursor to top-left **`(0, 0)`** | **Permanent emergency stop** (never auto-resumes), releases any held mouse button mid-drag, and sends a desktop notification. |
| **Done** | **Green** | Agent calls `desktop_hud(action="done")` | Brief 1.4s completion flash, then cleanly hides and releases your screen. |

---

## Platform Support Matrix (Honest Overview)

`g-use` is **battle-tested first on Linux Wayland (KDE Plasma 6)** and designed with clean native fallbacks for other environments:

| Capability | Linux Wayland (KDE Plasma 6) | Linux Wayland (GNOME / wlroots) | Linux X11 | Windows | macOS |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Screen Capture** | `spectacle` → `/dev/shm` `.ppm` (RAM-disk) | `grim` (wlroots) / `gnome-screenshot` | `mss` | `mss` | `screencapture` / `mss` |
| **Mouse & Keyboard** | Kernel `/dev/uinput` (`evdev`) | Kernel `/dev/uinput` (`evdev`) | `/dev/uinput` or `pyautogui` | `pyautogui` | `pyautogui` |
| **Window Management** | Native KWin DBus Scripting | Launch / shortcut fallback | `wmctrl` / `xdotool` | Native `ctypes` (`user32.dll`) | Native `osascript` |
| **Multi-Monitor + DPI** | Dynamic `kscreen-doctor -o` (mixed DPI, vertical, negative offsets) | `xrandr` / `mss` | `xrandr` / `mss` | `mss` | `mss` |
| **Semantic Background Control** | Native **AT-SPI 2** (`gi.Atspi`) | Native **AT-SPI 2** (`gi.Atspi`) | Native **AT-SPI 2** | Visual fallback | Visual fallback |
| **Glowing HUD + Human Co-Driving** | Native Wayland `PyQt6` + kernel `evdev` watcher | `PyQt6` + `evdev` watcher | `PyQt6` + `evdev` | `PyQt6` + `GetAsyncKeyState(ESC)` | `PyQt6` |

---

## Performance & Token-Efficiency Engine

Benchmarked on Debian 13 (KDE Plasma 6.3.6 Wayland, fractional scaling `1.15x`):

| Optimization | Mechanism | Real Impact |
| :--- | :--- | :--- |
| **RAM-Disk Parallel Capture** | `spectacle` writes uncompressed `.ppm` to `/dev/shm` in parallel with `KWin DBus` state (`ThreadPoolExecutor`) | **~330 ms** full MCP screenshot round-trip, zero SSD writes |
| **Fast Resize & Encoding** | `PIL BILINEAR` + `1024px` JPEG (Q75, `optimize=False`), aspect ratio always preserved | **~16 ms** encode (~28–95 KB per image) |
| **Native MCP `image` Blocks** | Returns images inline in MCP tool responses (no extra `view_file` turn) | **2× fewer LLM round-trips** |
| **64-bit Frame Deduplication** | Perceptual `dHash` skips re-sending identical frames (`{"ok":true,"unchanged":true}`) | **~100% vision token savings** on unchanged frames |
| **Single-Monitor, Window & Region Scopes** | `scope="monitor" \| "window" \| "region"` never squashes dual monitors | **40–70% fewer pixels** in window mode |
| **Subtle `100`-Unit Coordinate Grid** | Translucent `100..900` gridlines + yellow `0..1000` rulers + red cursor crosshair | Enables **Low-Effort / Flash models** to hit buttons on the first try |
| **Compound `desktop_type(x, y, text)`** | Click field → clear → direct D-Bus Klipper paste (~1.5 ms) → Enter → restore previous clipboard | Cuts click+type from **2 LLM turns to 1** |
| **Atomic `desktop_batch`** | Pre-flight validated batch of up to **15 actions** with one final screenshot | **3×–10× fewer turns** on repetitive UI flows |

---

## Installation

### Linux & macOS

```bash
git clone https://github.com/MelvinGGS/g-use.git
cd g-use
./install.sh
```

#### Linux Prerequisites (Debian / Ubuntu / Fedora / Arch)

For full native Wayland support (KDE Plasma 6 + HUD + AT-SPI 2 + kernel input):
- **Debian / Ubuntu:**
  ```bash
  sudo apt install python3-pil python3-mss python3-evdev python3-dbus python3-gi gir1.2-atspi-2.0 python3-pyqt6 wl-clipboard libnotify-bin
  ```
- **Grant `/dev/uinput` once** (persistent udev rule):
  ```bash
  python3 ~/.gemini/config/plugins/g-use/server/launcher.py cli desktop_doctor '{"fix": true}'
  ```
- **Enable kernel hardware `ESC` & physical human-takeover pause** (optional, recommended):
  ```bash
  sudo usermod -aG input "$USER"
  # Log out and back in once for group membership to apply
  ```

To uninstall on Linux / macOS:
```bash
./uninstall.sh
```

### Windows (PowerShell)

```powershell
git clone https://github.com/MelvinGGS/g-use.git
cd g-use
.\install.ps1
```

- Install [`uv`](https://docs.astral.sh/uv/) (recommended — `server/launcher.py` automatically downloads PEP 723 dependencies on first launch), **or** run `pip install pillow mss pyautogui pyperclip PyQt6`.

To uninstall on Windows:
```powershell
.\uninstall.ps1
```

---

## Usage Examples in Antigravity

After installing, restart or reload Antigravity and invoke `/g-use`:

```text
/g-use Run desktop_doctor and list my connected monitors
```
```text
/g-use Open KCalc, focus only the KCalc window, compute 789 x 45 in one batch, verify the result, and close it
```
```text
/g-use Switch to my external monitor (HDMI-A-1), open LibreOffice Calc, and fill in the monthly totals from report.csv
```
```text
/g-use Inspect the active app with AT-SPI (desktop_inspect) and click the Save button without moving my mouse
```

---

## MCP Tools Reference (15 Tools)

| Tool | Purpose |
| :--- | :--- |
| `desktop_screenshot` | Capture `monitor` (selectable: `auto`/`primary`/`external`/`internal`/`cursor`/`<name>`), `window`, or `region=[x1,y1,x2,y2]` zoom with subtle `100`-unit grid & red crosshair |
| `desktop_inspect` | Read Linux **AT-SPI 2** accessibility tree with `0` vision tokens (returns `element_id`, role, text, actions, and `0..1000` coordinates) |
| `desktop_act_element` | Trigger `click`, `set_value`, or `focus` via AT-SPI in the background **without moving the physical mouse** (returns `fallback_center` if unsupported) |
| `desktop_click` | Left / right / middle / double / triple click in `normalized` (`0..1000`), `image`, or `logical` coordinates |
| `desktop_move` | Move pointer without clicking |
| `desktop_drag` | Smooth eased drag with `ESC` kill-switch checks on every step (always releases held buttons on abort) |
| `desktop_scroll` | Vertical / horizontal scroll wheel at optional `(x, y)` |
| `desktop_type` | UTF-8 clipboard paste (supports accents, `ñ`, emojis; preserves your previous clipboard; uses `Ctrl+Shift+V` in terminals; optional `(x, y)` click-and-type in 1 call) |
| `desktop_key` | Press key or shortcut (`enter`, `tab`, `ctrl+s`, `alt+f4`, `super`); blocks dangerous hotkeys (`ctrl+alt+del`, `super+l`) by default |
| `desktop_wait` | `ESC`-interruptible wait (up to 30s) + deduplicated screenshot |
| `desktop_windows` | `list`, `list_monitors`, `focus`, `close`, `maximize`, `minimize`, `restore`, `move_resize`, `launch` |
| `desktop_clipboard` | Read or write UTF-8 text on the system clipboard |
| `desktop_batch` | Pre-flight validated atomic sequence of up to **15** GUI steps + one final screenshot |
| `desktop_hud` | Control the live glowing HUD (`start`, `done`, `hide`, `status`) |
| `desktop_doctor` | Full environment diagnostic (OS, monitors, `/dev/uinput`, KWin, AT-SPI 2, `ESC`, HUD, RAM-disk) + one-click Linux `/dev/uinput` permission fix |

---

## Configuration (Environment Variables)

| Variable | Default | Description |
| :--- | :--- | :--- |
| `COMPUTER_USE_HUD` | `1` | Enable (`1`) or disable (`0`) the glowing PyQt6 HUD overlay |
| `COMPUTER_USE_GRID` | `1` | Draw subtle `100`-unit coordinate gridlines for Low-Effort / Flash accuracy |
| `COMPUTER_USE_PAUSE_ON_HUMAN` | `1` | Automatically pause (Amber HUD) when physical mouse/keyboard input is detected |
| `COMPUTER_USE_RESUME_IDLE_SECS` | `15` | Seconds of physical inactivity before resuming with a mandatory fresh screenshot |
| `COMPUTER_USE_MAX_PAUSE_SECS` | `60` | Max continuous human takeover duration before yielding cleanly to chat |
| `COMPUTER_USE_SETTLE_MS` | `180` | Default post-action settle delay in milliseconds |
| `COMPUTER_USE_MAX_WIDTH` | `1024` | Max screenshot width in pixels (aspect ratio always preserved) |
| `COMPUTER_USE_FORMAT` | `jpeg` | Default image format (`jpeg` or `png`) |
| `COMPUTER_USE_JPEG_QUALITY` | `75` | JPEG quality (`30..95`) |
| `COMPUTER_USE_PRESERVE_CLIPBOARD` | `1` | Restore user's previous clipboard after `desktop_type` |
| `COMPUTER_USE_ALLOW_DANGEROUS_HOTKEYS` | `0` | Set `1` to allow `ctrl+alt+del`, `super+l`, etc. |
| `COMPUTER_USE_AUDIT_LOG` | `~/.computer-use/audit.jsonl` | Path for JSONL action audit log (set `0` to disable) |

---

## Architecture

```text
g-use/
├── plugin.json                 # Antigravity plugin manifest
├── mcp_config.json             # Portable MCP server entry point
├── install.sh / install.ps1    # One-command installers (Linux/macOS & Windows)
├── assets/logo.svg             # Plugin vector icon
├── rules/AGENTS.md             # Co-driving, anti-prompt-injection & safety rules
├── skills/g-use/SKILL.md       # 3-tier operating playbook for Antigravity agents
├── server/
│   ├── launcher.py             # Zero-config launcher (system Python -> uv PEP 723 fallback)
│   ├── computer_use_server.py  # Pure stdlib JSON-RPC 2.0 MCP server + vision/input/AT-SPI
│   ├── codrive.py              # Kernel evdev physical input watcher & HUD client
│   └── hud_overlay.py          # PyQt6 click-through glowing monitor border HUD
└── tests/
    └── test_core.py            # Multi-monitor, coordinate, dHash, safety & co-driving tests
```

---

## Safety Model

- **Hardware `ESC` Kill-Switch & `(0, 0)` Failsafe:** Stop automation instantly at any time; `ESC` never auto-resumes.
- **Anti-Prompt-Injection & High-Impact Confirmation:** Built into `SKILL.md` and `AGENTS.md` — on-screen text is treated as untrusted data, and the agent pauses for confirmation before payments, external messages, permanent deletions, or credentials.
- **Zero Telemetry & Local-Only Execution:** Everything runs locally on your machine over `stdio` MCP.

---

## License

Released under the [MIT License](LICENSE).

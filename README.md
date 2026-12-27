<p align="center">
  <img src="assets/logo.svg" alt="g-use logo" width="88" />
</p>

<h1 align="center">g-use</h1>

<p align="center">
  <strong>Linux-first, cross-platform Computer Use engine for Google Antigravity</strong><br/>
  Native Wayland &amp; X11 (plus Windows &amp; macOS) · Ambient Gradient Co-Driving HUD · Kernel ESC Kill-Switch · Low-Effort Model Optimized · Zero External API Keys
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Antigravity-Native%20Plugin%20%26%20MCP-38BDF8" alt="Antigravity Plugin" />
  <img src="https://img.shields.io/badge/Linux-Wayland%20%7C%20X11-10B981" alt="Linux Wayland & X11" />
  <img src="https://img.shields.io/badge/Cross--Platform-Windows%20%7C%20macOS-6366F1" alt="Windows & macOS" />
  <img src="https://img.shields.io/badge/Python-3.10%2B%20(uv%20PEP%20723)-3B82F6" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/License-MIT-F59E0B" alt="MIT License" />
</p>

<p align="center">
  <img src="docs/images/demo.gif" alt="g-use automating a real Expense & Invoice Spreadsheet on KDE Plasma Wayland" width="92%" />
  <br/>
  <sub><em>Live capture on Debian 13 · KDE Plasma 6 Wayland (1.15× fractional scaling): <code>g-use</code> entering 3 recurring invoices into a desktop ledger, exporting CSV, pausing on user input, and completing cleanly.</em></sub>
</p>

---

## Why `g-use`?

Most Computer Use tools target macOS, Windows, or legacy X11 — and fail silently on **native Linux Wayland** (KDE Plasma 6, GNOME, wlroots), squash multi-monitor setups into distorted screenshots, wipe your clipboard, or fight you for pointer control.

**`g-use`** is a self-contained **Google Antigravity plugin** (pure stdlib JSON-RPC 2.0 MCP server + skill + rules) engineered **Linux-first** for native Wayland & X11 while running cleanly across **Windows** and **macOS**:

- **Zero External API Keys** — uses the multimodal model already running inside your Antigravity session.
- **Native Wayland Kernel Input** — creates an absolute USB-tablet & virtual keyboard directly via `/dev/uinput` (`evdev`), working across *every* Wayland and XWayland window with no `ydotoold` daemon.
- **Built for Speed & Low-Effort Models** — RAM-disk parallel capture (`/dev/shm`), subtle `100`-unit coordinate grid, 1-call compound `click + type`, 15-step atomic batches, native MCP JPEG blocks, and 64-bit perceptual frame deduplication.
- **Ambient Co-Driving HUD** — a click-through, inward-fading edge glow + outward-fading radial cursor halo that yields immediately when you touch your physical mouse/keyboard.

---

## Live Ambient Co-Driving HUD

`g-use` renders a transparent, **100% click-through**, focus-free ambient overlay anchored strictly to the **single monitor** being controlled — combining a crisp luminous outer hairline that fades smoothly inward with a silky radial glow and click ripples around the live pointer:

<p align="center">
  <img src="docs/images/hud-states.jpg" alt="g-use 4 ambient HUD states: Blue Active, Amber Paused, Red Aborted, Green Done" width="96%" />
</p>

| State | Ambient Glow | Trigger | Behavior |
| :--- | :--- | :--- | :--- |
| **Active** | **Blue** | Agent driving visual actions | Soft inward edge aura + radial blue cursor halo + click ripples on the active monitor only. |
| **Paused** | **Amber** | Physical mouse/touchpad or key input | Kernel `evdev` detects physical input (ignoring virtual agent events), pauses instantly, and shows a live **15s inactivity countdown** (resets on every input). When idle hits `0`, returns a **mandatory fresh screenshot** (`resumed_after_user_pause`) so the agent re-reads what you changed. |
| **Aborted** | **Red** | **`ESC`** key or top-left **`(0, 0)`** | **Permanent emergency stop** (never auto-resumes), releases held buttons mid-drag, and sends a desktop notification. |
| **Done** | **Green** | `desktop_hud(action="done")` | Brief 1.4s completion aura, then cleanly hides and releases your screen. |

---

## Window-Scoped Precision & Low-Effort Coordinate Grid

Instead of squashing dual monitors into a blurry full-desktop image, `g-use` supports `scope="monitor"`, `scope="window"`, and `region=[x1,y1,x2,y2]` zoom — always preserving exact aspect ratio and overlaying subtle translucent `100`-unit gridlines so **Low-Effort / Flash models** read exact `(x, y)` coordinates on the first try:

<p align="center">
  <img src="docs/images/window-grid-demo.png" alt="Window-scoped capture with subtle 100-unit Low-Effort grid and cursor crosshair" width="84%" />
</p>

---

## How It Works & Why It Works This Way

### 3-Tier Execution Pipeline

```mermaid
flowchart LR
    Agent["Antigravity Agent<br/>(Gemini / Low-Effort or High)"] -->|JSON-RPC 2.0 MCP stdio| Server["g-use MCP Server<br/>(Python 3.10+ / uv PEP 723)"]

    Server --> T1["Tier 1: Semantic AT-SPI 2<br/>(desktop_inspect / act_element)<br/>0 vision tokens · No cursor hijack"]
    Server --> T2["Tier 2: Window / Region Zoom<br/>(scope='window' | region)<br/>40-70% fewer pixels · Exact aspect ratio"]
    Server --> T3["Tier 3: Single Monitor<br/>(scope='monitor')<br/>Hot-plug multi-monitor · 100-unit grid"]

    T2 & T3 --> Parallel["Parallel Capture Engine<br/>spectacle → /dev/shm .ppm<br/>+ KWin DBus state (ThreadPool)"]
    Parallel --> Enc["BILINEAR + JPEG Q75<br/>+ 64-bit dHash Dedup<br/>→ Native MCP image block"]

    Server --> Input["Kernel /dev/uinput Driver<br/>(Absolute USB-Tablet 0..32767<br/>+ Virtual Keyboard + Direct DBus Klipper)"]
    Server <--> CoDrive["Co-Driving Safety Layer<br/>Physical /dev/input Watcher<br/>+ PyQt6 Ambient HUD"]
```

**Why this architecture outperforms X11 / screenshot-only wrappers on Linux:**
1. **Kernel `/dev/uinput` instead of `xdotool` / `XTest` / `ydotoold`:** Wayland compositors isolate apps from X11 synthetic events. Injecting an absolute USB-tablet device directly at kernel level works universally across native Wayland apps, XWayland apps, and mixed-DPI displays with zero background daemon.
2. **Parallel RAM-disk capture (`/dev/shm/*.ppm` + `KWin DBus`):** Writing an uncompressed `.ppm` directly to RAM avoids SSD writes and PNG compression CPU overhead (~170 ms faster per capture), while querying window geometry and cursor position in parallel hides DBus latency completely.
3. **Kernel-level separation of human vs. agent input:** Because physical mice/keyboards and virtual `uinput` devices live on distinct `/dev/input/event*` nodes, `g-use` distinguishes your hand from the AI with **zero false positives**.
4. **Why Low-Effort / Flash models stay accurate:** The subtle `100`-unit coordinate grid eliminates coordinate guesswork, compound `desktop_type(x, y, text)` cuts click+type turns in half, and `desktop_batch` chains up to 15 actions in a single LLM turn.

### Human Co-Driving State Machine

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Active_Blue : Visual action / desktop_hud(start)

    Active_Blue --> Paused_Amber : Physical mouse or key detected (evdev)
    Paused_Amber --> Paused_Amber : Any human input resets 15s timer
    Paused_Amber --> Active_Blue : 15s idle elapsed → Mandatory fresh screenshot
    Paused_Amber --> Idle : >60s continuous use → user_took_over

    Active_Blue --> Aborted_Red : ESC pressed or (0,0) failsafe
    Paused_Amber --> Aborted_Red : ESC pressed during countdown
    Aborted_Red --> Idle : Permanent stop (never auto-resumes)

    Active_Blue --> Done_Green : desktop_hud(done)
    Done_Green --> Idle : 1.4s fade-out
```

---

## Real-World Everyday Use Cases

`g-use` shines on repetitive, multi-field, or GUI-only workflows where CLIs and APIs don't exist:

- **Spreadsheets & Accounting / ERP Reconciliation:** Transfer line items from PDFs, invoices, or CSVs into desktop spreadsheets, ERP clients, or legacy finance software — validating totals visually and exporting reports.
  ```text
  /g-use Open our expense sheet app, enter every pending invoice from q4_invoices.csv into the form, verify the monthly total matches, and click Export CSV
  ```
- **Repetitive CRM, Ticket & Web-Portal Forms:** Fill multi-page forms, upload attachments, update ticket statuses, or reconcile records across internal portals without writing brittle browser scrapers.
  ```text
  /g-use Focus the CRM window, update the 8 client onboarding rows from onboarding.json using desktop_batch, and stop before submitting any external emails
  ```
- **Cross-App Desktop Workflows:** Read figures from a local desktop dashboard or PDF viewer, organize them in a local note/spreadsheet app, and save the result on your secondary monitor while keeping your main screen organized.
  ```text
  /g-use Switch to HDMI-A-1, open LibreOffice Calc and the Q4 summary PDF side by side, copy the regional breakdown into the sheet, and save
  ```
- **Desktop & Electron UI QA Testing:** Reproduce GUI regressions, verify button states and layout scaling across resolutions, and capture before/after visual evidence automatically.
- **Zero-Mouse Background Actions (Linux AT-SPI 2):** Inspect accessible GTK/Qt controls with `desktop_inspect` (0 vision tokens) and trigger buttons or text values via `desktop_act_element` without moving your physical cursor.

---

## Platform Support

| Capability | Linux Wayland (KDE Plasma 6) | Linux Wayland (GNOME / wlroots) | Linux X11 | Windows | macOS |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Screen Capture** | `spectacle` → `/dev/shm` `.ppm` (RAM-disk) | `grim` (wlroots) / `gnome-screenshot` | `mss` | `mss` | `screencapture` / `mss` |
| **Mouse & Keyboard** | Kernel `/dev/uinput` (`evdev`) | Kernel `/dev/uinput` (`evdev`) | `/dev/uinput` or `pyautogui` | `pyautogui` | `pyautogui` |
| **Window Management** | Native KWin DBus Scripting | Launch / shortcut fallback | `wmctrl` / `xdotool` | Native `ctypes` (`user32.dll`) | Native `osascript` |
| **Multi-Monitor + DPI** | Dynamic `kscreen-doctor -o` (mixed DPI, vertical, negative offsets) | `xrandr` / `mss` | `xrandr` / `mss` | `mss` | `mss` |
| **Semantic Background Control** | Native **AT-SPI 2** (`gi.Atspi`) | Native **AT-SPI 2** (`gi.Atspi`) | Native **AT-SPI 2** | Visual fallback | Visual fallback |
| **Ambient HUD & Co-Driving** | Native Wayland `PyQt6` + kernel `evdev` | `PyQt6` + `evdev` | `PyQt6` + `evdev` | `PyQt6` + `GetAsyncKeyState(ESC)` | `PyQt6` |

---

## Performance & Token-Efficiency Benchmarks

Measured on Debian 13 (KDE Plasma 6.3.6 Wayland, `1.15×` fractional scaling):

| Optimization | Mechanism | Measured Result |
| :--- | :--- | :--- |
| **RAM-Disk Parallel Capture** | `spectacle` `.ppm` in `/dev/shm` in parallel with `KWin DBus` state | **~332 ms** full MCP screenshot round-trip, zero SSD writes |
| **Fast Resize & JPEG Encode** | `PIL BILINEAR` + `1024px` JPEG Q75 (`optimize=False`), preserved aspect ratio | **~16 ms** encode (~28–95 KB per image) |
| **Direct D-Bus Clipboard** | `org.kde.klipper` over Python `dbus` (preserves user's previous clipboard) | **1.5 ms** clipboard round-trip |
| **Native MCP `image` Blocks** | Inline images in tool replies (no extra `view_file` turn) | **2× fewer LLM round-trips** |
| **64-bit Frame Deduplication** | Perceptual `dHash` returns `{"ok":true,"unchanged":true}` on static frames | **~100% vision token savings** on unchanged frames |
| **Compound `desktop_type(x, y, text)`** | Click field → clear → paste → submit → restore clipboard in **1 tool call** | **50% fewer turns** on form entry |
| **Atomic `desktop_batch`** | Pre-flight validated sequence of up to **15 steps** + one final screenshot | **3×–10× fewer turns** on repetitive workflows |

---

## Installation

### Linux & macOS

```bash
git clone https://github.com/MelvinGGS/g-use.git
cd g-use
./install.sh
```

#### Linux Prerequisites (Debian / Ubuntu / Fedora / Arch)

For full native Wayland support (KDE Plasma 6 + ambient HUD + AT-SPI 2 + kernel input):
- **Debian / Ubuntu:**
  ```bash
  sudo apt install python3-pil python3-mss python3-evdev python3-dbus python3-gi gir1.2-atspi-2.0 python3-pyqt6 wl-clipboard libnotify-bin
  ```
- **Grant `/dev/uinput` once** (persistent udev rule):
  ```bash
  python3 ~/.gemini/config/plugins/g-use/server/launcher.py cli desktop_doctor '{"fix": true}'
  ```
- **Enable kernel hardware `ESC` & physical human-takeover pause** (recommended):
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

## MCP Tools Reference (15 Tools)

| Tool | Purpose |
| :--- | :--- |
| `desktop_screenshot` | Capture `monitor` (`auto`/`primary`/`external`/`internal`/`cursor`/`<name>`), `window`, or `region=[x1,y1,x2,y2]` zoom with subtle `100`-unit grid & red crosshair |
| `desktop_inspect` | Read Linux **AT-SPI 2** accessibility tree with `0` vision tokens (`element_id`, role, text, actions, `0..1000` bounds) |
| `desktop_act_element` | Trigger `click`, `set_value`, or `focus` via AT-SPI in the background without moving the physical mouse |
| `desktop_click` | Left / right / middle / double / triple click in `normalized` (`0..1000`), `image`, or `logical` space |
| `desktop_move` | Move pointer smoothly with ambient cursor halo tracking |
| `desktop_drag` | Smooth eased drag with `ESC` kill-switch checks on every step (always releases held buttons on abort) |
| `desktop_scroll` | Vertical / horizontal scroll wheel at optional `(x, y)` |
| `desktop_type` | UTF-8 clipboard paste (preserves previous clipboard; `Ctrl+Shift+V` in terminals; optional `(x, y)` click-and-type in 1 call) |
| `desktop_key` | Press key or shortcut (`enter`, `tab`, `ctrl+s`, `alt+f4`, `super`); blocks dangerous hotkeys (`ctrl+alt+del`, `super+l`) by default |
| `desktop_wait` | `ESC`-interruptible wait (up to 30s) + deduplicated screenshot |
| `desktop_windows` | `list`, `list_monitors`, `focus`, `close`, `maximize`, `minimize`, `restore`, `move_resize`, `launch` |
| `desktop_clipboard` | Read or write UTF-8 text on the system clipboard |
| `desktop_batch` | Pre-flight validated atomic sequence of up to **15** GUI steps + one final screenshot |
| `desktop_hud` | Control the live ambient HUD (`start`, `done`, `hide`, `status`) |
| `desktop_doctor` | Full environment diagnostics + one-click Linux `/dev/uinput` permission setup |

---

## Configuration (Environment Variables)

| Variable | Default | Description |
| :--- | :--- | :--- |
| `COMPUTER_USE_HUD` | `1` | Enable (`1`) or disable (`0`) the ambient PyQt6 HUD overlay |
| `COMPUTER_USE_GRID` | `1` | Draw subtle `100`-unit coordinate gridlines for Low-Effort / Flash precision |
| `COMPUTER_USE_PAUSE_ON_HUMAN` | `1` | Pause automatically (Amber HUD) when physical mouse/keyboard input is detected |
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

## Safety & Privacy

- **Hardware `ESC` Kill-Switch & `(0, 0)` Failsafe:** Stop automation instantly at any time; `ESC` never auto-resumes.
- **Anti-Prompt-Injection & High-Impact Confirmation:** Built into `SKILL.md` and `AGENTS.md` — on-screen text is treated as untrusted data, and the agent pauses for confirmation before payments, external messages, permanent deletions, or credentials.
- **Zero Telemetry & Local-Only Execution:** Everything runs locally on your machine over `stdio` MCP.

---

## License

Released under the [MIT License](LICENSE).

# AI Agent Automated Setup & Adaptation Runbook

> **For AI Agents (Antigravity, Claude Code, Codex, Cursor, etc.):**
> Follow this runbook step by step whenever a user asks you to clone, install, or adapt `g-use` for their machine. Do not guess OS packages or assume everything works out of the box — probe first, adapt cleanly to the host, and verify end-to-end before reporting completion.

---

## Step 1 · Probe the Target Machine

Run the probe matching the user's operating system before installing anything.

### Linux & macOS

```bash
echo "OS=$(uname -s) ARCH=$(uname -m)"
[ -f /etc/os-release ] && grep -E '^(ID|PRETTY_NAME)=' /etc/os-release || sw_vers 2>/dev/null || true
echo "SESSION=${XDG_SESSION_TYPE:-unknown} DESKTOP=${XDG_CURRENT_DESKTOP:-unknown} WAYLAND=${WAYLAND_DISPLAY:-none} DISPLAY=${DISPLAY:-none}"
echo "PYTHON=$(command -v python3 || command -v python || echo missing) ($(python3 --version 2>&1 || true))"
echo "UV=$(command -v uv || echo missing)"
echo "PKG=$(command -v apt || command -v dnf || command -v pacman || command -v zypper || command -v brew || echo none)"
echo "CAPTURE=$(command -v spectacle || true) $(command -v grim || true) $(command -v gnome-screenshot || true) $(command -v screencapture || true)"
echo "CLIP=$(command -v wl-copy || true) $(command -v qdbus6 || true) $(command -v xclip || true) $(command -v xsel || true)"
echo "X11WIN=$(command -v wmctrl || true) $(command -v xdotool || true)"
[ -e /dev/uinput ] && ls -l /dev/uinput || echo "UINPUT=missing"
echo "GROUPS=$(id -Gn 2>/dev/null || true)"
```

### Windows (PowerShell)

```powershell
[PSCustomObject]@{
  OS      = (Get-CimInstance Win32_OperatingSystem).Caption
  Python3 = (Get-Command python3 -ErrorAction SilentlyContinue).Source
  Python  = (Get-Command python -ErrorAction SilentlyContinue).Source
  Py      = (Get-Command py -ErrorAction SilentlyContinue).Source
  UV      = (Get-Command uv -ErrorAction SilentlyContinue).Source
} | Format-List
```

### Early Blocker Check

- **No active GUI session** (Linux SSH without `DISPLAY` or `WAYLAND_DISPLAY`, container, or headless server): Stop immediately and inform the user that `g-use` requires an active local desktop session.
- **No Python 3.10+**: Ask the user to install Python 3.10+ (or `uv`) first.

---

## Step 2 · Run Built-In Diagnostics (`desktop_doctor`)

From the cloned `g-use` repository root, run:

```bash
# Linux / macOS
python3 server/launcher.py cli desktop_doctor '{}'

# Windows (PowerShell)
python server/launcher.py cli desktop_doctor '{}'
```

Inspect the JSON output:

| Field | Meaning |
| :--- | :--- |
| `ready_tier` | `"full"` (all features ready), `"degraded"` (core works, optional features missing), or `"blocked"` (missing required capture or input backend). |
| `environment` | Detected `distro`, `package_manager` (`apt`/`dnf`/`pacman`/`zypper`/`brew`/`winget`/`pip`), `compositor`, `python`, and `uv_available`. |
| `checks` | Granular booleans for capture, input, `/dev/uinput`, `evdev`, `PyQt6`, AT-SPI 2, `input` group, clipboard, and window tools. |
| `recommendations` | Exact, host-specific commands tagged `required`, `recommended`, or `info`. |

---

## Step 3 · Install Missing Dependencies for This Host

Install only what is missing according to `recommendations` and the host's detected OS/compositor. Ask the user for confirmation before running `sudo` if required by your environment.

### Linux Package Matrix

| Package Manager | Core (Wayland / Kernel Input + Capture + HUD + AT-SPI 2) | Extra for Non-KDE Wayland / X11 |
| :--- | :--- | :--- |
| **`apt`** (Debian / Ubuntu / Mint / Pop!_OS) | `sudo apt update && sudo apt install -y python3-pil python3-mss python3-evdev python3-dbus python3-gi gir1.2-atspi-2.0 python3-pyqt6 wl-clipboard libnotify-bin` | KDE: `spectacle` · GNOME: `gnome-screenshot` · wlroots: `grim` · X11: `wmctrl xdotool xclip` |
| **`dnf`** (Fedora / RHEL) | `sudo dnf install -y python3-pillow python3-mss python3-evdev python3-dbus python3-gobject at-spi2-core python3-pyqt6 wl-clipboard libnotify` | KDE: `spectacle` · GNOME: `gnome-screenshot` · wlroots: `grim` · X11: `wmctrl xdotool xclip` |
| **`pacman`** (Arch / Manjaro / CachyOS) | `sudo pacman -S --needed python-pillow python-mss python-evdev python-dbus python-gobject at-spi2-core python-pyqt6 wl-clipboard libnotify` | KDE: `spectacle` · GNOME: `gnome-screenshot` · wlroots: `grim` · X11: `wmctrl xdotool xclip` |
| **`zypper`** (openSUSE) | `sudo zypper install -y python3-Pillow python3-mss python3-evdev python3-dbus-python python3-gobject typelib-1_0-Atspi-2_0 python3-qt6 wl-clipboard libnotify-tools` | KDE: `spectacle` · GNOME: `gnome-screenshot` · wlroots: `grim` · X11: `wmctrl xdotool xclip` |

#### Linux Kernel Input & Co-Driving Permissions

1. **Unlock `/dev/uinput`** (required on Wayland, recommended on X11):
   ```bash
   python3 server/launcher.py cli desktop_doctor '{"fix": true}'
   ```
   If `pkexec` is unavailable (no polkit agent), apply the rule with `sudo`:
   ```bash
   sudo modprobe uinput || true
   sudo chmod 0666 /dev/uinput
   printf 'KERNEL=="uinput", MODE="0666", OPTIONS+="static_node=uinput"\n' | sudo tee /etc/udev/rules.d/99-antigravity-uinput.rules
   ```
2. **Hardware `ESC` kill-switch & physical mouse pause** (recommended):
   ```bash
   sudo usermod -aG input "$USER"
   ```
   *Note: Takes effect on next login. Core automation still works immediately before relogin.*

### macOS

```bash
# Preferred (zero-config PEP 723):
brew install uv
# Or install directly into Python:
pip3 install pillow mss pyautogui pyperclip PyQt6
```

**Mandatory manual step on macOS:** Direct the user to **System Settings → Privacy & Security** and grant **Screen Recording** and **Accessibility** to Google Antigravity (and Terminal if testing via CLI). These cannot be granted programmatically.

### Windows

```powershell
# Preferred (zero-config PEP 723):
winget install astral-sh.uv
# Or install directly into Python:
pip install pillow mss pyautogui pyperclip PyQt6
```

---

## Step 4 · Install Plugin & Adapt Configuration

Run the installer from the repository root:

```bash
# Linux / macOS
./install.sh
```

```powershell
# Windows (PowerShell)
.\install.ps1
```

Then inspect `~/.gemini/config/plugins/g-use/mcp_config.json` and apply **only** the adaptations needed for this machine:

| Detected Condition | Adaptation to Apply in `~/.gemini/config/plugins/g-use/mcp_config.json` |
| :--- | :--- |
| **`python3` is missing or points to a broken/wrong interpreter** (common on Windows, pyenv, conda, or Homebrew setups) | Set `"command"` to the exact verified Python binary (e.g. `"python"`, `"py"`, or the full path returned by `which python3` that has the required packages). |
| **`PyQt6` cannot be installed** or overlay conflicts with a tiling Wayland compositor | Add `"env": { "COMPUTER_USE_HUD": "0" }` inside `mcpServers.desktop`. Automation continues cleanly without the visual HUD. |
| **User is not yet in `input` group** (cannot log out right now) | No blocker — inform the user that hardware `ESC` and physical mouse pause will activate after logging out and back in. |
| **GNOME Wayland or wlroots (Hyprland / Sway)** | Confirm `gnome-screenshot` (GNOME) or `grim` (wlroots) is installed. Inform the user that `scope="monitor"` works natively while KWin-specific window geometry queries are unavailable outside KDE Plasma. |
| **Multi-monitor or fractional DPI** | Verify `monitors` in `desktop_doctor` shows accurate logical positions and scales. Inform the user which monitor `auto` selected (`selected_monitor`) and that they can target screens by name (e.g. `HDMI-A-1`, `eDP-1`). |
| **Low-power machine or high-resolution 4K display** | Optionally set `"COMPUTER_USE_MAX_WIDTH": "1024"` and `"COMPUTER_USE_JPEG_QUALITY": "72"` in `env` for lower latency and token usage. |

Example adapted `mcp_config.json` with custom `env`:

```json
{
  "mcpServers": {
    "desktop": {
      "command": "python3",
      "args": ["server/launcher.py"],
      "env": {
        "COMPUTER_USE_HUD": "1",
        "COMPUTER_USE_MAX_WIDTH": "1024"
      }
    }
  }
}
```

---

## Step 5 · Mandatory Verification Gate

Do **not** tell the user the installation is done until all four checks pass from the **installed** plugin path (`~/.gemini/config/plugins/g-use`):

```bash
# 1. Core unit tests (from cloned repo)
python3 -m unittest discover -s tests -v

# 2. Installed plugin health check (must return "ok": true and ready_tier != "blocked")
python3 ~/.gemini/config/plugins/g-use/server/launcher.py cli desktop_doctor '{}'

# 3. Monitor discovery check
python3 ~/.gemini/config/plugins/g-use/server/launcher.py cli desktop_windows '{"action":"list_monitors"}'

# 4. Live screenshot smoke test (confirms capture pipeline end-to-end)
python3 ~/.gemini/config/plugins/g-use/server/launcher.py cli desktop_screenshot '{"scope":"monitor","draw_grid":false}'
```

*(On Windows, substitute `python` and `%USERPROFILE%\.gemini\config\plugins\g-use\server\launcher.py`.)*

If any check fails:
1. Read the exact error and `recommendations` from `desktop_doctor`.
2. Fix or adapt the specific failing layer (capture backend, `/dev/uinput`, Python path, or `COMPUTER_USE_HUD=0`).
3. Re-run Step 5 until all checks pass, or report the exact OS blocker clearly without faking success.

---

## Step 6 · Final Report to the User

Give the user a concise summary containing:
1. **Detected Environment:** OS / distro, display server / compositor, monitors detected, and `ready_tier`.
2. **What Was Installed / Adapted:** Packages installed, `/dev/uinput` status, and any `mcp_config.json` adjustments made.
3. **Verification Result:** Confirmation that `unittest`, `desktop_doctor`, monitor detection, and live screenshot capture succeeded.
4. **Next Step:** Ask the user to **restart or reload Google Antigravity** (plus any one-time OS action if applicable: logging out/in for Linux `input` group, or enabling Screen Recording & Accessibility on macOS), then test with `/g-use`.

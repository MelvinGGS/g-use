$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$TargetDir = Join-Path $env:USERPROFILE ".gemini\config\plugins\g-use"

Write-Host "==> Installing g-use plugin into $TargetDir"
New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null

foreach ($item in @("plugin.json", "mcp_config.json", "assets", "rules", "skills", "server")) {
    Copy-Item -Path (Join-Path $ScriptDir $item) -Destination $TargetDir -Recurse -Force
}

# On Windows, prefer `python` / `py` if `python3` is not mapped
$mcpPath = Join-Path $TargetDir "mcp_config.json"
if (-not (Get-Command python3 -ErrorAction SilentlyContinue)) {
    $cmd = if (Get-Command python -ErrorAction SilentlyContinue) { "python" } else { "py" }
    $cfg = Get-Content $mcpPath -Raw | ConvertFrom-Json
    $cfg.mcpServers.desktop.command = $cmd
    $cfg | ConvertTo-Json -Depth 5 | Set-Content -Path $mcpPath -Encoding UTF8
}

Write-Host "==> g-use installed cleanly."
Write-Host ""
Write-Host "Tip: Install 'uv' (https://docs.astral.sh/uv/) or Python packages 'pillow mss pyautogui pyperclip' for zero-config startup."
Write-Host "Optional HUD: 'pip install PyQt6' enables the glowing monitor border overlay."
Write-Host "Next step: Restart Google Antigravity and invoke /g-use."

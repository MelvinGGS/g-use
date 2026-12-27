$ErrorActionPreference = "Stop"

$TargetDir = Join-Path $env:USERPROFILE ".gemini\config\plugins\g-use"
if (Test-Path $TargetDir) {
    Remove-Item -Recurse -Force $TargetDir
    Write-Host "==> Removed $TargetDir"
} else {
    Write-Host "==> g-use is not installed at $TargetDir"
}
Write-Host "Restart Google Antigravity to finish unloading the plugin."

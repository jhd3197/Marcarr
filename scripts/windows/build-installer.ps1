<#
.SYNOPSIS
  Wrap a portable Windows tree in an Inno Setup installer.

  ISCC hits Windows MAX_PATH (260) when the source tree lives under a long
  branch/version asset name. Files are staged under a short path (C:\b or
  $env:RUNNER_TEMP\b), compiled with a short output name, then copied to the
  full asset name.
#>
param(
    [Parameter(Mandatory)][string]$SourceDir,
    [Parameter(Mandatory)][string]$Version,
    [Parameter(Mandatory)][string]$AppName,
    [string]$AppBranch = "main",
    [string]$Out = "",
    [string]$AppId = "",
    [string]$Launcher = "",
    [string]$PublisherUrl = "",
    [string]$Iss = ""
)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Iss) { $Iss = Join-Path $here "installer.iss" }
if (-not $Launcher) { $Launcher = if ($env:LAUNCHER) { $env:LAUNCHER } else { "$AppName.bat" } }
if (-not $PublisherUrl) { $PublisherUrl = if ($env:PUBLISHER_URL) { $env:PUBLISHER_URL } else { "https://github.com/jhd3197/$($AppName.ToLower())" } }
if (-not $AppId) {
    if ($env:INSTALLER_APP_ID) { $AppId = $env:INSTALLER_APP_ID }
    elseif ($AppName -eq "Marcarr") { $AppId = "{7e4d19c8-3a6a-4e2b-9c1f-2b8a0d4e6f31}" }
    else {
        # Deterministic GUID so upgrades stay stable without a Marcarr-specific id.
        $md5 = [System.Security.Cryptography.MD5]::Create()
        $bytes = $md5.ComputeHash([Text.Encoding]::UTF8.GetBytes("marcarr-installer:$AppName"))
        $hex = [BitConverter]::ToString($bytes).Replace("-", "").ToLower()
        $AppId = "{$($hex.Substring(0,8))-$($hex.Substring(8,4))-4$($hex.Substring(13,3))-a$($hex.Substring(17,3))-$($hex.Substring(20,12))}"
    }
}
$SourceDir = (Resolve-Path $SourceDir).Path
if (-not $Out) { $Out = Split-Path $SourceDir -Parent }
New-Item -ItemType Directory -Force $Out | Out-Null
$Out = (Resolve-Path $Out).Path

$iscc = @(
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles}\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup (ISCC.exe) is not installed" }

# Prefer C:\b (3 chars) on GitHub-hosted Windows runners; fall back to a
# short directory under RUNNER_TEMP / TEMP.
$stageRoot = $null
foreach ($candidate in @("C:\b", (Join-Path ($env:RUNNER_TEMP) "b"), (Join-Path ($env:TEMP) "b"))) {
    if (-not $candidate) { continue }
    try {
        New-Item -ItemType Directory -Force $candidate | Out-Null
        $stageRoot = (Resolve-Path $candidate).Path
        break
    } catch { }
}
if (-not $stageRoot) { throw "could not create a short staging directory for Inno Setup" }

$stageSrc = Join-Path $stageRoot "s"
$stageOut = Join-Path $stageRoot "o"
if (Test-Path $stageSrc) { Remove-Item -Recurse -Force $stageSrc }
if (Test-Path $stageOut) { Remove-Item -Recurse -Force $stageOut }
New-Item -ItemType Directory -Force $stageSrc, $stageOut | Out-Null
Write-Host "Staging installer sources at $stageSrc (from $SourceDir) to stay under MAX_PATH"
Copy-Item -Path (Join-Path $SourceDir "*") -Destination $stageSrc -Recurse -Force

# Short output name during compile; rename to the full asset name afterwards.
$shortName = "i"
$defines = @(
    "/DAppName=$AppName",
    "/DAppVersion=$Version",
    "/DAppBranch=$AppBranch",
    "/DSourceDir=$stageSrc",
    "/DOutputDir=$stageOut",
    "/DOutputBaseFilename=$shortName",
    "/DAppId={{$($AppId.TrimStart('{'))}",
    "/DLauncher=$Launcher",
    "/DPublisherUrl=$PublisherUrl"
)
try {
    & $iscc $defines $Iss
    if ($LASTEXITCODE) { throw "ISCC failed" }

    $built = Join-Path $stageOut "$shortName.exe"
    if (-not (Test-Path $built)) { throw "expected installer $built" }

    $stem = "$AppName.$AppBranch.$Version.win-x64-installer"
    $exe = Join-Path $Out "$stem.exe"
    Copy-Item -Force $built $exe
} finally {
    Remove-Item -Recurse -Force $stageRoot -ErrorAction SilentlyContinue
}

$hash = (Get-FileHash $exe -Algorithm SHA256).Hash.ToLower()
# LF-only, no BOM: the release job checks these with sha256sum on Linux.
[System.IO.File]::WriteAllText((Join-Path (Resolve-Path $Out) "$stem.exe.sha256"), "$hash  $stem.exe`n", [System.Text.Encoding]::ASCII)
Write-Host "Built $exe ($([math]::Round((Get-Item $exe).Length / 1MB)) MB)"

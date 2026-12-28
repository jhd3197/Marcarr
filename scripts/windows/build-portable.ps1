<#
.SYNOPSIS
  Build the portable Windows bundle: embedded Python + the app wheel + ffmpeg + a launcher.
.EXAMPLE
  .\scripts\windows\build-portable.ps1 -Wheel dist\marcarr-0.1.1-py3-none-any.whl -Version 0.1.1
  # -> dist-win\Marcarr-0.1.1-windows-x64\   (and the .zip next to it)
#>
param(
    [Parameter(Mandatory)][string]$Wheel,
    [Parameter(Mandatory)][string]$Version,
    [string]$Out = "dist-win",
    [string]$PythonVersion = "3.12.8",
    # When set, the zip and the folder inside it use this stem
    # (e.g. Marcarr.main.0.3.3.win-x64). Default keeps the historical
    # Marcarr-<version>-windows-x64 name used by CI.
    [string]$AssetStem = "",
    [string]$AppName = "",
    [string]$PackageName = "",
    [string]$PythonModule = "",
    # Explicit empty string means no extras. Omitted falls back to $env:EXTRAS,
    # then to "all" so local Marcarr CI keeps working.
    [string]$Extras,
    [string]$DefaultPort = "",
    [string]$SourceRoot = "",
    [string]$Launcher = "",
    [string]$ConfigPrefix = "",
    # Env var the launcher sets for the data folder. Default <PYTHON_MODULE upper>_DATA_DIR.
    [string]$DataDirEnv = ""
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # Invoke-WebRequest is far faster without the progress bar
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not $AppName) { $AppName = if ($env:APP_NAME) { $env:APP_NAME } else { "Marcarr" } }
if (-not $PackageName) { $PackageName = if ($env:PACKAGE_NAME) { $env:PACKAGE_NAME } else { $AppName.ToLower() } }
if (-not $PythonModule) { $PythonModule = if ($env:PYTHON_MODULE) { $env:PYTHON_MODULE } else { $PackageName } }
if (-not $DefaultPort) { $DefaultPort = if ($env:DEFAULT_PORT) { $env:DEFAULT_PORT } else { "7470" } }
if (-not $ConfigPrefix) {
    if ($env:CONFIG_PREFIX) { $ConfigPrefix = $env:CONFIG_PREFIX }
    else { $ConfigPrefix = ($PackageName.ToUpper() -replace '-', '_') }
}
if (-not $SourceRoot) {
    $SourceRoot = if ($env:PROJECT_DIR) { $env:PROJECT_DIR } elseif ($env:ROOT_DIR) { $env:ROOT_DIR } else { (Get-Location).Path }
}
$SourceRoot = (Resolve-Path $SourceRoot).Path
if (-not $DataDirEnv) {
    if ($env:DATA_DIR_ENV) { $DataDirEnv = $env:DATA_DIR_ENV }
    else {
        $mod = if ($PythonModule) { $PythonModule } else { $PackageName }
        $DataDirEnv = "$(($mod.ToUpper() -replace '-', '_'))_DATA_DIR"
    }
}
if ($DataDirEnv -notmatch '^[A-Za-z_][A-Za-z0-9_]*$') { throw "DataDirEnv must be an environment variable name" }

# Unset -> all. An explicit parameter or an env var (including empty) wins.
if ($PSBoundParameters.ContainsKey('Extras')) {
    $extrasVal = $Extras
} elseif ($null -ne $env:EXTRAS) {
    $extrasVal = $env:EXTRAS
} else {
    $extrasVal = "all"
}
$extrasSuffix = if ($extrasVal) { "[$extrasVal]" } else { "" }

$wheelPath = (Resolve-Path $Wheel).Path
$name = if ($AssetStem) { $AssetStem } else { "$AppName-$Version-windows-x64" }
New-Item -ItemType Directory -Force $Out | Out-Null
$outAbs = (Resolve-Path $Out).Path
$root = Join-Path $outAbs $name
$tmp = Join-Path $outAbs "_dl"
if (Test-Path $root) { Remove-Item -Recurse -Force $root }
New-Item -ItemType Directory -Force $root, $tmp | Out-Null

# Embedded Python, with site-packages switched on so pip works.
$pyDir = Join-Path $root "python"
Invoke-WebRequest "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip" -OutFile "$tmp\python.zip"
Expand-Archive "$tmp\python.zip" -DestinationPath $pyDir
$pth = Get-ChildItem $pyDir -Filter "python*._pth" | Select-Object -First 1
(Get-Content $pth.FullName) -replace '^#\s*import site', 'import site' | Set-Content $pth.FullName
$py = Join-Path $pyDir "python.exe"
Invoke-WebRequest "https://bootstrap.pypa.io/get-pip.py" -OutFile "$tmp\get-pip.py"
& $py "$tmp\get-pip.py" --no-warn-script-location --disable-pip-version-check
if ($LASTEXITCODE) { throw "get-pip failed" }
& $py -m pip install --no-warn-script-location --disable-pip-version-check "${wheelPath}${extrasSuffix}"
if ($LASTEXITCODE) { throw "installing $PackageName failed" }

# ffmpeg and ffprobe, pinned with the other toolchains in scripts\standalone\versions.env.
$pins = @{}
foreach ($line in Get-Content (Join-Path $here "..\standalone\versions.env")) {
    if ($line -match '^([A-Z0-9_]+)=(.*)$') { $pins[$Matches[1]] = $Matches[2].Trim() }
}
try { Invoke-WebRequest $pins.FFMPEG_WIN64_URL -OutFile "$tmp\ffmpeg.zip" }
catch { throw "could not download $($pins.FFMPEG_WIN64_URL) (pinned in versions.env; BtbN deletes builds after two years): $_" }
$ffHash = (Get-FileHash "$tmp\ffmpeg.zip" -Algorithm SHA256).Hash.ToLower()
if ($ffHash -ne $pins.FFMPEG_WIN64_SHA256) {
    throw "sha256 mismatch for ffmpeg: got $ffHash, versions.env has $($pins.FFMPEG_WIN64_SHA256)"
}
Expand-Archive "$tmp\ffmpeg.zip" -DestinationPath "$tmp\ffmpeg"
$ff = Get-ChildItem "$tmp\ffmpeg" -Directory | Select-Object -First 1
New-Item -ItemType Directory -Force (Join-Path $root "ffmpeg") | Out-Null
Copy-Item (Join-Path $ff.FullName "bin\ffmpeg.exe"), (Join-Path $ff.FullName "bin\ffprobe.exe") (Join-Path $root "ffmpeg")
Copy-Item (Join-Path $ff.FullName "LICENSE.txt") (Join-Path $root "ffmpeg\LICENSE.txt")

$launcherName = if ($Launcher) { $Launcher } elseif ($env:LAUNCHER) { $env:LAUNCHER } else { "$AppName.bat" }
$bat = @"
@echo off
rem $AppName, portable: everything it needs is in this folder.
rem Settings and data live in the "config" folder next to this file.
setlocal
set "HERE=%~dp0"
set "PATH=%HERE%ffmpeg;%PATH%"
set "${ConfigPrefix}_CONFIG=%HERE%config\config.yaml"
if not defined $DataDirEnv set "$DataDirEnv=%HERE%config\data"
if not exist "%HERE%config" mkdir "%HERE%config"
echo $AppName is starting on http://127.0.0.1:$DefaultPort (close this window to stop it).
start "" /b cmd /c "timeout /t 5 /nobreak >nul & start http://127.0.0.1:$DefaultPort"
"%HERE%python\python.exe" -I -m $PythonModule %*
echo.
echo $AppName stopped.
pause
"@
Set-Content -Path (Join-Path $root $launcherName) -Value $bat -Encoding ASCII

$readme = @"
$AppName for Windows (portable)
==============================

1. Unzip this folder anywhere you can write to (not Program Files).
2. Double-click $launcherName. Your browser opens http://127.0.0.1:$DefaultPort.
3. Close the window to stop it.

Your settings and data are in the "config" folder here. To update, unzip the new version over a new
folder and copy "config" across.

Other commands, from a Command Prompt in this folder:
  $launcherName --help

The "python" folder is an embedded Python with $AppName installed; "ffmpeg" holds ffmpeg and ffprobe
(a GPL build from https://github.com/BtbN/FFmpeg-Builds, its license is in ffmpeg\LICENSE.txt).
"@
Set-Content -Path (Join-Path $root "README.txt") -Value $readme -Encoding ASCII

$licenseSrc = Join-Path $SourceRoot "LICENSE"
if (-not (Test-Path $licenseSrc)) { $licenseSrc = Join-Path $SourceRoot "LICENSE.txt" }
if (Test-Path $licenseSrc) {
    Copy-Item $licenseSrc (Join-Path $root "LICENSE.txt")
} else {
    Set-Content -Path (Join-Path $root "LICENSE.txt") -Value "See the project repository for the license." -Encoding ASCII
}
Remove-Item -Recurse -Force $tmp

$zip = Join-Path $outAbs "$name.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path $root -DestinationPath $zip -CompressionLevel Optimal
$hash = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
# LF-only, no BOM: the release job checks these with sha256sum on Linux.
[System.IO.File]::WriteAllText("$zip.sha256", "$hash  $name.zip`n", [System.Text.Encoding]::ASCII)
Write-Host "Built $zip ($([math]::Round((Get-Item $zip).Length / 1MB)) MB)"

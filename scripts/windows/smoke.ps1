<#
.SYNOPSIS
  Check a built portable bundle: it runs, imports its dependencies, makes a tiny video with its
  ffmpeg, passes the app's own smoke script (optional) and serves the UI.
#>
param(
    [Parameter(Mandatory)][string]$Root,
    [int]$Port = 7471,
    [string]$PythonModule = "",
    [string]$HealthPath = "",
    [string]$SmokeImports = "",
    [string]$ConfigPrefix = "",
    [string]$PackageName = "",
    [string]$DataDirEnv = "",
    # A Python file of the app, relative to $env:PROJECT_DIR. Run with the bundled Python;
    # $env:SMOKE_DIR is an empty folder for what it makes.
    [string]$SmokeScript = "",
    [switch]$SkipUi,
    [switch]$SkipConfig
)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path $Root).Path
if (-not $PythonModule) { $PythonModule = if ($env:PYTHON_MODULE) { $env:PYTHON_MODULE } else { "marcarr" } }
if (-not $HealthPath) { $HealthPath = if ($env:HEALTH_PATH) { $env:HEALTH_PATH } else { "/api/v1/health" } }
if (-not $SmokeImports) { $SmokeImports = if ($env:SMOKE_IMPORTS) { $env:SMOKE_IMPORTS } else { "" } }
if (-not $SmokeScript) { $SmokeScript = "$env:SMOKE_SCRIPT" }
if ($SmokeScript) {
    if (-not [IO.Path]::IsPathRooted($SmokeScript)) {
        $SmokeScript = Join-Path $(if ($env:PROJECT_DIR) { $env:PROJECT_DIR } else { "." }) $SmokeScript
    }
    if (-not (Test-Path $SmokeScript -PathType Leaf)) { throw "the smoke script $SmokeScript does not exist" }
    $SmokeScript = (Resolve-Path $SmokeScript).Path
}
if (-not $PackageName) { $PackageName = if ($env:PACKAGE_NAME) { $env:PACKAGE_NAME } else { $PythonModule } }
if (-not $ConfigPrefix) {
    if ($env:CONFIG_PREFIX) { $ConfigPrefix = $env:CONFIG_PREFIX }
    else { $ConfigPrefix = ($PackageName.ToUpper() -replace '-', '_') }
}
$checkUi = if ($SkipUi) { $false } elseif ($env:CHECK_UI -eq "0") { $false } else { $true }
$expectConfig = if ($SkipConfig) { $false } elseif ($env:EXPECT_CONFIG -in @("0", "false", "False", "no")) { $false } else { $true }
if (-not $DataDirEnv) {
    if ($env:DATA_DIR_ENV) { $DataDirEnv = $env:DATA_DIR_ENV }
    else {
        $mod = if ($PythonModule) { $PythonModule } else { $PackageName }
        $DataDirEnv = "$(($mod.ToUpper() -replace '-', '_'))_DATA_DIR"
    }
}
if ($DataDirEnv -notmatch '^[A-Za-z_][A-Za-z0-9_]*$') { throw "DataDirEnv must be an environment variable name" }

$py = Join-Path $Root "python\python.exe"
$env:PATH = "$Root\ffmpeg;$env:PATH"
$configFile = Join-Path $env:TEMP "$PythonModule-smoke\config.yaml"
$dataDir = Join-Path $env:TEMP "$PythonModule-smoke\data"
Set-Item -Path "Env:${ConfigPrefix}_CONFIG" -Value $configFile
Set-Item -Path "Env:$DataDirEnv" -Value $dataDir
Remove-Item -Recurse -Force (Split-Path $configFile) -ErrorAction SilentlyContinue
# Run from the extracted app folder, so relative config paths resolve like a real install.
Set-Location $Root

& $py -I -m $PythonModule --version
if ($LASTEXITCODE) { throw "$PythonModule --version failed" }
$importList = $PythonModule
if ($SmokeImports) {
    $extra = ($SmokeImports -split '[, ]+' | Where-Object { $_ }) -join ", "
    if ($extra) { $importList = "$PythonModule, $extra" }
}
& $py -I -c "import $importList; print('imports ok')"
if ($LASTEXITCODE) { throw "an import failed" }
& "$Root\ffmpeg\ffmpeg.exe" -version | Select-Object -First 1
if ($LASTEXITCODE) { throw "ffmpeg does not run" }
& "$Root\ffmpeg\ffprobe.exe" -version | Select-Object -First 1
if ($LASTEXITCODE) { throw "ffprobe does not run" }
& $py -I (Join-Path $PSScriptRoot "..\standalone\ffmpeg-smoke.py") "$Root\ffmpeg"
if ($LASTEXITCODE) { throw "ffmpeg cannot make a video" }

if ($SmokeScript) {
    # Its own config and data folder: the server checks below need a first start.
    $appTmp = Join-Path $env:TEMP "$PythonModule-smoke-app"
    Remove-Item -Recurse -Force $appTmp -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force "$appTmp\app", "$appTmp\files" | Out-Null
    Set-Item -Path "Env:${ConfigPrefix}_CONFIG" -Value "$appTmp\app\config.yaml"
    Set-Item -Path "Env:$DataDirEnv" -Value "$appTmp\app\data"
    $env:SMOKE_DIR = "$appTmp\files"
    & $py -I $SmokeScript
    if ($LASTEXITCODE) { throw "the smoke script $SmokeScript failed" }
    Write-Host "smoke script ok: $SmokeScript"
    Set-Item -Path "Env:${ConfigPrefix}_CONFIG" -Value $configFile
    Set-Item -Path "Env:$DataDirEnv" -Value $dataDir
}

$log = Join-Path $env:TEMP "$PythonModule-smoke.log"
$proc = Start-Process $py -ArgumentList "-I", "-m", $PythonModule, "serve", "--host", "127.0.0.1", "--port", $Port -PassThru -WorkingDirectory $Root `
    -RedirectStandardOutput $log -RedirectStandardError "$log.err"
try {
    $status = $null
    for ($i = 0; $i -lt 60 -and -not $status; $i++) {
        Start-Sleep -Seconds 1
        if ($proc.HasExited) { throw "$PythonModule exited early (code $($proc.ExitCode))" }
        try { $status = Invoke-RestMethod "http://127.0.0.1:$Port$HealthPath" -TimeoutSec 3 } catch { }
    }
    if (-not $status) { throw "the API did not come up at $HealthPath" }
    Write-Host "health: $($status | ConvertTo-Json -Compress)"
    if (-not (Test-Path $dataDir)) { throw "expected the app to use `$env:$DataDirEnv and create $dataDir" }
    Write-Host "data dir created via `$env:${DataDirEnv}: $dataDir"
    $reported = $null
    if ($status -is [System.Management.Automation.PSObject] -or $status -is [hashtable]) {
        $reported = $status.data_dir
    }
    if ($reported -and "$reported" -ne "$dataDir") {
        throw "health data_dir was $reported, expected `$env:${DataDirEnv}=$dataDir"
    }
    if ($checkUi) {
        $page = Invoke-WebRequest "http://127.0.0.1:$Port/" -UseBasicParsing
        if ($page.Content -notmatch 'id="root"') { throw "the web UI is not served" }
    }
    if ($expectConfig -and -not (Test-Path $configFile)) { throw "config.yaml was not created" }
    Write-Host "smoke ok"
} finally {
    if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
    if (Test-Path "$log.err") { Get-Content "$log.err" -Tail 15 }
}

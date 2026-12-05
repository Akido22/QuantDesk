#Requires -Version 5.1
<#
.SYNOPSIS
    Start QuantDesk for local development: API + worker + Vite (Windows).

.DESCRIPTION
    Everything runs natively: no Docker, no Redis, no server database
    (SPEC 3/R6-R7, ADR-001). The script is idempotent: on the first run it
    creates .venv, installs dependencies, generates .env with a random
    QUANTDESK_SECRET_KEY and starts three processes.

    Logs:
      logs/api.log        uvicorn / FastAPI
      logs/worker.log     huey consumer + worker heartbeat
      logs/vite.log       Vite dev server
      logs/*.err.log      stderr of each process

    Stop with Ctrl+C: every child process is terminated.

    This file is intentionally ASCII-only: Windows PowerShell 5.1 decodes
    BOM-less scripts as ANSI, and Russian text would break parsing.

.EXAMPLE
    .\run_dev.ps1

.EXAMPLE
    .\run_dev.ps1 -SkipInstall -ApiPort 8010 -WebPort 5174
#>
[CmdletBinding()]
param(
    [switch]$SkipInstall,
    [int]$ApiPort = 8000,
    [int]$WebPort = 5173,
    [int]$BridgePort = 6600,
    [switch]$Reload,
    [switch]$NoBridge,
    [string]$RepoRoot = $PSScriptRoot
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path -LiteralPath $RepoRoot).Path
$logsDir = Join-Path $repoRoot "logs"
$venvDir = Join-Path $repoRoot ".venv"
$pythonExe = Join-Path $venvDir "Scripts\python.exe"
$frontendDir = Join-Path $repoRoot "frontend"

function Write-Step {
    param([string]$Message)
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Quote-Argument {
    param([string]$Value)
    if ($Value -match '\s') {
        return '"' + $Value + '"'
    }
    return $Value
}

function Test-PortFree {
    param([int]$Port)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $client.Connect("127.0.0.1", $Port)
        return $false
    }
    catch {
        return $true
    }
    finally {
        $client.Dispose()
    }
}

Set-Location -LiteralPath $repoRoot
New-Item -ItemType Directory -Force -Path $logsDir | Out-Null

# --- 1. .env ----------------------------------------------------------------
$envFile = Join-Path $repoRoot ".env"
if (-not (Test-Path -LiteralPath $envFile)) {
    Write-Step "Creating .env from .env.example"
    $templatePath = Join-Path $repoRoot ".env.example"
    $template = [System.IO.File]::ReadAllText($templatePath)
    $placeholder = "dev-only-insecure-secret-key-replace-me-32-chars"
    if (-not $template.Contains($placeholder)) {
        throw ".env.example does not contain the placeholder secret; update run_dev.ps1."
    }
    $random = New-Object System.Random
    $secret = -join (1..64 | ForEach-Object { '{0:x}' -f $random.Next(16) })
    $content = $template.Replace($placeholder, $secret)
    # UTF-8 without BOM: a BOM would become part of the first dotenv key.
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($envFile, $content, $utf8NoBom)
    Write-Host "    .env created. Admin credentials: QUANTDESK_ADMIN_* in .env" -ForegroundColor DarkGray
}

# --- 2. Python venv and dependencies ---------------------------------------
if (-not (Test-Path -LiteralPath $pythonExe)) {
    Write-Step "Creating virtual environment .venv"
    $launcher = Get-Command python -ErrorAction SilentlyContinue
    if ($null -eq $launcher) {
        throw "Python 3.12+ was not found in PATH. Install Python and retry."
    }
    & $launcher.Source -m venv $venvDir
    if ($LASTEXITCODE -ne 0) {
        throw "python -m venv failed with exit code $LASTEXITCODE"
    }
    & $pythonExe -m pip install --upgrade pip --quiet
}

if (-not $SkipInstall) {
    Write-Step "Installing Python dependencies (requirements-dev.txt)"
    & $pythonExe -m pip install -r (Join-Path $repoRoot "requirements-dev.txt") --quiet
    if ($LASTEXITCODE -ne 0) {
        throw "pip install failed with exit code $LASTEXITCODE"
    }
}

# --- 3. npm dependencies ---------------------------------------------------
if (-not (Test-Path -LiteralPath (Join-Path $frontendDir "node_modules"))) {
    if ($SkipInstall) {
        throw "frontend/node_modules is missing but -SkipInstall was given."
    }
    Write-Step "Installing npm dependencies"
    Push-Location -LiteralPath $frontendDir
    try {
        npm install --no-fund --no-audit
        if ($LASTEXITCODE -ne 0) {
            throw "npm install failed with exit code $LASTEXITCODE"
        }
    }
    finally {
        Pop-Location
    }
}

# --- 4. environment for child processes ------------------------------------
# backend/ provides the `app` package; the repo root provides worker/engine/sdk.
$env:PYTHONPATH = Join-Path $repoRoot "backend"
$env:PYTHONUNBUFFERED = "1"
$env:PYTHONIOENCODING = "utf-8"
$env:VITE_API_TARGET = "http://127.0.0.1:$ApiPort"
$env:QUANTDESK_MT5_BRIDGE_URL = "http://127.0.0.1:$BridgePort"

$ports = @($ApiPort, $WebPort)
if (-not $NoBridge) {
    $ports += $BridgePort
}
foreach ($port in $ports) {
    if (-not (Test-PortFree -Port $port)) {
        throw "Port $port is already in use. Stop the process or use -ApiPort/-WebPort/-BridgePort."
    }
}

$nodeCommand = Get-Command node -ErrorAction SilentlyContinue
if ($null -eq $nodeCommand) {
    throw "Node.js was not found in PATH. Node >= 22.12 is required by Vite 7."
}

# --- 5. start processes ----------------------------------------------------
$services = @()

function Start-Managed {
    param(
        [string]$Name,
        [string]$FilePath,
        [string[]]$Arguments,
        [string]$WorkingDirectory,
        [string]$StdOutFile,
        [string]$StdErrFile
    )
    $process = Start-Process -FilePath $FilePath `
        -ArgumentList $Arguments `
        -WorkingDirectory $WorkingDirectory `
        -RedirectStandardOutput $StdOutFile `
        -RedirectStandardError $StdErrFile `
        -NoNewWindow -PassThru
    Write-Host "    $Name (PID $($process.Id))" -ForegroundColor DarkGray
    return $process
}

Write-Step "Starting API, worker and Vite"
try {
    $apiArguments = @(
        "-m", "uvicorn", "app.main:create_app",
        "--factory", "--host", "127.0.0.1", "--port", "$ApiPort",
        "--log-level", "info"
    )
    if ($Reload) {
        $apiArguments += @(
            "--reload",
            "--reload-dir", (Quote-Argument (Join-Path $repoRoot "backend")),
            "--reload-dir", (Quote-Argument (Join-Path $repoRoot "worker"))
        )
    }
    $apiProcess = Start-Managed -Name "api" -FilePath $pythonExe -Arguments $apiArguments `
        -WorkingDirectory $repoRoot `
        -StdOutFile (Join-Path $logsDir "api.log") -StdErrFile (Join-Path $logsDir "api.err.log")
    $services += New-Object psobject -Property @{ Name = "api"; Process = $apiProcess }

    $workerProcess = Start-Managed -Name "worker" -FilePath $pythonExe `
        -Arguments @("-m", "worker.consumer") `
        -WorkingDirectory $repoRoot `
        -StdOutFile (Join-Path $logsDir "worker.log") -StdErrFile (Join-Path $logsDir "worker.err.log")
    $services += New-Object psobject -Property @{ Name = "worker"; Process = $workerProcess }

    if (-not $NoBridge) {
        # Separate process by design (SPEC 8): the app never imports MetaTrader5.
        # Without a terminal it still starts and reports terminal_available=false.
        $bridgeProcess = Start-Managed -Name "mt5_bridge" -FilePath $pythonExe `
            -Arguments @("-m", "mt5_bridge") `
            -WorkingDirectory $repoRoot `
            -StdOutFile (Join-Path $logsDir "mt5_bridge.log") `
            -StdErrFile (Join-Path $logsDir "mt5_bridge.err.log")
        $services += New-Object psobject -Property @{ Name = "mt5_bridge"; Process = $bridgeProcess }
    }

    $viteEntry = Join-Path $frontendDir "node_modules\vite\bin\vite.js"
    if (-not (Test-Path -LiteralPath $viteEntry)) {
        throw "Vite entry point not found: $viteEntry. Run npm install in frontend."
    }
    $viteProcess = Start-Managed -Name "vite" -FilePath $nodeCommand.Source `
        -Arguments @(
            (Quote-Argument $viteEntry),
            "--host", "127.0.0.1", "--port", "$WebPort", "--strictPort"
        ) `
        -WorkingDirectory $frontendDir `
        -StdOutFile (Join-Path $logsDir "vite.log") -StdErrFile (Join-Path $logsDir "vite.err.log")
    $services += New-Object psobject -Property @{ Name = "vite"; Process = $viteProcess }

    Write-Host ""
    Write-Host "  UI:    http://127.0.0.1:$WebPort" -ForegroundColor Green
    Write-Host "  API:   http://127.0.0.1:$ApiPort/docs" -ForegroundColor Green
    Write-Host "  Ready: http://127.0.0.1:$ApiPort/readyz" -ForegroundColor Green
    if (-not $NoBridge) {
        Write-Host "  MT5:   http://127.0.0.1:$BridgePort/healthz (bridge)" -ForegroundColor DarkGray
    }
    Write-Host "  Logs:  $logsDir" -ForegroundColor DarkGray
    Write-Host "  Ctrl+C stops everything." -ForegroundColor DarkGray
    Write-Host ""

    while ($true) {
        foreach ($service in $services) {
            if ($service.Process.HasExited) {
                throw "Process '$($service.Name)' exited with code $($service.Process.ExitCode). See logs/$($service.Name).err.log."
            }
        }
        Start-Sleep -Milliseconds 700
    }
}
finally {
    Write-Host ""
    Write-Step "Stopping processes"
    foreach ($service in $services) {
        $process = $service.Process
        if ($null -ne $process -and -not $process.HasExited) {
            # /T also stops children (needed for uvicorn --reload).
            & taskkill.exe /PID $process.Id /T /F 2>$null | Out-Null
            if ($LASTEXITCODE -ne 0) {
                Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
            }
        }
    }
    Write-Host "Done." -ForegroundColor DarkGray
}

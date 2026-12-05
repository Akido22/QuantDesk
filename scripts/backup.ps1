#Requires -Version 5.1
<#
.SYNOPSIS
    Back up QuantDesk: consistent SQLite snapshot (VACUUM INTO) + Parquet layers.

.DESCRIPTION
    SPEC 7 requires RPO <= 24h, RTO <= 1h. This script writes
    backups/<yyyyMMdd-HHmmss>/quantdesk.db plus copies of data/bronze and
    data/silver (Parquet is immutable, so a plain copy is consistent).

    Run it while the app is running: VACUUM INTO is transactionally safe.
    ASCII-only on purpose: Windows PowerShell 5.1 reads BOM-less scripts as ANSI.

.EXAMPLE
    .\scripts\backup.ps1
#>
[CmdletBinding()]
param(
    [string]$DataDir = "data",
    [string]$BackupRoot = "backups"
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$dataPath = Join-Path $repoRoot $DataDir
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$target = Join-Path $repoRoot (Join-Path $BackupRoot $stamp)
$databaseFile = Join-Path $dataPath "quantdesk.db"

if (-not (Test-Path -LiteralPath $databaseFile)) {
    throw "Database not found: $databaseFile. Start the app once first."
}

New-Item -ItemType Directory -Force -Path $target | Out-Null

$python = Join-Path $repoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    $python = "python"
}

& $python (Join-Path $PSScriptRoot "vacuum.py") --db $databaseFile --out (Join-Path $target "quantdesk.db")
if ($LASTEXITCODE -ne 0) {
    throw "VACUUM INTO failed with exit code $LASTEXITCODE"
}

foreach ($layer in @("bronze", "silver")) {
    $source = Join-Path $dataPath $layer
    if (Test-Path -LiteralPath $source) {
        Copy-Item -Recurse -Path $source -Destination (Join-Path $target $layer)
    }
}

Write-Host "Backup written to $target"

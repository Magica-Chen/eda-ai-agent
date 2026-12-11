# Phase 1, after the separate offline contract run. Reads the open PCB.
[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][string]$UpstreamCheckout,
  [Parameter(Mandatory=$true)][string]$BoardPath,
  [Parameter(Mandatory=$true)][string]$EvidenceDir,
  [string]$VenvDir = $env:VIRTUAL_ENV
)
$ErrorActionPreference = "Stop"
if (-not $VenvDir) { throw "Supply -VenvDir or activate the native bridge environment." }
$python = (Resolve-Path (Join-Path $VenvDir 'Scripts\python.exe')).Path
$env:PYTHONUTF8 = '1'
# Refuse an existing attempt directory, including one containing a failed probe.
New-Item -ItemType Directory -Path $EvidenceDir -ErrorAction Stop | Out-Null
& $python -m eda_ai_agent native session --upstream-checkout $UpstreamCheckout --board-path $BoardPath --out "$EvidenceDir/session.json" | Out-File "$EvidenceDir/session.log" -Encoding utf8
if ($LASTEXITCODE -ne 0) { throw "Session inspection failed. Retain session.log and stop." }
& $python -m eda_ai_agent native capture --upstream-checkout $UpstreamCheckout --board-path $BoardPath --out "$EvidenceDir/before.json" | Out-File "$EvidenceDir/capture.log" -Encoding utf8
if ($LASTEXITCODE -ne 0) { throw "Capture failed. Retain both logs and stop." }
Write-Host "Session and capture recorded. Inspect the board identity, then use the qualify runner for Phase 1 in docs/MACHINE_B_VALIDATION.md."

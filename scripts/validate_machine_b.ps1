param(
  [Parameter(Mandatory=$true)][string]$UpstreamCheckout,
  [Parameter(Mandatory=$true)][string]$BoardPath,
  [string]$EvidenceDir = "native-evidence",
  [string]$RequestFile = "",
  [switch]$Apply,
  [string]$AckTestBoard = ""
)
$ErrorActionPreference = "Stop"
if ($Apply) { throw "Native writes require the Machine B executor (A15)." }
if ($RequestFile -ne "") { throw "Legacy waypoint preview is retired (NATIVE_PROBE_DEPRECATED)." }
New-Item -ItemType Directory -Force -Path $EvidenceDir | Out-Null
# This script is an operator probe, not the complete release-qualification suite.
python scripts/validate_machine_a.py --report "$EvidenceDir/offline-on-B.json"
if ($LASTEXITCODE -ne 0) { throw "Offline contracts failed on Machine B" }
python -m eda_ai_agent native capture --upstream-checkout $UpstreamCheckout --board-path $BoardPath --out "$EvidenceDir/before.json" | Out-File "$EvidenceDir/capture.log" -Encoding utf8
if ($LASTEXITCODE -ne 0) { throw "Native capture failed; do not write" }
python -m eda_ai_agent native session --upstream-checkout $UpstreamCheckout --board-path $BoardPath --out "$EvidenceDir/session.json"
if ($LASTEXITCODE -ne 0) { throw "Session inspection failed" }
@{
  stage = "B_OPERATOR_PROBE"
  native_drc = "NOT_RUN_BY_THIS_SCRIPT"
  save_reload = "NOT_RUN_BY_THIS_SCRIPT"
  crash_recovery = "NOT_RUN_BY_THIS_SCRIPT"
  release_acceptance = "INCOMPLETE"
} | ConvertTo-Json | Out-File "$EvidenceDir/acceptance.json" -Encoding utf8
Write-Host "Probe records captured. Complete native DRC, readback, save/reload and recovery checks from docs/MACHINE_B_VALIDATION.md."

param(
  [Parameter(Mandatory=$true)][string]$UpstreamCheckout,
  [Parameter(Mandatory=$true)][string]$BoardPath,
  [string]$EvidenceDir = "native-evidence",
  [string]$RequestFile = "",
  [switch]$Apply,
  [string]$AckTestBoard = ""
)
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $EvidenceDir | Out-Null
# This script is an operator probe, not the complete release-qualification suite.
python scripts/validate_machine_a.py --report "$EvidenceDir/offline-on-B.json"
if ($LASTEXITCODE -ne 0) { throw "Offline contracts failed on Machine B" }
python -m eda_ai_agent native capture --upstream-checkout $UpstreamCheckout --board-path $BoardPath --out "$EvidenceDir/before.json" | Out-File "$EvidenceDir/capture.log" -Encoding utf8
if ($LASTEXITCODE -ne 0) { throw "Native capture failed; do not write" }
if ($RequestFile -ne "") {
  python -m eda_ai_agent --workspace "$EvidenceDir/runtime" native preview --upstream-checkout $UpstreamCheckout --request $RequestFile | Out-File "$EvidenceDir/preview.json" -Encoding utf8
  if ($LASTEXITCODE -ne 0) { throw "Native preview refused" }
  if ($Apply) {
    if ($AckTestBoard -ne $BoardPath) { throw "Explicit acknowledgement of the exact disposable board required" }
    python -m eda_ai_agent --workspace "$EvidenceDir/runtime" native apply --upstream-checkout $UpstreamCheckout --request $RequestFile --ack-test-board $AckTestBoard | Out-File "$EvidenceDir/apply.json" -Encoding utf8
    if ($LASTEXITCODE -ne 0) { throw "Native write uncertain/refused; inspect receipts before retrying" }
  }
}
@{
  stage = "B_OPERATOR_PROBE"
  native_drc = "NOT_RUN_BY_THIS_SCRIPT"
  save_reload = "NOT_RUN_BY_THIS_SCRIPT"
  crash_recovery = "NOT_RUN_BY_THIS_SCRIPT"
  release_acceptance = "INCOMPLETE"
} | ConvertTo-Json | Out-File "$EvidenceDir/acceptance.json" -Encoding utf8
Write-Host "Probe records captured. Complete native DRC, readback, save/reload and recovery checks from docs/MACHINE_B_VALIDATION.md."

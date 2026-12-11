# Machine B handover · 0.2.0a1

**Native qualification is NOT_RUN. Start at Phase 0.** This release routes individual PCB connections and can compile guarded copper edits, journal them on B, check readback, connectivity and batch DRC, and save and reopen a disposable board. Machine A exercised those paths with fixtures and a contract fake. The release manifest identifies the exact source, archives and offline test results. [Capability matrix](CAPABILITY_MATRIX.md) · [Operator procedure](MACHINE_B_VALIDATION.md)

## Pack on A

- Transfer both `dist/eda_ai_agent-0.2.0a1-py3-none-any.whl` and `dist/eda_ai_agent-0.2.0a1.tar.gz`, plus the matching **external** `ARTIFACT_MANIFEST.json` from the trusted release. The sdist carries this handover, scripts, tests and configuration. Keep the transferred originals outside the directory where B will build.
- Prepare the Windows test/build wheelhouse and the separate bridge wheelhouse. Include the SDK wheelhouse if testing the optional SDK v2 frontend. Use the target Python minor version and architecture. Transfer a SHA-256 inventory of the wheelhouse files from staging. [Wheelhouse commands](MACHINE_B_VALIDATION.md#phase-0--install-and-offline-contracts)
- Bring a clean Git checkout of `salitronic/eda-agent` including its Git metadata and Pascal script project. Match the commit in `config/upstream-pin.json`; the release expects script `2026.12.10.1` and protocol `2`. Provide the private HMAC key to the two operators over a separate channel. Keep it outside the release, workspaces and evidence folders. [Pinned revision](../config/upstream-pin.json)
- On B, arrange Git for Windows, 64-bit CPython 3.12, a licensed interactive Altium session and a writable local volume for state, backups and evidence. Prepare saved baselines outside the executor's scope. Use a fresh named copy ending in `_eda_ai_test.PcbDoc` for each case. Record Altium build, Python and Windows versions, board identity and operator observations. B can run without an AI host.

From the transfer directory on B, verify both archives against the trusted manifest before unpacking or installing. The staging operator supplies `wheelhouses.csv` with one relative path and SHA-256 per wheel.

```powershell
$m = Get-Content -Raw .\ARTIFACT_MANIFEST.json | ConvertFrom-Json
foreach ($name in 'eda_ai_agent-0.2.0a1-py3-none-any.whl','eda_ai_agent-0.2.0a1.tar.gz') {
  $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path .\dist $name) -ErrorAction Stop).Hash
  if ($actual -ne $m.artifacts.$name) { throw "Release hash mismatch for $name" }
}
Push-Location .\houses
$expected = @(Import-Csv ..\wheelhouses.csv -ErrorAction Stop)
if (@(Get-ChildItem -File -Recurse -Filter *.whl).Count -ne $expected.Count) { throw "Wheelhouse file count differs" }
foreach ($row in $expected) {
  $actual = (Get-FileHash -LiteralPath $row.File -Algorithm SHA256 -ErrorAction Stop).Hash
  if ($actual -ne $row.SHA256) { throw "Wheel hash mismatch for $($row.File)" }
}
Pop-Location
```

## Run one case at a time

| Phase | Work on B | Gate to continue |
|---|---|---|
| 0 · Install | Extract a work copy. Run offline contracts and the clean wheel install in the test environment. | Both pass, the release data scan passes and skipped checks match the environment. |
| 1 · Read | Capture session and board. Run B01, B02, B14 and B19. B14 compiles a refusal. B19 compares local frontends on a copy of the snapshot. | Correct pinned session, expected refusals and parity. **B02 must PASS exactly against independent measurements before the first qualification write.** |
| 2 · Copper | On fresh copies run B03, B04, B06, B07, B09, then B05 and B08. B06 and B09 exercise the compiler without sending an edit. | Expected refusal or verified edit for each case. Inspect net, copper, neighboring objects, branch connectivity and DRC evidence. |
| 3 · Recovery | Run B10, B11, B13, then B12. Arm the prepared fault cases individually. | Lost reply reconciled once, stall classified, adverse DRC reported and saved board verified after reopen. |
| 4 · Exchange | Send the B20 baseline to A. Return A's original exported job to B and send its evidence back to A. | A replays the campaign and independently verifies the job evidence against its original export. Record any plan transition in that workspace. |

The [case procedure and input recipes](MACHINE_B_VALIDATION.md) give the expected outcome for each ID. Stop at the first unexpected result, including a missing input, unstable identity or required check still `UNKNOWN`. Keep the failed attempt intact. Send evidence to A, rebuild after a fix, and rerun the affected gates on fresh copies with new evidence names. Continue to use the persistent native state directory so unresolved work stays visible.

## Round-one limits

| Feature | Boundary for this campaign |
|---|---|
| Vias | B04 creates a supported through-via. Existing via move, resize, span change and deletion are excluded because native rows omit lock state. A connected-copper walk visiting a blind or buried via has `UNKNOWN` connectivity. [Edit limits](NATIVE_EDITS.md) · [Walk evidence](NATIVE_VERIFICATION.md) |
| Geometry | True-arc region edges without a known centre are refused for affected routing. Retain the raw contours and the coverage entry. [Normalization](NATIVE_NORMALIZATION.md) |
| Search and repair | `route.alternatives` is deferred. Compound multi-net repair is fixture-only. Native work is bounded to a supported patch. [Capability matrix](CAPABILITY_MATRIX.md) |
| Other families | A11–A14 and A16 are deferred. B15–B18 remain `DEFERRED` for schematic, library, placement/label and pour/manufacturing work. B20 uses private file transfer. [Backlog](IMPLEMENTATION_BACKLOG.md) |

## First live discrepancies to watch

| Risk | Where to observe it | Keep with the case |
|---|---|---|
| Pascal row encodings and ordering have source-based fake tests only | B02 reads, B03/B05 create/delete and readback | Raw layout pages, rows with addresses, step arguments, ACKs and observed geometry |
| Arc angle quantization | B02 on an arc fixture, B05 with an eligible arc replacement | Layout angles, integer row angles and readback. A track-only run leaves arc editing unqualified. |
| Poured objects, empty nets and non-copper layers | B02 with representative objects, B06 protection, B07 obstacle coverage | Raw layer/owner/net fields, normalized coverage, rejected IDs and screenshot |
| DRC HTML and Windows text encoding | B03 normal batch, B13 failed/unavailable batch | Original HTML bytes and SHA-256, rule descriptors, report freshness, parser warnings and the board's locale. Retain the raw bytes for the cp1252 fallback. |
| Windows path aliases (case, UNC, 8.3) | Phase 1 identity and B12 reopen | Supplied and resolved paths, active file and instance. Use canonical long paths. Keep refusals of short names or administrative shares. |
| File flush and rename | B10 checkpoint, B12 save/reopen; a separately authorized restore exercises replacement | Checkpoint, pre/post sizes and hashes, journal, backup and reopened capture. Record any sharing or rename failure. |
| Modal dialogs, bridge stalls and lost acknowledgements | B11 and B10 | Dialog screenshot, verb, elapsed time, timeout/withdrawal details, ordered journal and reconciliation outcome |
| Existing via lock state | B02 via rows, B04 readback; separate refusal probe if needed | Via rows, span/drill/net, lock shown in Altium and refusal. A through-via creation result cannot qualify editing an existing via. |

## Send back to A

Use a private channel. Send the original qualification envelope, its matching inputs and the release manifest identifier. For a failure include case, attempt, board baseline, exact command and flags (omit key material), expected and observed result, first failing step/code, last acknowledged operation, operator actions and timestamps. Include session/capture, before/after screenshots, receipts, journal, checkpoints and original DRC HTML when available. State whether Altium or the board changed after the failure.

Replay each qualification file on A. For B20 also replay and import the nested job evidence in the issuing workspace. Standalone job runs offer a redacted diagnostic return; qualifying a case requires retaining its full private observations. Record release decisions per feature after review. [Return commands](MACHINE_B_VALIDATION.md#phase-4--exchange-and-return)

For example, on A replay a signed qualification envelope with the same key used on B:

```sh
eda-ai-agent bundle evidence_replay --evidence trial-01.json --hmac-key operator.key --require-hmac
```

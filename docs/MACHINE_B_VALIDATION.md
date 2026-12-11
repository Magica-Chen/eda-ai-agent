# Machine B qualification procedure

Start with the [handover and transfer checks](MACHINE_B_HANDOVER.md). All live cases start at **NOT_RUN**. Run one case per invocation. Keep a fresh private attempt directory per case and a persistent executor state directory across runs. Stop on the first unexpected result. Record what happened before changing the board or retrying.

## Phase 0 · Install and offline contracts

Use a connected **Windows x64 staging machine** with the same CPython minor as B (examples use 3.12). From the extracted release source, point `$transfer` to the verified release directory. Build the three wheelhouses outside the source tree. The test extra needs pytest, jsonschema and their dependencies. The offline build also needs setuptools and wheel.

```powershell
$transfer = 'C:\EDA\transfer'
$wheel = "$transfer\dist\eda_ai_agent-0.2.0a1-py3-none-any.whl"
py -3.12 -m pip download --only-binary=:all: --dest "$transfer\houses\contracts" -c config/contract-constraints.txt "${wheel}[test]" setuptools wheel
py -3.12 -m pip download --only-binary=:all: --dest "$transfer\houses\sdk" -c config/mcp-constraints.txt "${wheel}[mcp-sdk]"
py -3.12 -m pip wheel --wheel-dir "$transfer\houses\bridge" C:\src\eda-agent
Push-Location "$transfer\houses"
Get-ChildItem -File -Recurse -Filter *.whl | ForEach-Object {
  [pscustomobject]@{File=(Resolve-Path -Relative $_.FullName); SHA256=(Get-FileHash $_.FullName -Algorithm SHA256).Hash}
} | Export-Csv "$transfer\wheelhouses.csv" -NoTypeInformation
Pop-Location
```

Start with empty house directories. Use the clean pinned upstream checkout for the bridge build. Transfer the staging hash list with relative filenames and compare it on B before installation. The SDK house is optional. Upstream declares `mcp>=1,<2`; this release's optional frontend requires `mcp>=2,<3`. Keep the bridge and SDK v2 environments separate. [Test/build pins](../config/contract-constraints.txt) · [SDK pins](../config/mcp-constraints.txt) · [Dependency inventory](../THIRD_PARTY_NOTICES.md)

On B, keep the original archives, wheelhouses, credentials, logs and PCB files outside the extracted source. The offline validator scans the working tree and rebuilds into its own `dist/`. Use a fresh work directory and fresh results folder for each validation attempt. From the transfer directory, after the hash gate:

```powershell
$transfer = (Get-Location).Path
$work = 'C:\EDA\run-01'
New-Item -ItemType Directory -Path $work -ErrorAction Stop
tar -xf "$transfer\dist\eda_ai_agent-0.2.0a1.tar.gz" -C $work
Set-Location "$work\eda_ai_agent-0.2.0a1"
$env:PYTHONUTF8 = '1'
py -3.12 -m venv "$work\contracts"
$testPython = "$work\contracts\Scripts\python.exe"
& $testPython -m pip install --no-index --find-links "$transfer\houses\contracts" -c config/contract-constraints.txt "eda-ai-agent[test]==0.2.0a1" setuptools wheel
& $testPython -m pip check
& $testPython scripts/validate_machine_a.py --report "$work\offline\validation.json"
```

Check each process exit code before continuing. Require `suite`, `build_and_clean_install`, `data_scan` and overall `status` to be `PASS`. Save JSON, JUnit XML and wheel smoke. On Windows a successful full run records `windows_execution=PASS_OFFLINE_LOCAL` for an operator or `PASS_OFFLINE_CI` under GitHub Actions. A failed Windows run records `FAIL`. Check the platform and skips. Without the SDK extra, SDK transport tests skip and both `mcp_official_sdk_v2` and `sdk_extra_install` read `NOT_RUN`. Native Altium stays `NOT_RUN`. If exercising the optional SDK gate, run it in its own environment:

```powershell
py -3.12 -m venv "$work\sdk"
$sdkPython = "$work\sdk\Scripts\python.exe"
& $sdkPython -m pip install --no-index --find-links "$transfer\houses\sdk" --find-links "$transfer\houses\contracts" -c config/mcp-constraints.txt -c config/contract-constraints.txt "eda-ai-agent[test,mcp-sdk]==0.2.0a1" setuptools wheel
& $sdkPython scripts/validate_machine_a.py --require-sdk --report "$work\offline-sdk\validation.json"
```

Install the executor and upstream dependencies in the native venv. From the extracted source use:

```powershell
py -3.12 -m venv "$work\native"
$python = "$work\native\Scripts\python.exe"
$wheel = "$transfer\dist\eda_ai_agent-0.2.0a1-py3-none-any.whl"
& $python -m pip install --no-index --find-links "$transfer\houses\bridge" $wheel eda-agent
& $python -m pip check
$env:EDA_AI_UPSTREAM_CHECKOUT = 'C:\src\eda-agent'
git -C $env:EDA_AI_UPSTREAM_CHECKOUT rev-parse HEAD
git -C $env:EDA_AI_UPSTREAM_CHECKOUT status --porcelain --untracked-files=all
```

Require the exact commit in `config/upstream-pin.json` and empty status output. Archive the two environments’ `pip freeze --all` listings and the bridge and release versions. Attach the pinned script project in the licensed interactive Altium session using File → Run Script → Altium_API → Dispatcher.pas → StartMCPServer. Save the original fixture and open a separate execution copy. Keep the original and evidence outside the executor's write scope. [Bridge attachment and identity](UPSTREAM_INVENTORY.md#transport-host-and-target-document)

## Phase 1 · Read and establish the baseline

Set the variables below for the current case. For `--board` and `--ack-board`, use the identical canonical Windows-style absolute path ending in `_eda_ai_test.PcbDoc`, including for `--contract-fake` on Linux. In Bash quote it as `'C:\EDA-tests\tiny_eda_ai_test.PcbDoc'`. Use the local filesystem for case inputs, state and evidence.

```powershell
$board = 'C:\EDA-tests\tiny_eda_ai_test.PcbDoc'
$state = 'C:\EDA\executor-state'
$cases = "$work\inputs"
New-Item -ItemType Directory -Path $cases -Force | Out-Null
$key = 'C:\EDA-private\operator.key'
.\scripts\validate_machine_b.ps1 -VenvDir "$work\native" -UpstreamCheckout $env:EDA_AI_UPSTREAM_CHECKOUT -BoardPath $board -EvidenceDir "$work\probe-01"
```

The probe reads session identity and writes `session.json` and `before.json` locally. Verify the front document, instance, Altium build, protocol and script; inspect raw layout pages, coverage, pad identities and rules. Preserve both logs if a read fails. To capture another baseline, rerun the probe for that open copy and a fresh output directory.

### Run and replay individual cases

In the native venv, use this invocation for one prepared case. Set `$id` to the actual case. Omit `--evidence-out` for a fresh file under `$state\qualifications`. For B01, B10, B11 and B13, add `--operator-step $id` after preparing the corresponding fault. Retain the printed evidence path. Require the expected **case status** even when the process exits zero.

```powershell
$id = 'B02'
& $python -m eda_ai_agent.machine_b qualify --cases $id --board $board --ack-board $board --state-dir $state --case-dir $cases --hmac-key $key
```

| Case | Preparation and acceptance |
|---|---|
| B01 | With the intended disposable file bound, focus a different test document or use the controlled mismatched bridge, then arm B01. Require `WRONG_DOCUMENT` or `VERSION_MISMATCH` before mutation. Restore the correct front document and pin, then repeat the read probe. |
| B02 | Independently measure a known pad centre in the editor using the same origin and native integer units (10,000 coord/mil). Record the ordered layer IDs, display names and order numbers from the fixture design/stack. Write `B02.reference.json` with `units`, `layers`, `pad` and `at`; do not copy the values under test from the capture. |
| B14 | Start with a valid candidate on this board and save a copy as `B14.patch.json` with `impedance_ohms` (for example, 50) added to its task, or use an enabled mandatory differential-pair rule. The runner invokes the compiler and expects `UNSUPPORTED_CONSTRAINT`. |
| B19 | Compare CLI and legacy MCP on the captured snapshot in temporary workspaces. Inspect matching results and the native-write refusal through both frontends. |

Example B02 reference shape (replace **every** fixture-specific value with the independent measurement, including names and order):

```json
{"units":{"name":"altium_coord","per_mil":10000},"layers":[{"id":"TopLayer","name":"Top Layer","order":0},{"id":"BottomLayer","name":"Bottom Layer","order":1}],"pad":"U1.1","at":[200000,300000]}
```

**Write gate:** native B02 must report `PASS` with `native_readback=PASS` and exact unit, layer and coordinate agreement. Complete B01/B14/B19 with their expected results. Stop for any mismatch or an unsupported shape/rule in the proposed edit scope. Repeat the measurement gate when changing to a fixture with a different layer or coordinate mapping.

### Prepare inputs from a live capture

1. On B, save the current case's disposable copy, capture it, and send the unmodified `before.json` privately to A. Keep B's board unchanged while preparing the patch, except for the deliberate B09 stale test. Use a new planning workspace per baseline.
2. On A, extract **only** the capture's `board` object for workspace initialization. Retain the complete capture, including raw geometry, for compilation/export. Author a `task.v2` using the captured pad IDs and net, layer IDs, integer units, width, grid, pad-access corridor, allowed edits and via budget. `examples/task.json` shows the fields for a fixture; use the native board units on B-derived inputs.
3. Generate a candidate on A. These commands show B03. Use a case-specific workspace and output filename, then send the checked `Bnn.patch.json` to the case directory on B. Inspect offline compiler steps for the intended net, layer, IDs, guards and mutation count. A refusal needs investigation before sending a positive case.

```sh
python -c "import json,pathlib; p=pathlib.Path; board=json.loads(p('before.json').read_bytes())['board']; p('board.json').write_text(json.dumps(board),encoding='utf-8')"
eda-ai-agent --workspace work/B03 init --board board.json
eda-ai-agent --workspace work/B03 route propose --task task.json --out B03.patch.json
eda-ai-agent edit native_compile --capture before.json --patch B03.patch.json --out B03.compiled.json
```

4. For authored patches, use the `patch.v2` schema, the capture's board ID, units, base and rule fingerprints, a fresh operation ID, a scoped task, old-value guards, mutation budget and expected pad-pair delta. Keep the original proposal and any edits you make. For B04/B05 the fixture generator illustrates the via and replacement shapes; supply measured values and IDs from **this** capture. B04 can require an authored via patch because the general solver does not resolve native via-style descriptors. For refusal cases preserve the intentionally rejected input and actual compiler code. [Patch schema](../schemas/patch.v2.json) · [Case examples](../src/eda_ai_agent/altium/qualification_fixtures.py) · [Supported native edits](NATIVE_EDITS.md)
5. B07 takes the scoped `task.v2` directly as `B07.task.json`. The runner calls the proposer on the live capture and executes the resulting checked job. For B20 export the original job as described in Phase 4. The other job-backed cases compile and register their jobs locally on B from the named inputs.

The A-side CLI can also plan and compile in a separate local workspace on B. This removes the intermediate capture/patch transfer. Keep that workspace and export ledger with its issuer for job import. A local export and return exercises one host; use physically separate A and B for B20's transfer evidence.

## Phase 2 · Test bounded copper edits

Work through the table in order. Use a fresh saved copy and matching input per case. B06 and B09 are compile-only negative controls. For each successful edit compare the physical board with the baseline, readback, connectivity and DRC. Keep screenshots with the operator's case ID.

| Case | File in the case directory | Acceptance |
|---|---|---|
| B03 | `B03.patch.json`, tracks joining two disconnected pads | Requested net/layer/width, required new pair, intact protected remainder, no DRC regression, successful absolute DRC. |
| B04 | `B04.patch.json`, at least one authorized through-via with approved drill, diameter and span on the signal | Live placement and readback match; touched-net walk maps the via. No existing via mutation. |
| B06 | `B06.patch.json`, guarded deletion/update naming a locked or foreign object from the capture | Compiler returns `PROTECTED_OBJECT`. Inspect unchanged copper. |
| B07 | `B07.task.json`, two distinct foreign-net tracks on the same allowed route layer, at least one diagonal. Both endpoints of each track must lie inside or on the corridor. Their shortest centreline distance must be greater than zero and at most three grid steps | Inspected candidate clears both walls at full width and passes the native checks. A missing wall predicate yields `NOT_RUN`. |
| B09 | `B09.patch.json`, generated before a controlled board or rule edit | Archive both captures and the unchanged original patch. Expect `STALE_SNAPSHOT` or `STALE_CONSTRAINTS`, with zero submitted edits. |
| B05 | `B05.patch.json`, allowlisted deletion of a same-net segment whose removal breaks the pair, plus replacement copper | Old object gone, replacement observed, original connection and protected remainder preserved. Record arcs separately if tested. |
| B08 | `B08.patch.json`, add a connection touching a net with a previously connected third terminal | Post-edit walks preserve the original branch and reach the required target. |

## Phase 3 · Recovery and durability

| Case | Setup | Acceptance |
|---|---|---|
| B10 | `B10.patch.json` with one or more added tracks and the source/target pad pair in `expected_connectivity_delta.connect`. Deletions, updates, arc and via additions must all be empty. The patch must compile to exactly one `rows.create_rows` step. Arm with `--operator-step B10`; missing setup or geometry yields `NOT_RUN` | The runner drops an acknowledgement after consumption. Require `IN_DOUBT`, replay of the same receipt, then `APPLIED` reconciliation and `READBACK_VERIFIED` with one physical edit. |
| B11 | Open a controlled modal/stall on the disposable board and arm B11 | A bounded read stops with the observed timeout classification. Record whether the request was withdrawn; dismiss the modal and confirm the session before continuing. |
| B13 | Disable the batch checker or introduce a known DRC violation, then arm B13 | The adverse test case passes only when the negative observation is reproduced. Inspect native DRC `NOT_RUN` or `FAIL` and the underlying diagnosis. Restore a clean baseline for B12. |
| B12 | `B12.patch.json`, legal edit on a saved writable copy | Job saves and reopens. Require `save_reload=PASS`, matching disk evidence, fingerprints and pad walks after reopen. |

On an unexpected `SENT`, `IN_DOUBT`, partial edit or unresolved writer, stop. Preserve the state directory, checkpoint, open board and disk copy; inspect the operation ID and reconcile through the document-bound executor. Keep a failed observation even if restore later succeeds. [Reconciliation and restore](NATIVE_RECOVERY.md)

## Phase 4 · Exchange and return

Capture a fresh B20 copy and send it to A. On A prepare a legal patch from that baseline in `work/B20` as above. Export from that same workspace and send the resulting signed file intact to B's case directory:

```sh
eda-ai-agent --workspace work/B20 bundle native_export --job-id b20-trial01 --capture before.json --patch B20.patch.json --durability save_and_reopen --hmac-key operator.key --require-hmac --out B20.job.json
```

Run `qualify` once on B with `--cases B20` and the matching HMAC key. The case runner executes the exported job, embeds the original job and signed job evidence and includes available report bytes. Return that full qualification file privately to A as `B20.qualification.json`. Preserve the originals. On A:

```sh
eda-ai-agent bundle evidence_replay --evidence B20.qualification.json --hmac-key operator.key --require-hmac
python -c "import json,pathlib; p=pathlib.Path; q=json.loads(p('B20.qualification.json').read_bytes()); e=next(o['data']['evidence'] for o in q['payload']['observations'] if o['case']=='B20'); p('B20.evidence.json').write_text(json.dumps(e),encoding='utf-8')"
eda-ai-agent --workspace work/B20 bundle evidence_replay --evidence B20.evidence.json --hmac-key operator.key --require-hmac
eda-ai-agent --workspace work/B20 bundle evidence_import --evidence B20.evidence.json --hmac-key operator.key --require-hmac
```

The qualification envelope supports read-only replay. Only the nested job evidence can advance the matching export in A's workspace. Require `backend=pinned_upstream`, B20 case `PASS`, a completed job, verified proof and the expected import result. Retain the job ID, payload digest and before/after state. Standalone `job run` offers `--redact` for a diagnostic copy and `--include-reports` for private full evidence. Qualification files can contain names, paths and HTML and have no redaction flag. [Job exchange](JOB_BUNDLES.md)

## Record the acceptance decision

For each case, retain the release and pin, board identity, raw observations, command, operation IDs, pre/post geometry and rule fingerprints, receipts, append-only journal, DRC HTML and its hash, case status, and visual sign-off. Inspect all seven checks with their source revisions: native write, readback, target connectivity, protected geometry, native DRC, required rule coverage and save/reload. For DRC inspect checked descriptors, missing rules, truncation, baseline/new violations and absolute run results. For connectivity inspect named seed pads, joined walk objects and all required pad pairs. Mark checks outside a case's purpose separately. [Native verification fields](NATIVE_VERIFICATION.md)

Native `PASS` is case-specific. Required `UNKNOWN`, `NOT_RUN` or failed checks leave the affected feature unqualified. Fake successes are `SIMULATED_PASS`, simulated passing checks are `UNKNOWN`, and fake release acceptance is `BLOCKED`. B15–B18 stay `DEFERRED`. A pinned campaign reports `INCOMPLETE` until the operator reviews the evidence and records a separate release decision. Return unexpected results to A with the [failure packet](MACHINE_B_HANDOVER.md#send-back-to-a), rebuild and rerun the affected cases under fresh evidence names.

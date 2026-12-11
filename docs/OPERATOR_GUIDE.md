# Operator guide

Machine A holds the planning workspace. Machine B executes an exported job against the named disposable board and returns evidence. Use the top-level CLI for fixture and planning operations and the Machine B module for native transactions. [Quick start](../README.md) · [Job and evidence formats](JOB_BUNDLES.md)

## State and recovery

| Location | Contents and use |
|---|---|
| `--workspace DIR` on A | `state.json` holds the fixture board, decisions, plan budgets, reservations, receipts and checkpoints. `.write-lock/` identifies an active writer. `exported-jobs/` binds each job ID to its original export. |
| `--state-dir DIR` on B | Use one absolute, persistent directory across jobs. A subdirectory keyed by the canonical document identity contains `writer.lock`, append-only `events.jsonl`, `checkpoint-*/` saved copies, pre-restore backups and archived `drc-*.html` reports. The journal binds operations, payloads and observations to the document. |
| `qualifications/` on B | The runner places qualification envelopes here under fresh names unless the operator supplies `--evidence-out`. Job files, shared HMAC keys and report contents belong in private operator storage. |

Capture first, propose on A, and use `bundle native_export` before transferring the job. On B, acknowledge the exact canonical test-board path, execute `job run` and return the evidence. Use `bundle evidence_replay` to inspect it, or `bundle evidence_import` in the issuing workspace to advance verified state. Check the seven individual statuses and source revisions. A stopped or redacted job can require further observation. [Recovery and restore](NATIVE_RECOVERY.md) · [Check definitions](NATIVE_VERIFICATION.md)

For `qualify`, give `--board` and `--ack-board` the same Windows-style absolute path ending in `_eda_ai_test.PcbDoc`, even with `--contract-fake` on Linux. For example, in Bash use `--board 'C:\EDA-tests\tiny_eda_ai_test.PcbDoc' --ack-board 'C:\EDA-tests\tiny_eda_ai_test.PcbDoc'`. Use a local absolute path for `--state-dir`.

A successful contract-fake qualification case records `SIMULATED_PASS`. Its simulated passing checks read `UNKNOWN`, and release acceptance stays `BLOCKED`. Replay derives these outcomes from the recorded observations. Rerun an older fake campaign if its evidence records a successful case as `PASS`. [Qualification procedure](MACHINE_B_VALIDATION.md#run-and-replay-individual-cases)

## Windows installation on Machine B

The wheel declares Python 3.11 or later. The CI matrix targets CPython 3.11 and 3.12. These PowerShell commands use 64-bit CPython 3.12. Windows and live Altium execution have separate fields in the validation report. Compare each transferred release SHA-256 with the manifest from A using `Get-FileHash -Algorithm SHA256`.

On B, in the transferred release directory, install the core wheel offline:

```powershell
py -3.12 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install --no-index --no-deps .\dist\eda_ai_agent-0.2.0a1-py3-none-any.whl
& .\.venv\Scripts\eda-ai-agent.exe --version
& $python -m eda_ai_agent.machine_b --help
```

For the optional SDK, prepare the wheelhouse on a connected Windows machine with the same Python minor and architecture. This ensures the resolver evaluates Windows dependency markers, including pywin32. Download the release wheel and binary dependencies together:

```powershell
py -3.12 -m pip download --platform win_amd64 --implementation cp --python-version 3.12 --abi cp312 --only-binary=:all: --dest wheelhouse -c config/mcp-constraints.txt ".\dist\eda_ai_agent-0.2.0a1-py3-none-any.whl[mcp-sdk]"
Get-ChildItem wheelhouse\*.whl | Get-FileHash -Algorithm SHA256
```

Transfer the wheelhouse and its hash inventory. In the B environment, run:

```powershell
& $python -m pip install --no-index --find-links wheelhouse "eda-ai-agent[mcp-sdk]==0.2.0a1"
& $python -m pip check
```

For offline contracts, prepare the separate test/build wheelhouse and venv with the tested dependency pins. The pinned upstream bridge uses MCP v1 and the optional SDK frontend uses v2. [Machine B install and offline gates](MACHINE_B_VALIDATION.md#phase-0--install-and-offline-contracts)

The native bridge has its own Windows dependencies and needs the clean checkout, attached editor session and matching script and protocol versions. Prepare its independent dependencies using its pinned project configuration. Machine B can run the job executor without an MCP server. [Windows qualification procedure](MACHINE_B_VALIDATION.md) · [Bridge pin](../config/upstream-pin.json) · [pip download options](https://pip.pypa.io/en/stable/cli/pip_download/)

## Troubleshooting

| Symptom | Operator action |
|---|---|
| `STALE_SNAPSHOT`, `STALE_CONSTRAINTS` or a stale address | Recapture the board and rules. Rebuild the scoped proposal with fresh object identities. |
| `DOCUMENT_IN_DOUBT` or an uncertain receipt | Reconcile the blocking operation in the original state directory. Inspect checkpoint and readback before an operator restore or reasoned resolution. |
| `BUSY_OR_RECOVERY_REQUIRED` | Identify the writer in the lock and journal. Keep the record while determining whether the owner is active. |
| `UPSTREAM_VERSION_MISMATCH`, `VERSION_MISMATCH` or `WRONG_DOCUMENT` | Check the clean commit, live ping, selected instance and front document against the recorded target. |
| `NATIVE_EXECUTOR_REQUIRED` | Use the Machine B command with the test board and operator acknowledgement. |
| `HMAC_REQUIRED`, `HMAC_MISMATCH` or `JOB_MISMATCH` | Check the operator key and issuing export ledger. Replay the original transferred file. |
| `DEPENDENCY_MISSING` when starting `mcp-sdk` | Install the SDK extra in the interpreter that launches the server or select the built-in `mcp` transport. |
| Native DRC is `NOT_RUN` or `UNKNOWN` | Inspect the batch report, required rule coverage, and source revision on B. Fake checks and incomplete coverage cannot qualify the native run. |

## Command reference

The following reference is generated by `python scripts/operator_docs.py`. Global flags precede the command. Use `--help` on a subcommand for its accepted arguments.

<!-- generated -->

### Machine A

Global options are `[--version] [--workspace WORKSPACE] [--hmac-key HMAC_KEY] [--require-hmac] [--upstream-checkout UPSTREAM_CHECKOUT] [--board-path BOARD_PATH]`.

| CLI command | MCP tool |
|---|---|
| `capabilities` | `eda_capabilities` |
| `init --board FILE` | `eda_init` |
| `upgrade --input FILE [--board FILE] [--out FILE]` | `eda_upgrade` |
| `snapshot` | `eda_snapshot` |
| `decision --summary SUMMARY [--task-id TASK_ID]` | `eda_decision_record` |
| `route propose [--plan-id PLAN_ID] [--connection-id CONNECTION_ID] [--authorization-id AUTHORIZATION_ID] --task FILE [--algorithm ALGORITHM] [--max-expansions MAX_EXPANSIONS] [--max-open-set MAX_OPEN_SET] [--max-corridor-cells MAX_CORRIDOR_CELLS] [--out FILE]` | `eda_route_propose` |
| `plan create --plan FILE` | `eda_plan_create` |
| `plan status --plan-id PLAN_ID` | `eda_plan_status` |
| `plan next --plan-id PLAN_ID` | `eda_plan_next` |
| `plan reserve --plan-id PLAN_ID --reservation FILE` | `eda_plan_reserve` |
| `plan release --plan-id PLAN_ID --reservation-id RESERVATION_ID` | `eda_plan_release` |
| `plan authorize --plan-id PLAN_ID --authorization FILE` | `eda_plan_authorize` |
| `plan record [--capture FILE] [--verification-id VERIFICATION_ID] --plan-id PLAN_ID --connection-id CONNECTION_ID [--operation-id OPERATION_ID] [--attempt-key ATTEMPT_KEY] [--skip-reason SKIP_REASON]` | `eda_plan_record` |
| `route repair_propose --plan-id PLAN_ID --connection-id CONNECTION_ID --authorization-id AUTHORIZATION_ID --task FILE [--object-ids FILE] [--out FILE]` | `eda_route_repair_propose` |
| `route preview --patch FILE` | `eda_patch_preview` |
| `route apply --patch FILE` | `eda_patch_apply` |
| `verify` | `eda_verify` |
| `checkpoint create` | `eda_checkpoint_create` |
| `checkpoint restore --id CHECKPOINT_ID --expect EXPECTED_FINGERPRINT` | `eda_checkpoint_restore` |
| `history` | `eda_history` |
| `bundle native_export --job-id JOB_ID --capture FILE --patch FILE [--durability DURABILITY] [--connection-id CONNECTION_ID] [--out FILE]` | `eda_bundle_native_export` |
| `bundle evidence_import --evidence FILE` | `eda_bundle_evidence_import` |
| `bundle evidence_replay --evidence FILE` | `eda_bundle_evidence_replay` |
| `bundle export --patch FILE [--out FILE]` | `eda_bundle_export` |
| `bundle run --file FILE` | `eda_bundle_run` |
| `native session [--out FILE]` | `eda_native_session` |
| `native capture [--out FILE]` | `eda_native_capture` |
| `native preview --request FILE` | `eda_native_preview` |
| `native apply --request FILE` | `eda_native_apply` |
| `native drc --operation-id OPERATION_ID --ack-board ACK_BOARD` | `eda_native_drc` |
| `native verify --operation-id OPERATION_ID --patch-operation-id PATCH_OPERATION_ID --ack-board ACK_BOARD` | `eda_native_verify` |
| `edit native_compile --patch FILE --capture FILE [--out FILE]` | `eda_edit_native_compile` |
| `edit native_patch --patch FILE --capture FILE` | `eda_edit_native_patch` |
| `native reconcile --operation-id OPERATION_ID` | `eda_native_reconcile` |
| `native restore --operation-id OPERATION_ID --ack-board ACK_BOARD` | `eda_native_restore` |
| `native resolve --operation-id OPERATION_ID --ack-board ACK_BOARD --reason REASON` | `eda_native_resolve` |
| `native save --operation-id OPERATION_ID --ack-board ACK_BOARD` | `eda_native_save` |
| `native reopen --operation-id OPERATION_ID --ack-board ACK_BOARD` | `eda_native_reopen` |

Start a stdio server with `mcp` or `mcp-sdk` after the global options.
Each command also accepts an inline argument object through `--args`.

### Machine B

Global options are `[--upstream-checkout UPSTREAM_CHECKOUT] [--board-path BOARD_PATH] [--state-dir STATE_DIR]`.

List the Machine B subcommands with `python -m eda_ai_agent.machine_b --help`.

- `qualify --cases CASES --board BOARD_PATH --state-dir STATE_DIR --ack-board ACK_BOARD [--upstream-checkout UPSTREAM_CHECKOUT] [--contract-fake] [--case-dir CASE_DIR] [--operator-step OPERATOR_STEP] [--evidence-out EVIDENCE_OUT] [--hmac-key HMAC_KEY]`
- `job run [--state-dir STATE_DIR] [--board-path BOARD_PATH] [--upstream-checkout UPSTREAM_CHECKOUT] --job JOB --ack-board ACK_BOARD [--hmac-key HMAC_KEY] [--require-hmac] [--include-reports] [--redact] [--out OUT]`
- `native patch [--durable] --patch PATCH --capture CAPTURE --ack-board ACK_BOARD [--break-lease] [--reason REASON]`
- `native save OPERATION_ID --ack-board ACK_BOARD [--break-lease] [--reason REASON]`
- `native reopen OPERATION_ID --ack-board ACK_BOARD [--break-lease] [--reason REASON]`
- `native reconcile OPERATION_ID [--break-lease] [--reason REASON]`
- `native restore OPERATION_ID --ack-board ACK_BOARD [--break-lease] [--reason REASON] [--production-override]`
- `native resolve OPERATION_ID --ack-board ACK_BOARD [--break-lease] --reason REASON`
- `native drc OPERATION_ID --ack-board ACK_BOARD [--break-lease] [--reason REASON]`
- `native verify OPERATION_ID --patch-operation-id PATCH_OPERATION_ID --ack-board ACK_BOARD [--break-lease] [--reason REASON]`

### Refusal-code index

The index lists locally generated codes. A code can have several diagnostics. Native error envelopes also preserve the upstream cause.

| Code | Example diagnostic | Source |
|---|---|---|
| `ALREADY_EXISTS` | Refusing to overwrite workspace | [service](../src/eda_ai_agent/service.py) |
| `ALREADY_SETTLED` | Operation already has a definitive outcome | [transaction](../src/eda_ai_agent/altium/transaction.py) |
| `AMBIGUOUS_OBJECT` | Step would lose the unique layout-to-row match | [native_edits](../src/eda_ai_agent/altium/native_edits.py) |
| `ATTEMPT_INTERRUPTED` | No completed search outcome was recorded | [plan_service](../src/eda_ai_agent/plan_service.py) |
| `BACKEND_MISMATCH` | Wire provenance differs | [qualification_probes](../src/eda_ai_agent/qualification_probes.py) |
| `BOARD_ACK_REQUIRED` | Acknowledge the canonical bound board | [qualification](../src/eda_ai_agent/qualification.py) |
| `BOARD_PATH_UNAVAILABLE` | Cannot resolve the existing board | [journal](../src/eda_ai_agent/altium/journal.py) |
| `BUDGET_EXCEEDED` | Invalid search budget | [routing](../src/eda_ai_agent/routing.py) |
| `BUSY_OR_RECOVERY_REQUIRED` | Workspace locked. Inspect the owning process before manual recovery. | [storage](../src/eda_ai_agent/storage.py) |
| `CAPTURE_INCOMPLETE` | Native observation failed | [native_executor](../src/eda_ai_agent/altium/native_executor.py) |
| `CAPTURE_INCONSISTENT` | Capture differs from raw evidence | [plan_service](../src/eda_ai_agent/plan_service.py) |
| `CHECKPOINT_FAILED` | Checkpoint is empty or the live board changed | [transaction](../src/eda_ai_agent/altium/transaction.py) |
| `CHECKPOINT_INVALID` | Checkpoint content changed | [transaction](../src/eda_ai_agent/altium/transaction.py) |
| `CONNECTIVITY_DELTA_MISMATCH` | Observed pad-pair delta differs from the patch | [service](../src/eda_ai_agent/service.py) |
| `CONNECTIVITY_REGRESSION` | Previously connected pad pairs were broken | [service](../src/eda_ai_agent/service.py) |
| `CONNECTIVITY_UNKNOWN` |  | [connectivity](../src/eda_ai_agent/altium/connectivity.py) |
| `DEPENDENCY_MISSING` | Install the optional extra: pip install ".[mcp-sdk]" | [mcp_sdk](../src/eda_ai_agent/mcp_sdk.py) |
| `DOCUMENT_BUSY` | Another upstream session holds the board | [transaction](../src/eda_ai_agent/altium/transaction.py) |
| `DOCUMENT_IN_DOUBT` | A06 recovery required | [job_executor](../src/eda_ai_agent/job_executor.py) |
| `EDIT_BUDGET_EXCEEDED` | One connection, 1..16 waypoints | [native](../src/eda_ai_agent/native.py) |
| `EMPTY_PATCH` | A route patch must create copper | [service](../src/eda_ai_agent/service.py) |
| `GEOMETRY_REJECTED` | Modeled clearance checks failed | [service](../src/eda_ai_agent/service.py) |
| `HMAC_KEY_UNAVAILABLE` | Cannot read the operator key file | [jobs](../src/eda_ai_agent/jobs.py) |
| `HMAC_MISMATCH` | Signature differs | [jobs](../src/eda_ai_agent/jobs.py) |
| `HMAC_REQUIRED` | Legacy fixture package is unsigned | [service](../src/eda_ai_agent/service.py) |
| `IDEMPOTENCY_CONFLICT` | Legacy bundle differs from the recorded edit | [service](../src/eda_ai_agent/service.py) |
| `ID_REUSE` | New objects require new IDs | [service](../src/eda_ai_agent/service.py) |
| `INCOMPLETE_MODEL` | Do not route an incomplete projection | [legacy](../src/eda_ai_agent/legacy.py) |
| `INCOMPLETE_REPORT` |  | [drc](../src/eda_ai_agent/altium/drc.py) |
| `INEXACT_UNIT_CONVERSION` | Conversion needs an explicit rounding policy | [contracts](../src/eda_ai_agent/contracts.py) |
| `INTEGRITY_FAILURE` | Fixture wrapper and job differ | [service](../src/eda_ai_agent/service.py) |
| `INTERNAL_ERROR` | Unexpected command failure | [errors](../src/eda_ai_agent/errors.py) |
| `INVALID_CASE` | Supply distinct B01–B20 cases and matching operator steps | [qualification](../src/eda_ai_agent/qualification.py) |
| `INVALID_DECISION` | Use a concise decision summary | [service](../src/eda_ai_agent/service.py) |
| `INVALID_EVIDENCE` | Probe request differs | [qualification_probes](../src/eda_ai_agent/qualification_probes.py) |
| `INVALID_FILE` | Could not publish fresh case evidence | [machine_b](../src/eda_ai_agent/machine_b.py) |
| `INVALID_GRAPH` | Expected integer XY coordinates | [algorithms](../src/eda_ai_agent/algorithms.py) |
| `INVALID_JOB` | Unexpected step stop policy | [jobs](../src/eda_ai_agent/jobs.py) |
| `INVALID_NATIVE_PARAMS` | Invalid arguments for native operation | [adapter](../src/eda_ai_agent/altium/adapter.py) |
| `INVALID_NATIVE_RESPONSE` | Malformed upstream owner record | [transaction](../src/eda_ai_agent/altium/transaction.py) |
| `INVALID_ROUTE_GEOMETRY` | Width/angle not permitted by task | [service](../src/eda_ai_agent/service.py) |
| `INVALID_SCHEMA` | operation_id required | [service](../src/eda_ai_agent/service.py) |
| `INVALID_SPAN` | Stack entry outside occupied layers | [model](../src/eda_ai_agent/model.py) |
| `INVALID_STATE_DIR` | Supply an absolute state directory | [qualification](../src/eda_ai_agent/qualification.py) |
| `IN_DOUBT` | Write acknowledgement backend changed | [native_executor](../src/eda_ai_agent/altium/native_executor.py) |
| `JOB_IN_DOUBT` | Interrupted job requires operator review | [job_executor](../src/eda_ai_agent/job_executor.py) |
| `JOB_MISMATCH` | Evidence names a different job | [job_import](../src/eda_ai_agent/job_import.py) |
| `JOURNAL_DAMAGED` | Unreadable document journal record | [journal](../src/eda_ai_agent/altium/journal.py) |
| `LEASE_RELEASE_FAILED` | Upstream release was not confirmed | [transaction](../src/eda_ai_agent/altium/transaction.py) |
| `MIGRATION_REQUIRED` | Upgrade the v1 snapshot explicitly and initialize a new workspace | [service](../src/eda_ai_agent/service.py) |
| `MISSING_DECISION` | Decision summary required | [native](../src/eda_ai_agent/native.py) |
| `NATIVE_CHECKS_REQUIRED` | Import the A10 capture and journaled receipt | [plan_service](../src/eda_ai_agent/plan_service.py) |
| `NATIVE_COMMAND_FAILED` | Upstream refused native operation | [adapter](../src/eda_ai_agent/altium/adapter.py) |
| `NATIVE_EVIDENCE_REQUIRED` | Contract data cannot qualify Altium | [adapter](../src/eda_ai_agent/altium/adapter.py) |
| `NATIVE_EXECUTOR_REQUIRED` | Record the native executor receipt for this connection | [service](../src/eda_ai_agent/service.py) |
| `NATIVE_HOST_REQUIRED` | Configure the host checkout and absolute board path at launch | [service](../src/eda_ai_agent/service.py) |
| `NATIVE_IO_ERROR` |  | [transaction](../src/eda_ai_agent/altium/transaction.py) |
| `NATIVE_NOT_SENT` |  | [bridge](../src/eda_ai_agent/altium/bridge.py) |
| `NATIVE_PARTIAL` | Native step count or result differs | [native_executor](../src/eda_ai_agent/altium/native_executor.py) |
| `NATIVE_PROBE_DEPRECATED` | Waypoint probe is retired pending the native patch executor | [native](../src/eda_ai_agent/native.py) |
| `NATIVE_SESSION_REQUIRED` | Select a native checkout and absolute board path at launch | [service](../src/eda_ai_agent/service.py) |
| `NATIVE_VERB_DENIED` | Command is outside the adapter ABI | [adapter](../src/eda_ai_agent/altium/adapter.py) |
| `NET_MISMATCH` | Invalid plan endpoints | [planning](../src/eda_ai_agent/planning.py) |
| `NOT_CONNECTED` | Candidate does not physically connect target pads | [service](../src/eda_ai_agent/service.py) |
| `NOT_FOUND` | Unknown checkpoint | [service](../src/eda_ai_agent/service.py) |
| `NOT_INITIALIZED` | Run init with a supported snapshot | [service](../src/eda_ai_agent/service.py) |
| `NO_CHECKPOINT` | Operation has no verified checkpoint | [transaction](../src/eda_ai_agent/altium/transaction.py) |
| `NO_PAD_ACCESS` | Pad has no route layer | [model](../src/eda_ai_agent/model.py) |
| `NO_PATH_IN_SEARCH_GRAPH` | Local search stopped; not a proof of unroutability | [routing](../src/eda_ai_agent/routing.py) |
| `OPERATION_NOT_FOUND` | Operation is absent from the bound document journal | [transaction](../src/eda_ai_agent/altium/transaction.py) |
| `OPERATOR_APPROVAL_REQUIRED` | Acknowledge the exact disposable native document path | [native](../src/eda_ai_agent/native.py) |
| `OUT_OF_SCOPE` | Corridor must lie within board | [support](../src/eda_ai_agent/support.py) |
| `OVERLAPPING_COPPER` | Delete/replace old copper; do not stack duplicate segments | [service](../src/eda_ai_agent/service.py) |
| `PARTIAL` | Last acknowledgement reported a partial write | [transaction](../src/eda_ai_agent/altium/transaction.py) |
| `PATH_ESCAPE` | Path leaves workspace | [storage](../src/eda_ai_agent/storage.py) |
| `PERSISTENCE_UNCONFIRMED` | Geometry alone cannot prove disk save or reopen | [transaction](../src/eda_ai_agent/altium/transaction.py) |
| `PLAN_MISMATCH` | Local compilation differs from the exported operation or expected result | [job_executor](../src/eda_ai_agent/job_executor.py) |
| `PLAN_STALLED` | Neighbour restoration depth exhausted | [repair](../src/eda_ai_agent/repair.py) |
| `POLICY_DENIED` | Explicit agent_only coordinates in um required | [native](../src/eda_ai_agent/native.py) |
| `PROTECTED_OBJECT` | Protected or foreign copper | [service](../src/eda_ai_agent/service.py) |
| `READBACK_MISMATCH` | Physical after-state differs from the exported result | [job_executor](../src/eda_ai_agent/job_executor.py) |
| `REASON_REQUIRED` | A recorded reason is required | [transaction](../src/eda_ai_agent/altium/transaction.py) |
| `RECOVERY_REQUIRED` | Do not retry uncertain native writes; reconcile actual board first | [native](../src/eda_ai_agent/native.py) |
| `REOPEN_FAILED` | Reopen stopped | [adapter](../src/eda_ai_agent/altium/adapter.py) |
| `REOPEN_MISMATCH` | Reopened board or required pad pairs differ | [job_executor](../src/eda_ai_agent/job_executor.py) |
| `REPAIR_CYCLE` | Repair would close a rip-up cycle | [planning](../src/eda_ai_agent/planning.py) |
| `REPEATED_ATTEMPT` | This board and request were already tried | [planning](../src/eda_ai_agent/planning.py) |
| `RESERVATION_CONFLICT` | Copper enters a reserved corridor | [planning](../src/eda_ai_agent/planning.py) |
| `RESTORE_FAILED` | Target did not close | [adapter](../src/eda_ai_agent/altium/adapter.py) |
| `RESTORE_INCOMPLETE` | Complete an explicit verified restore | [transaction](../src/eda_ai_agent/altium/transaction.py) |
| `RESTORE_MISMATCH` | Reopened checkpoint differs from baseline | [transaction](../src/eda_ai_agent/altium/transaction.py) |
| `SAVE_UNCONFIRMED` | Patch readback cannot establish a durable save | [transaction](../src/eda_ai_agent/altium/transaction.py) |
| `SEARCH_BUDGET_EXHAUSTED` | Local search stopped; not a proof of unroutability | [routing](../src/eda_ai_agent/routing.py) |
| `SELF_OVERLAPPING_CANDIDATE` | Assembled tracks overlap on the same layer. This is not a proof of unroutability. | [routing](../src/eda_ai_agent/routing.py) |
| `STALE_CHECKPOINT` | A newer document operation exists | [transaction](../src/eda_ai_agent/altium/transaction.py) |
| `STALE_CONSTRAINTS` | Rule set changed | [service](../src/eda_ai_agent/service.py) |
| `STALE_LEASE` | Previous holder did not release its lease; inspect it before breaking it | [journal](../src/eda_ai_agent/altium/journal.py) |
| `STALE_OBJECT` | Object guard failed | [service](../src/eda_ai_agent/service.py) |
| `STALE_SNAPSHOT` | Restore target changed | [service](../src/eda_ai_agent/service.py) |
| `STRAY_COPPER` | Candidate includes disconnected extra copper | [service](../src/eda_ai_agent/service.py) |
| `TEST_BOARD_REQUIRED` | Native experiments require an absolute *_eda_ai_test.PcbDoc path | [native](../src/eda_ai_agent/native.py) |
| `UNEXPECTED_STEP_STATUS` |  | [machine_b](../src/eda_ai_agent/machine_b.py) |
| `UNIT_MISMATCH` | Patch units differ from board | [model](../src/eda_ai_agent/model.py) |
| `UNKNOWN` | The live board changed before native dispatch | [transaction](../src/eda_ai_agent/altium/transaction.py) |
| `UNKNOWN_TOOL` | Unknown tool | [mcp_server](../src/eda_ai_agent/mcp_server.py) |
| `UNSUPPORTED` | Command is unavailable | [service](../src/eda_ai_agent/service.py) |
| `UNSUPPORTED_ALGORITHM` | Use astar or dijkstra | [routing](../src/eda_ai_agent/routing.py) |
| `UNSUPPORTED_CONSTRAINT` | Task violates via style | [support](../src/eda_ai_agent/support.py) |
| `UNSUPPORTED_GEOMETRY` | Pour state unavailable | [support](../src/eda_ai_agent/support.py) |
| `UNSUPPORTED_MODEL_FIELD` | Unknown primitive fields | [legacy](../src/eda_ai_agent/legacy.py) |
| `UNSUPPORTED_PAD_ACCESS` | Entry needs certified pad copper outside its drill | [access](../src/eda_ai_agent/access.py) |
| `UNSUPPORTED_PATCH_FIELD` | Field is not writable | [native_edits](../src/eda_ai_agent/altium/native_edits.py) |
| `UNSUPPORTED_VIA` | Via span or dimensions not authorized | [service](../src/eda_ai_agent/service.py) |
| `UPSTREAM_NOT_INSTALLED` | Install the pinned upstream dependencies | [bridge](../src/eda_ai_agent/altium/bridge.py) |
| `UPSTREAM_VERSION_MISMATCH` | Another upstream install was imported | [bridge](../src/eda_ai_agent/altium/bridge.py) |
| `VERIFICATION_BASELINE_REQUIRED` | Patch requires a verified baseline and readback | [transaction](../src/eda_ai_agent/altium/transaction.py) |
| `VERIFICATION_FAILED` | Current geometry or target connectivity failed | [plan_service](../src/eda_ai_agent/plan_service.py) |
| `VERSION_MISMATCH` | Use the same runtime release | [service](../src/eda_ai_agent/service.py) |
| `VIA_BUDGET_EXCEEDED` | Too many vias | [service](../src/eda_ai_agent/service.py) |
| `WINDOWS_REQUIRED` | Altium requires a Windows host | [bridge](../src/eda_ai_agent/altium/bridge.py) |
| `WRONG_BOARD` | Request differs from the configured native document | [service](../src/eda_ai_agent/service.py) |
| `WRONG_DOCUMENT` | Stamp names another board | [normalize](../src/eda_ai_agent/altium/normalize.py) |

<!-- end generated -->

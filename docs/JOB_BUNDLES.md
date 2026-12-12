# Offline PCB jobs

Machine A compiles one guarded patch from a normalized capture. Machine B runs the approved steps against its own document and returns evidence. A private file transfer is sufficient. Keep PCB captures, jobs, keys, reports and journals off GitHub. Use GitHub for source and releases. Machine B runs the bridge and DelphiScript supplied in this wheel. [Architecture](IMPLEMENTATION_PLAN.md#9-two-machine-execution-modes)

## Prepare on A

Start from a capture obtained on B. Use the same release on both machines. Source checkouts record their Git commit when available. For a planned connection, use the A09 workspace that issued the patch. Export reruns the A05 compiler offline, checks the current plan, and records the immutable job ID and payload in the local workspace.

```sh
eda-ai-agent --workspace work bundle native_export --job-id escape-01 \
  --capture before.json --patch candidate.json --connection-id escape \
  --durability save_and_reopen --hmac-key /private/operator.key --out escape.job.json
```

Omit `--connection-id` for an unplanned patch. Durability options are `none`, `save` and `save_and_reopen`. The job carries the original patch, its expected native operations, source revision and the owned script/protocol versions, the board identity and Windows path hint, and the geometry and rule fingerprints. An independent digest covers the expected physical result. It compares the multiset of track, arc and via geometries without addresses assigned at creation. A05 readback and A10 protected-geometry checks cover object ownership and untouched native records. [Job schema](../schemas/job.v1.json)

## Execute on B

Bind the runner to an absolute state directory and the exact canonical path of the disposable test board. Load the packaged Altium script before execution. The operator's `--ack-board` selects the local board. Use `--board-path` to bind it separately. Both must identify the same canonical file for execution.

```powershell
python -m eda_ai_agent.machine_b job run --job escape.job.json --state-dir C:\EDA\jobs --ack-board C:\EDA\escape_eda_ai_test.PcbDoc --hmac-key C:\private\operator.key --require-hmac --out escape.evidence.json
```

The runner holds the document writer lock across the job. It captures the live board, recompiles the patch, compares the compiled operations and expected result, then calls A06 to apply the patch. A10 must return `ACCEPTED`. A separate patch verification and absolute batch DRC must each return `NATIVE_CHECKED`. Requested save and reopen steps follow these checks. Reopen checks the document fingerprint and repeats the touched-net walks. The final reporting step recaptures the document. Each step has one expected status. The first refusal, partial result or mismatch ends the job. An existing DRC violation can prevent the separate absolute DRC from passing even when the patch introduced no new violation. [Verification contract](NATIVE_VERIFICATION.md)

The per-document journal records the job request, step results and final outcome. Repeat the command with the same job to retrieve recorded evidence or change its presentation. A different payload under the same ID is refused. An interrupted job is never resumed automatically. An outstanding native operation blocks further jobs. Inspect its A06 journal and use the operator recovery commands before issuing a new job against a fresh capture. [Recovery procedure](NATIVE_RECOVERY.md)

## Return and import evidence

```sh
eda-ai-agent --workspace work bundle evidence_import --evidence escape.evidence.json \
  --hmac-key /private/operator.key --require-hmac
```

The default evidence filename on B replaces the job file's last extension with `.evidence.json`. The envelope records the job ID and hash, executor version, pin, live ping, completed step prefix, receipts, checks, journal excerpt, and available before/after captures. DRC reports are identified by SHA-256. Add `--include-reports` to return their verified bytes as base64. A stopped job may have only a baseline capture or a partial observation. Its last step identifies the failing status or refusal.

Import first validates the closed evidence schema for the backend and redaction mode. Each step has a defined receipt and proof shape. The journal must follow the exported step order and identify the operation that produced each event. Native replies undergo the executor’s ABI, success and document identity checks during replay.

Import matches the local export and checks receipts against the journal, A10 proof and normalized captures. It replays native acknowledgements and geometry checks, reconstructs required connections from raw pad walks, and checks each DRC run against its report hash and board rules. When the report bytes are included, import also parses the archived HTML. Durable jobs bind the saved disk observation to the journal and check the reopened board and connections. Import checks the current workspace and plan before advancing a connection. A successful replay preserves the existing plan and receipts. If A10 stops at `READBACK_VERIFIED`, an independently bound readback can record `applied` and update the local snapshot. The connection stays open for verification. Redacted, uncertain and other incomplete returns are diagnostic only. The seven `reporting` fields describe native qualification. Contract-fake receipts retain their simulated observations. The qualification summary maps simulated passes to `UNKNOWN`, unexecuted checks to `NOT_RUN`, and release acceptance to `BLOCKED`. A single pinned-upstream job has release acceptance `INCOMPLETE`. [Evidence schema](../schemas/evidence.v1.json) · [Machine B reporting fields](MACHINE_B_VALIDATION.md#record-the-acceptance-decision)

## Integrity, authentication and redaction

SHA-256 covers the canonical UTF-8 JSON payload with sorted object keys and compact separators. An unsigned hash detects corruption. Authenticating the sender requires the optional HMAC-SHA256 over the canonical JSON array `[schema, payload]`, using the full envelope schema name. JSON readers reject duplicate keys at every depth. Provision the same private key file separately on both machines. Its bytes are read verbatim. A configured key or `--require-hmac` requires a valid signature. Signed inputs require the matching key, and B signs returned evidence with that key. The key path is an operator launch option, including for a CLI-launched MCP server. Tool arguments cannot choose a key file.

Use `--redact` for a diagnostic summary. Captures become geometry/rule fingerprints and stable SHA-256 hashes of named nets. Free-form verification details, raw bridge payloads, board paths, HTML content, checkpoint paths and error messages are omitted. Job and operation IDs, step statuses, check names and source revisions, protocol and application versions, report hashes and geometry digests remain visible. Use opaque IDs when sending a summary outside the design team. Stable hashes allow correlation and guesses of common net names. Redaction takes precedence over `--include-reports`. The job itself retains the patch, design names and applicable plan registry, including approval descriptions. The private journal on B retains the full observations.

## Fixture replay

`bundle export` preserves its fixture wrapper and embeds a `job.v1` document in `payload.job`. `bundle run` returns the existing fixture receipt and records the job outcome with the fixture state. Legacy unsigned wrappers are inspected and converted on read. To exchange files, pass the embedded job document to `machine_b job run` with the fixture board ID as `--ack-board` and a separate fixture state directory. Import the resulting evidence in the original workspace. Planned fixture repairs still require their issuing plan registry. The native contract fake exercises the Machine B runner, document journal, DRC archive and A09 import on separate workspaces. [Regression tests](../tests/test_jobs.py)

The v1 field `upstream_pin` retains its published name. A fixture job generated with the former script stamp remains replayable. Native jobs require a capture and export from this release.

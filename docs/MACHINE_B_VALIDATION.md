# Machine B: real Altium qualification

## Purpose

Machine A builds the source, tests and release candidate. Machine B supplies the
native runtime that cannot be reproduced by a Python fixture. Both reads and
writes belong in the qualification campaign. Machine B needs no Claude/Codex
installation and no model API key.

The qualification runner records per-case observations for offline replay. Run the campaign on disposable test boards and retain its evidence with the release manifest. [Wheel installation and offline Windows wheelhouse](OPERATOR_GUIDE.md#windows-installation-on-machine-b)

## 1. Prepare a reproducible installation

Record Windows build, Python version, Altium version/build/license state,
eda-ai-agent release/commit, the pinned upstream commit, bridge protocol/script
version and the resolved dependency list. Altium must be an interactive session
with the correct document open. A Windows service without the user's editor
session is not an equivalent environment.

Use a dedicated virtual environment. Install the project wheel/source and the
pinned upstream package's dependencies. Follow upstream's installation/bridge
attachment instructions for the chosen revision; this package intentionally does
not guess a Pascal entry procedure or vendor a stale bridge build.

The adapter currently requires a clean Git checkout at:

`ba0a11494a9f870b0640615fe6f0758451e41467`

A newer upstream commit is not automatically compatible. Audit it, update the
adapter pin, rerun contracts and repeat native qualification. Changes to required
upstream code must be committed and explicitly audited, not hidden by disabling
the cleanliness check.

Offline installation requires a prepared Windows-compatible wheelhouse. Do not
copy a Linux virtual environment to Windows or assume Linux-only wheels work.
Pin interpreter versions and package artifacts; acquire licensed Altium through
the organization's normal installation mechanism, not the repository.

## 2. Create disposable native fixtures

Use a scratch project with ordinary low-voltage signal nets, a small rectangular
board and simple pads. Save an untouched baseline and then an execution copy
whose filename ends in `_eda_ai_test.PcbDoc`. The name is a guardrail, not proof
that a file is disposable; the operator must confirm that independently.

Start with two pads on one signal and an easily inspected legal path. Next add a
keepout, an unrelated track, locked copper, multiple layers and a branched net.
Do not begin with a customer design, dense BGA, high-voltage isolation or a
high-speed interface requiring unimplemented constraint semantics.

Copy/save the current in-memory design explicitly. A disk backup of an older
saved file does not preserve the unsaved editor state. Keep the original outside
the executor's write scope.

## 3. Verify the software contracts on B

```powershell
python scripts/validate_machine_a.py --report native-evidence/offline-on-B.json
```

This tests the Python stack on B. It does NOT run Altium tests. Verify the correct
checkout, interpreter and bridge script are installed before invoking native
commands.

## 4. Capture and inspect real geometry

```powershell
eda-ai-agent native capture `
  --upstream-checkout C:\src\eda-agent `
  --board-path C:\EDA-tests\tiny_eda_ai_test.PcbDoc `
  --out native-evidence\before.json
```

Inspect actual pad positions, net names, layer names and document identity.
The capture contains raw layout-model pages with integer lengths at 10,000 coordinates per mil.
Inspect the normalized `board`, `constraints` and `coverage` alongside the raw capture. The fixture solver accepts supported tasks on the captured board. [Field mapping](NATIVE_NORMALIZATION.md)

## 5. Record session identity

Run `native session` with the same checkout and board flags. Archive the commit, protocol version, script version,
Altium version, workspace and selected instance alongside the capture. The legacy waypoint preview is retired.

## 6. Native execution gate

Machine A's CLI and MCP servers return `NATIVE_EXECUTOR_REQUIRED` for native writes. On Machine B, bind the checkout, exact board path and persistent state directory through `python -m eda_ai_agent.machine_b`. Run `native drc` with a fresh ID on the disposable board. Archive the operation result and its referenced HTML. See [the operator commands and evidence contract](NATIVE_VERIFICATION.md).

## 7. Verify native postconditions

Run a guarded patch with `--durable` for the persistence qualification case. Retain the before capture, submitted patch, native result, receipt, journal and each referenced HTML archive. Verify the archived SHA-256. Repeat `native verify` using its own operation ID and the original patch ID.

| Output field | What to inspect on B |
|---|---|
| `backend`, `receipt.backend` | Pinned upstream observation and native receipt |
| `receipt.checks.checks[]` | Seven entries named native_write, native_readback, target_connectivity, protected_geometry, native_drc, required_rule_coverage and save_reload |
| `status`, `source_revision` on each check | PASS, FAIL, UNKNOWN or NOT_RUN and the capture fingerprint plus report hash |
| `verification.baseline.drc`, `verification.post.drc` | Bound document, batch confirmation, freshness metadata, archive, SHA-256, warnings, violations, available waivers, stop limit, checked descriptors and counts |
| `coverage` within each DRC run | COMPLETE or INCOMPLETE, checked flag per required rule and missing enabled clearance or width kinds |
| `verification.violation_delta` | New, resolved and pre-existing markers, matching tolerance, and total and per-rule increases when truncated |
| `verification.connectivity`, per-run `connectivity` | Required and missing pad pairs, mapped walks, cross-net copper and supporting reanalysis |
| `verification.protected_geometry` | Remainder digests, changed IDs and board fields |
| `verification.disk_before`, `disk` and `reopen` within verification | Changed disk evidence, reopened geometry/rule fingerprints and physical connectivity |
| `release_acceptance` | BLOCKED for contract fake, INCOMPLETE for a single upstream operation. Record the release decision separately after campaign review. |

Qualify a clean edit and one with a known baseline violation. Introduce a new violation away from the task net and inspect the failure. Exercise missing coverage, stale/truncated reports, an interrupted save and a reopen mismatch. Verify a branch on a net with zero initial ratsnest lines. The supplied PowerShell probe collects session and capture evidence only.

## 8. Exercise failures before expanding scope

Try a wrong document, mismatched fingerprint, forbidden path, invalid layer,
clashing waypoint and duplicate operation ID. These must fail before unintended
writes. Test an operator edit between preview and apply. Test a modal dialog and
lost response. Close/crash Altium only on disposable fixtures as part of the
controlled qualification campaign.

An `IN_DOUBT` or SENT receipt blocks retries. Stop the bridge/executor if
necessary, preserve logs and snapshots, inspect actual copper, then reconcile or
restore the known native baseline. Do not delete the receipt and resubmit to
pretend the uncertain operation never happened. Native restoration is currently
an operator action, not an implemented automatic guarantee.

## 9. Return evidence to A

Use a private transfer channel. Send a sanitized capture, request, receipt,
native reports, screenshots where needed, reproduction steps and exact version
inventory. Keep customer designs and credentials out of public GitHub issues.

Fix source on A, rerun offline regression tests, package a new candidate and
repeat affected B tests. Retain historical failures rather than overwriting them
with a later green summary. A two-stage workflow normally includes this feedback
loop; it does not mean only one visit to B is ever required.

## 10. Acceptance is feature-specific

Use B01-B20 in `IMPLEMENTATION_BACKLOG.md`. A successful waypoint addition does
not qualify vias, differential pairs, deletion, library edits, manufacturing
exports or recovery. Release only the exact capability matrix for which native
evidence exists. The architecture supports a broader final product; this probe
is its first native integration experiment.

### Run and replay individual cases

Pass the same Windows-style absolute path to `--board` and `--ack-board`, including
when running `--contract-fake` on Linux. The disposable filename must end in
`_eda_ai_test.PcbDoc`. In a Linux shell, single-quote the path to preserve its
backslashes, for example `'C:\EDA-tests\tiny_eda_ai_test.PcbDoc'`.

Supply the pinned checkout in
`EDA_AI_UPSTREAM_CHECKOUT` or pass `--upstream-checkout`. Keep the same Machine B
state directory across native runs so existing checkpoints and unresolved writes
remain visible.

```powershell
python -m eda_ai_agent.machine_b qualify --cases B02,B03 --state-dir C:\EDA\state --board C:\EDA\tiny_eda_ai_test.PcbDoc --ack-board C:\EDA\tiny_eda_ai_test.PcbDoc --case-dir C:\EDA\cases --evidence-out C:\EDA\results\trial-01.json
```

Each native edit uses the current live baseline. Supply a matching
`Bnn.patch.json` for B03–B06, B08–B10, B12 and B14. B07 takes a
`B07.task.json` for a corridor with nearby diagonal foreign copper. B20 takes
the original `B20.job.json` exported on A. B02 compares a measured
`B02.reference.json` containing board units, the ordered list of layer
`id`, `name` and `order`, a pad ID in `pad` and its centre in `at`.
Coordinates are compared exactly in the recorded units. Prepare matching fresh
copies for cases that require different board contents.

Enable prepared operator scenarios with repeated `--operator-step Bnn` flags.
B01 probes a mismatched document or bridge. B10 drops one consumed create
acknowledgement at the adapter boundary and reconciles the physical result.
B11 reads through an operator-opened modal dialog or stalled bridge. B13 runs
batch DRC with an unavailable checker or known violation. Missing setup produces
`NOT_RUN` with the next operator action. B15–B18 always return `DEFERRED`.
Visual inspection is an operator check. Each case reports the seven check
statuses with a source revision covering its recorded observations.

On A, add `--contract-fake` to exercise the same runner on synthetic disposable
boards. A successful fake case reports `SIMULATED_PASS`, and each simulated
passing check reports `UNKNOWN`. Other case outcomes are `FAIL`, `NOT_RUN` and
`DEFERRED`. Fake release acceptance is always `BLOCKED`. Replay a returned file with
`eda-ai-agent bundle evidence_replay --evidence trial-01.json`. Replay uses the
recorded inputs without opening Altium or changing plan state. Omitting `--evidence-out` writes a fresh file in the state directory’s
`qualifications` folder. Both hosts accept `--hmac-key FILE` for authenticated exchange. Retain the original evidence
privately, including the DRC reports and document paths.

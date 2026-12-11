# Machine B: real Altium qualification

## Purpose

Machine A builds the source, tests and release candidate. Machine B supplies the
native runtime that cannot be reproduced by a Python fixture. Both reads and
writes belong in the qualification campaign. Machine B needs no Claude/Codex
installation and no model API key.

The supplied native adapter is an **experimental operator probe**, not a complete
qualification framework. Complete the backlog's native transaction and coverage
work before testing valuable boards. Test only copies and capture evidence of
what actually happened.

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
Capture data is in the upstream geometry format and its mil units; it is not
`eda-ai-agent.board.v2`. Do not change only the schema name and feed it to the
fixture router. Native normalization is a separate unimplemented work package.

On A, the host AI can inspect this capture and propose explicit waypoints. The
operator then checks them on B. The provided native request template uses
micrometres and the adapter converts those numbers to mils. For high precision,
the production adapter must preserve native coordinates rather than casually
rounding to whole micrometres.

## 5. Preview one explicit connection

Create a request from observed data, with a unique operation ID, concise reason,
current capture fingerprint, exact board path and known layer/net names. Keep the
initial request on one layer. The template's coordinates are placeholders.

```powershell
eda-ai-agent --workspace native-evidence\runtime native preview `
  --upstream-checkout C:\src\eda-agent --request native-request.json
```

The upstream helper checks its supported geometry before writing; preview itself
must not modify the board. Inspect generated segments, constraints and the native
board visually. Confirm that there are no pre-existing errors hidden by an
incomplete snapshot.

## 6. Opt in to the bounded native write

```powershell
eda-ai-agent --workspace native-evidence\runtime native apply `
  --upstream-checkout C:\src\eda-agent --request native-request.json `
  --ack-test-board C:\EDA-tests\tiny_eda_ai_test.PcbDoc
```

The exact path acknowledgment is deliberate. Do not make it an automatically
filled approval in a general-purpose AI tool. The probe writes a SENT receipt
before calling upstream, checks reported placed/failed counts and captures the
board afterward. It does not implement full native transactionality or prove
that every geometric/electrical postcondition is satisfied.

The best probe status is `APPLIED_UNVERIFIED_NATIVE`. Do not relabel it ACCEPTED.

## 7. Perform actual postconditions

Read back created tracks and compare actual endpoints, width, net and layer to
the request. Check that the intended pads are physically connected. Confirm no
unrelated/protected objects changed. Run Altium's native DRC with the intended
rule set; record report, rule coverage, baseline errors and new errors.

Then save the disposable result, close/reopen or reload as appropriate, and
repeat the geometry/connectivity checks. A successful native command response
or a screenshot is insufficient proof of persistence or correct connectivity.

Record each of these separately:

```json
{
  "native_write": "PASS_OR_FAIL",
  "native_readback": "PASS_OR_FAIL_OR_NOT_RUN",
  "target_connectivity": "PASS_OR_FAIL_OR_NOT_RUN",
  "protected_geometry": "PASS_OR_FAIL_OR_NOT_RUN",
  "native_drc": "PASS_OR_FAIL_OR_NOT_RUN",
  "required_rule_coverage": "COMPLETE_OR_INCOMPLETE",
  "save_reload": "PASS_OR_FAIL_OR_NOT_RUN",
  "release_acceptance": "BLOCKED_OR_INCOMPLETE_OR_PASS"
}
```

Do not invent values; placeholders above are a reporting contract, not evidence.
The provided PowerShell probe deliberately leaves checks it cannot execute as
NOT_RUN and the overall release status INCOMPLETE.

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

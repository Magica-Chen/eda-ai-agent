# eda-ai-agent

**Altium-first. Agent-led. Incremental. Evidence-driven.**

An English implementation plan and runnable **alpha reference implementation** for
an Altium CLI / Skill / MCP project. The host AI plans connection order, corridors,
constraints and repairs; deterministic tools propose local geometry and a guarded
service applies bounded changes. `agent_only` is the only implemented mode.

> **Not production-ready.** The offline implementation is executable and tested.
> The native adapter is an experimental probe against a pinned eda-agent checkout,
> with native qualification pending. Offline tests cover the CLI and both MCP
> servers. Altium, Windows and actual AI-host sessions still require qualification.

## Start with the plan

- [Product and implementation plan](docs/IMPLEMENTATION_PLAN.md)
- [Work packages and acceptance gates](docs/IMPLEMENTATION_BACKLOG.md)
- [Implemented versus planned capabilities](docs/CAPABILITY_MATRIX.md)
- [Machine B validation procedure](docs/MACHINE_B_VALIDATION.md)
- [Offline test evidence](docs/machine-a-validation.json)

## What runs now

| Component | Available in this alpha |
|---|---|
| CLI | Structured JSON output; fixtures, decisions, local proposals, preview/apply, verification, checkpoints and replay |
| Routing | Bounded local A*/Dijkstra; finite-width supported-subset geometry; through-via proposals on fixture layers |
| Graph helpers | Independent Dijkstra, Yen K-shortest simple paths and Prim MST implementations with tests |
| Writes/recovery | Atomic fixture edits, same-net replacement, freshness checks, receipts, idempotency and checkpoints |
| MCP | Dependency-free stdio subset for legacy protocol 2025-11-25; optional official SDK v2 adapter |
| Skill | `skills/eda-ai-agent/SKILL.md`, references and an installed-runtime wrapper |
| Native Altium | Experimental capture and waypoint preview on an operator-configured board. Native writes require the planned Machine B executor. |

Not included: whole-board autorouting, PCBWorld Engine, pretrained model weights,
arbitrary script execution, a native rule-normalization pipeline, full native
rollback, schematic/library/placement/manufacturing parity. Their implementation
work is explicitly listed in the plan.

## Install on Machine A

Use Python 3.11 or newer. The core runtime has no third-party dependencies.

```bash
python -m venv .venv
# POSIX:
source .venv/bin/activate
# Windows PowerShell instead:
# .venv\Scripts\Activate.ps1
python -m pip install -e ".[test]"
python scripts/validate_machine_a.py
```

In an offline environment where setuptools and pytest are already installed:

```bash
python -m pip install --no-build-isolation --no-deps -e .
python scripts/validate_machine_a.py
```

The repository is also runnable with `PYTHONPATH=src python -m eda_ai_agent ...`.
The checked-in test evidence reflects the environment where it was actually run;
the included Windows CI matrix is configuration, not proof it has run.

## Exercise a complete offline read/write loop

```bash
eda-ai-agent --workspace work/demo init --board examples/board.json
eda-ai-agent --workspace work/demo capabilities
eda-ai-agent --workspace work/demo snapshot
eda-ai-agent --workspace work/demo decision \
  --summary "Connect SIGNAL on Top around KEEP1; preserve other geometry and avoid vias."
eda-ai-agent --workspace work/demo route propose \
  --task examples/task.json --algorithm astar --out work/candidate.json
eda-ai-agent --workspace work/demo route preview --patch work/candidate.json
eda-ai-agent --workspace work/demo route apply --patch work/candidate.json
eda-ai-agent --workspace work/demo verify
eda-ai-agent --workspace work/demo history
```

`route apply` writes the fixture store, not Altium. Its versioned receipt records
`backend=fixture` and `status=APPLIED_UNVERIFIED`. See [routing contracts](docs/CONTRACTS.md). Verification deliberately reports native DRC as `NOT_RUN`
and production acceptance as `INCOMPLETE`, even when the modeled connection is
complete. Run the same patch again to inspect the idempotent receipt rather than
duplicating copper.

To restore the auto-checkpoint, take the `checkpoint_id` from the receipt and the
current fingerprint from `snapshot`:

```bash
eda-ai-agent --workspace work/demo checkpoint restore \
  --id CHECKPOINT_ID --expect CURRENT_FINGERPRINT
```

An old patch cannot be silently re-applied after restoration; create a fresh task
against a new snapshot when a new mutation is intended.

## Exercise Machine-A-to-Machine-B fixture replay

Export **before** applying the candidate to its source workspace:

```bash
eda-ai-agent --workspace work/source init --board examples/board.json
eda-ai-agent --workspace work/source route propose \
  --task examples/task.json --out work/replay-candidate.json
eda-ai-agent --workspace work/source bundle export \
  --patch work/replay-candidate.json --out work/job.json
# Copy job.json to the other machine; this is still a fixture test.
eda-ai-agent --workspace work/receiver bundle run --file work/job.json
```

SHA-256 detects changed content; it is not authentication against a malicious
sender who can replace the payload and hash. Transfer only trusted authorized
jobs. A native job executor is a separate planned work package.

## Use with an AI host

Install the Skill directory using your host's supported Skill location, and make
this Python runtime available in that host's environment. Keep runtime code in
this package; the Skill is instructions and references, not a second solver.

Start either MCP transport with an operator-selected workspace. Use `eda_init`
with an inline board to initialize a new workspace.

```bash
eda-ai-agent --workspace /ABSOLUTE/PATH/TO/WORKSPACE mcp
```

`config/mcp.example.json` shows a representative stdio launch configuration;
actual registration syntax depends on the client. This built-in adapter pins the
legacy 2025-11-25 protocol and implements initialization, ping, tools/list and
tools/call. A real Claude/Codex client compatibility session is still required.

An optional adapter uses the official MCP Python SDK v2:

```bash
python -m pip install ".[mcp-sdk]"
eda-ai-agent --workspace /ABSOLUTE/PATH/TO/WORKSPACE mcp-sdk
```

Subprocess tests exercise the fixture lifecycle on the legacy server and official
SDK 2.3.0 with the 2025-11-25 handshake. Both accept inline arguments and return
the CLI result envelope. The CLI also accepts those arguments through `--args`.
Use `--out` on document-producing commands to write the document atomically.
The [command reference](skills/eda-ai-agent/references/commands.md) lists the flags and tool names.

Suggested first host task:

> Use eda-ai-agent to inspect this workspace. Explain the scope and constraints of
> the next ordinary-signal connection, produce a local candidate, preview it,
> apply only an accepted candidate, read back and report which checks remain
> unverified. Do not call an autorouter or silently change design rules.

## Native Machine B probe

This intentionally uses existing DelphiScript execution infrastructure rather than
shipping guessed Pascal APIs. On a disposable native board, install and start the
upstream bridge following its own instructions, at this exact clean revision:

```text
salitronic/eda-agent
ba0a11494a9f870b0640615fe6f0758451e41467
```

Install this package and the upstream dependencies on Machine B. The bridge must
be attached to the correct Altium session. No model or coding agent is needed on B.

```powershell
eda-ai-agent native capture `
  --upstream-checkout C:\src\eda-agent `
  --board-path C:\EDA-tests\tiny_eda_ai_test.PcbDoc `
  --out native-evidence\before.json
```

Prepare `examples/native-waypoints.template.json` from actual inspected data;
never use its placeholder coordinates. The capture is **raw upstream geometry**,
not the fixture schema. The probe request explicitly uses integer micrometres;
the adapter converts to the upstream mil interface.

```powershell
eda-ai-agent --workspace native-evidence\runtime native preview `
  --upstream-checkout C:\src\eda-agent --request native-request.json `
  --board-path C:\EDA-tests\tiny_eda_ai_test.PcbDoc
```

The preview checks single-layer waypoints. Native write commands return
`NATIVE_EXECUTOR_REQUIRED` on the CLI and both MCP servers. Work package A15
owns Machine B execution and exact-path operator acknowledgement.

Read [Machine B validation](docs/MACHINE_B_VALIDATION.md) before native use.

## Project layout

```text
src/eda_ai_agent/     domain checks, geometry, algorithms, service, CLI, MCP, native probe
skills/eda-ai-agent/  host-agent workflow and reference instructions
examples/            synthetic board/task and native-request template
scripts/             validation runners
config/              client launch example
tests/               offline and protocol tests
.github/workflows/   proposed Linux/Windows offline test matrix
docs/                implementation plan, backlog, native procedure, evidence and limits
```

## Licensing and dependency scope

New code in this reference implementation is provided under Apache-2.0. Upstream
code is not vendored; installing/redistributing the optional bridge retains its
own license obligations. See `NOTICE`, `THIRD_PARTY_NOTICES.md` and the plan's
source list. Do not infer the license of future model weights or datasets from a
code repository's license. No name availability, trademark or package-index
reservation has been performed for `eda-ai-agent`.

# eda-ai-agent: Product and Implementation Plan

**Version:** 0.1 design baseline  
**Date:** 2026-12-11  
**Target:** Altium Designer only  
**Default routing policy:** `agent_only`  
**Delivery model:** Stage A - complete implementation and offline qualification; Stage B - real Altium qualification and corrective development.

## 1. Product decision

Build an independent Altium-first CLI / Skill / MCP project. Preserve the proven Python-to-DelphiScript file-IPC approach from eda-agent, but own the task contracts, planning workflow, edit permissions, algorithm helpers, evidence and acceptance gates.

The product is not merely a natural-language wrapper around existing Altium commands. Its differentiating behavior is the host AI's ability to understand a constrained design objective, examine the board, choose a strategy, request a bounded experiment, interpret the actual result and revise the strategy. Commands are the means of executing that reasoning, not the product's entire purpose.

The guiding statement is:

> Let an AI work like a PCB engineer: inspect, identify a connection or repair, explain the decision briefly, consider alternatives, make a limited change, inspect the result and continue. Let deterministic code handle exact geometry and validation. Keep Altium authoritative.

"Like an engineer" does not mean emulating a mouse or asking a model to calculate every coordinate. It also does not mean exposing hidden chain-of-thought. Transparency means externally useful decisions, constraints, alternative candidates, observed outcomes and change records.

### Commitments

- Altium is the only production editor. No KiCad projection or PCBWorld Engine dependency.
- Reuse the eda-agent bridge approach and selected audited APIs; do not rewrite the editor integration unnecessarily.
- CLI and MCP call the same application service and enforce the same policy.
- The Skill teaches the host agent the workflow. It is not a second implementation of business logic.
- The host coding agent supplies the LLM initially. A separate model API and provider billing layer are not required.
- Include reads AND writes in Stage A development. Machine B is for physical integration validation, not the first implementation of mutations.
- No production-readiness claim before native readback, DRC, persistence and recovery evidence exists.

### Non-goals for the first release

Do not implement an arbitrary-board optimal router, a KiCad/Allegro backend, a graphical IDE, a trained reinforcement-learning policy, a new full push-and-shove kernel, or an SI/PI signoff tool. Do not promise complete easyeda-agent feature parity merely because similarly named commands exist.

The first release can provide a broad EDA command surface while supporting a deliberately narrower set of reliably qualified routing tasks. Unsupported capabilities must be visible, not simulated as successes.

## 2. Functional scope and command families

The target product must eventually support the following command families. These are **target APIs**, not a claim that every command is present in the attached alpha. See `CAPABILITY_MATRIX.md` for the actual implementation boundary.

| Family | Target operations | Required evidence |
|---|---|---|
| `session` | doctor, attach, inspect versions, capabilities, disconnect | Correct Altium instance, document identity and bridge compatibility |
| `project` | inspect, open, create, save, checkpoint, restore | Exact paths, unsaved-state policy, successful save and reopen |
| `pcb` | snapshots, rules, components, pads, nets, layers, outline, keepouts | Geometry completeness, units, native identity and rule coverage |
| `edit` | create/update/delete tracks, vias and other supported primitives | Bounded patch, readback and protected-object invariants |
| `route` | task, propose, preview, apply, inspect, repair, verify | Physical connectivity, legal geometry, explicit unsupported constraints |
| `place` | move/rotate components, functional-block proposals, review | Locked anchors, clearance, netlist identity and changed copper handling |
| `schematic` | read/edit components, wires and labels; compile; ERC; compare connectivity | No fabricated pin mapping, ERC and schematic/PCB consistency |
| `library` | symbol/footprint inspection and creation, pin-pad mapping, evidence | Datasheet evidence, units, pin 1, footprints and instance checks |
| `copper` | pours, plane connections, return-via proposals, supported cleanup | Updated fills, resolved nets and post-operation DRC |
| `check` | native DRC, supported DFM checks, rule coverage, unresolved items | Per-check PASS/FAIL/UNKNOWN/NOT_RUN with source revision |
| `export` | BOM, netlist, fabrication/assembly outputs | Explicit file creation, correct target/version and output verification |
| `workflow` | decision records, jobs, replay, receipts, pause/resume, reports | No stale execution, idempotency, interruption evidence |

A command must have a typed input, typed output, effect classification, preconditions, implementation state and native-validation state. A generic script or process invocation is not a substitute for missing typed actions.

### Product completeness

For the first qualified release, define the exact supported matrix up front. "Complete" means every committed capability in that matrix has read/write implementation, negative tests, documentation and native evidence. It does not mean every operation available anywhere in Altium.

## 3. Architecture

```text
Machine A: host AI (Claude / Codex / another compatible agent)
          |                              |
       Skill + CLI                    MCP client
          +--------------+---------------+
                         |
                 Application service
       +-----------------+-----------------+
       |                 |                 |
   Intent / task     Board + rules     Evidence store
   and permissions   representation    and checkpoints
       |                 |                 |
       +--------- Local solver tools ------+
                         |
                 Validated candidate patch
                         |
        offline task transfer OR authenticated relay
                         |
Machine B: thin executor and transport adapter
                         |
           pinned eda-agent Python bridge
                         |
          local request/response file IPC
                         |
             persistent DelphiScript host
                         |
          live Altium design and native checks
```

### Separate the layers

**Agent policy:** selects objectives, connection order, corridors, layer preferences, permissible local changes and retry strategy. It can revise a plan based on evidence but cannot override mandatory constraints.

**Algorithm tools:** produce bounded proposals. They cannot write to Altium or secretly route unrelated nets.

**Application service:** validates schema, freshness, constraints, policy and edit scope. It owns operation IDs, receipts and the connection between intent and mutations.

**Altium adapter:** translates explicitly supported operations, invokes the bridge, captures native results and exposes capability limitations. It must not infer that a command succeeded just because IPC returned.

**Execution host:** runs on Machine B without an LLM. It serializes authorized work and returns evidence; it does not invent new routing decisions when Machine A is disconnected.

### Source reuse boundary

The pinned upstream source uses per-request files `request_<id>.json` and `response_<id>.json`, with protocol version 2. Keep the existing transport rather than inventing an incompatible request schema. The alpha imports the upstream package on Machine B; it does not vendor the upstream source or redistribute its engine [S1].

The upstream `pcb_route_path` helper accepts explicit waypoints, constructs straight/45-degree legs and checks clashes before writing. This is compatible with agent-only incremental execution: the agent chose the route, and the helper performs bounded geometry. It is not the whole-board autorouter [S2].

Do not directly expose upstream `pcb_autoroute`, `pcb_route_round`, generic process execution or arbitrary script evaluation. A single unrestricted escape hatch would invalidate the routing policy.

## 4. What the AI actually does

The host agent works through this state machine:

```text
OBSERVE -> FORM_TASK -> PROPOSE -> COMPARE -> PRECHECK -> APPLY
   ^                                               |
   |                                        READBACK + CHECK
   |                                               |
   +--- REPLAN <--- REJECT / RECOVER <--- failure ---+
                                                   |
                                              ACCEPT_STEP
                                                   |
                                      NEXT_TASK or FINAL_REVIEW
```

A task describes a physical connection, not just a net name. In the full model, source and destination can be already-connected copper components, rather than only individual pads. The alpha begins with pad-to-pad tasks.

Before execution the agent records a concise decision packet:

- Objective and evidence from the current snapshot.
- Allowed nets/objects, corridor, layers, width and via budget.
- Protected objects and which existing copper may be replaced.
- Alternative considered and reason for selecting this bounded experiment.
- Expected connectivity and checks; stop/replan conditions.

This is not a request for private internal reasoning. A short statement such as "Use the upper corridor to preserve the only lower escape path; keep this connection on Top with no vias" is sufficient when backed by the snapshot and task fields.

### Avoid token-by-token drafting of copper

One tool call may propose or apply all segments belonging to one connection. Each segment remains traceable, but each does not need a separate model turn. Read geometry numerically; use images to support spatial interpretation, not to guess connectivity.

### Permission and autonomy

The operator approves an edit scope, not necessarily every individual segment. Within that scope the agent may iterate autonomously under budgets. Require new authorization for changing netlist connectivity, board outline, locked geometry, rule values, protected signals or an expanded modification region.

When a candidate fails, return structured evidence: blocking object IDs, violated rules, permitted alternatives, search budget status and affected connections. Do not return only "routing failed".

### No-path handling

A search failure means no route was found in the chosen discretization, corridor, layer set and budget. It is not a proof of physical unroutability. The agent may widen the corridor, try another permitted layer, reserve a different path, or request authorized local rip-up. It must not repeat the same failed request indefinitely.

## 5. Routing policy and algorithms

### Default: agent_only

Disable all whole-board/net-level autorouter entrypoints in the service and adapter allowlist. Local pathfinding is allowed only for a named connection and bounded edit scope. No hidden final autoroute pass, DSN/SES routing escape, or arbitrary macro path.

The optional `seed_once_then_agent` mode is postponed. If later implemented, require explicit operator enablement, run against a disposable candidate, persist the one-attempt flag before dispatch, count uncertain/time-out runs as spent, and restore the baseline unless partial results are explicitly validated and accepted. It is NOT implemented in this alpha.

### First algorithm set

| Algorithm | Role | Limits |
|---|---|---|
| A* | Primary local path proposal | Optimality only for the represented graph and cost model |
| Dijkstra | Baseline and correctness oracle for small path graphs | More expansions, no claim of whole-board optimality |
| Yen K-shortest simple paths | Alternative choices on small topology/corridor graphs | Not automatically K useful PCB routes; candidates still need geometry checks |
| Prim MST | Initial multi-terminal connectivity proposal | Not a Steiner optimum, not electrical topology and not obstacle-aware |
| Bounded rip-up/reroute | Agent-authorized repair of a limited neighborhood | Proposed next; not a whole-board negotiation loop |

The alpha contains independent Python implementations of A*/Dijkstra, Yen and Prim. A*/Dijkstra are integrated into local route proposals. Yen/Prim are generic, tested helpers; do not misrepresent them as integrated advanced PCB routing engines.

### Search representation

Include x/y, layer, incoming direction and vias-used where those quantities affect future legality or cost. Use nonnegative path, via and bend costs; hard violations remove transitions rather than becoming expensive preferences. The heuristic must remain a lower bound if optimality is claimed.

Grid search proposes a finite-width trace, not a path of ideal points. Check segment capsules against actual obstacle geometry; evaluate via copper on every traversed layer. The full implementation must support exact pad access, off-grid terminals, rotated/non-circular pads, board cutouts, arcs, pad stacks and scoped rule resolution before those cases are declared available.

The alpha uses integer micrometres, circular pads/vias, rectangular boards/keepouts and straight octilinear tracks. It rejects unsupported data. A production schema must preserve Altium native precision through explicit rational or native-integer conversion; never silently round a real design into this fixture model.

### Deliberately postpone native shove

Track creation does not automatically invoke Altium's interactive shove engine. Start with walkaround and explicit scoped replacement. Add shove only after a controllable native API or a separately qualified solver exists. Do not assert that adopting PCBWorld's agent pattern also imports its KiCad geometry capabilities.

## 6. Rules and electrical intent

Borrow the workflow discipline of jlc-pcb-layout-skill: traceable values, explicit checks, change journals, and UNKNOWN never becoming PASS [S3]. Do not import its entire table as universal truth.

Use three categories: project hard constraints, evidence-backed engineering recommendations, and optional aesthetic preferences. Record rule origin, revision, scope, units, assumptions, precedence and verification method.

Resolve applicable Altium rules through their actual scope and priority semantics, not one global clearance. Treat unsupported mandatory rules as blockers. A conflict between design intent and the native project is a discrepancy to resolve explicitly, not permission for the agent to silently rewrite project rules [S4].

Represent differential coupling, topology, length/delay targets, reference planes and protected nets early, even when the solver cannot handle them. Refuse an unsupported specialized task rather than independently routing a pair and announcing success. DRC is not an SI/PI certification.

## 7. Data and mutation contracts

The full runtime needs versioned contracts for `BoardSnapshot`, `ConstraintSet`, `RoutingTask`, `CandidatePatch`, `ExecutionReceipt`, `CheckReport` and `TransferBundle`.

A candidate carries board identity, base revision/fingerprint, constraint fingerprint, task and reason, additions, updates, deletions, protected-object assumptions, expected connectivity delta and maximum mutation budget.

Snapshots distinguish physical connectivity from declared net labels. Preserve original IDs plus geometric provenance; editor normalization may split or replace native objects. Compare meaningful connectivity and geometry, not only segment counts.

### Execution lifecycle

```text
PROPOSED -> PRECHECKED -> PREPARED -> SENT
                                      |
                 +--------------------+--------------------+
                 |                    |                    |
          APPLIED_UNVERIFIED       REJECTED              IN_DOUBT
                 |                                         |
          READBACK_VERIFIED                        RECONCILE; no blind retry
                 |
          NATIVE_CHECKED -> SAVED -> REOPEN_VERIFIED -> ACCEPTED
```

A prepared mutation contains a recoverable baseline. An uncertain write is never automatically repeated. Operation IDs bind to payload hashes; an ID reused for different content is rejected. Replaying a receipt after rollback must not recreate its old mutation.

In the fixture store, board state and receipts are committed in one atomic file replacement. This does not establish crash-safe native Altium transactions. Native Undo uses editor mechanisms and requires separate qualification [S5]. Save a disposable native checkpoint, control the active document, serialize writes, capture actual results and reconcile failure states.

A Python lock prevents this executor from racing with itself. It does not prevent a person or another automation tool from editing Altium. The native adapter needs session ownership, document identity checks and postcondition reconciliation; Stage B must test these races.

## 8. Machine A / Machine B: exactly two delivery stages

### Stage A - implement the whole agreed capability matrix and qualify offline

Machine A has the coding agent and development tools; no Altium is assumed. Implement both read and write paths, both CLI and MCP, the Skill, local solvers, mutation policy, recovery, schemas and deployment harnesses.

Use synthetic fixtures and a contract-test backend. These validate Python behavior, not Altium semantics. Native-only APIs must have explicit unverified status; test doubles must never generate a native pass certificate.

Develop workstreams in dependency order, but do not ship a read-only intermediate product as the required Machine-B trial. The planned trial package contains read/write operations together, with safe opt-in gates for live writes.

Deliver:

- Source tagged at a fixed commit, tests, documentation and API schemas.
- Wheels/install instructions and version inventory; a Windows-compatible dependency set for Machine B.
- Pinned upstream bridge source revision and hashes of any local changes.
- Synthetic board/task fixtures, adversarial cases and expected outcomes.
- Native validation scripts, operator checklist and report schema.
- A manifest showing implemented, simulated, native-unverified and unsupported features separately.

Exit gate A: all declared Stage-A code and contract tests pass, policy bypasses are tested, offline CLI/MCP workflows execute, every live action has a qualification case, and the release candidate can be installed from its package. Passing the alpha's tests does NOT mean this entire backlog has been completed.

### Stage B - install once, validate against real Altium, repair from evidence

Machine B needs Windows, a licensed Altium installation, the Python execution host and the compatible bridge scripts. It does not need Claude, Codex or a model key. Use disposable test designs first.

Run the complete read/write qualification in one campaign: compatibility handshake, geometry capture, safe writes, readback, local routing, replacement, protection/refusal cases, native DRC, save/reopen, interruption and recovery. Produce structured evidence for every case.

Return the evidence to Machine A, fix source there, build a new candidate and rerun only the affected cases plus regressions. "Two stages" is an organizational split, not a promise that native qualification will succeed on the first attempt.

Exit gate B: the exact Altium version and bridge revision pass the agreed matrix. All unknowns are resolved or explicitly excluded from the supported release scope. A native failure blocks release of the affected feature; it cannot be converted into a pass by a fixture result.

## 9. Two-machine execution modes

**Default: offline exchange.** B captures observations; transfer them to A; the AI plans a bounded operation; transfer the job to B; B executes and returns evidence; A decides the next move. This is useful without SSH and without an AI installation on B. An offline executor must stop on unexpected results rather than fabricate the AI's next decision. The offline job and evidence contracts support fixture replay and bounded native execution. [Operator workflow](JOB_BUNDLES.md)

**Later: authenticated live relay.** A's CLI/MCP client talks to B's thin host through an authorized SSH tunnel or authenticated endpoint. Keep DelphiScript IPC local to B. The AI stays on A and can react to real feedback interactively. Do not assume SSH is installed or expose an unauthenticated bridge port.

GitHub carries source and release artifacts. It should not be the default transport for confidential PCB files, native snapshots or logs containing design data. Logs need a redaction and retention policy. Local stdio MCP avoids introducing an HTTP attack surface in the first version.

## 10. Validation and benchmark design

Use success metrics in this order: protected content preserved; supported constraints respected; target connections completed; no previously accepted connections broken; actual save/reopen succeeded; then wire length, via count, edit churn and model/tool cost.

Do not reward a shorter but incomplete board. Do not treat a successful command response as successful physical connectivity. Do not count unrepresented constraints as passed.

Benchmark an ordinary-signal set first, then adversarial cases: narrow corridors, competing nets, rotated/off-grid pads, same-net overlaps, vias with hidden-layer blockers, layer/name/unit conversion, stale snapshots, dialogs, wrong documents and response loss. Unsupported cases should refuse safely and be counted separately from solved cases.

Compare host-agent planning with deterministic local search under the same budgets. An optional external router benchmark must be isolated from production `agent_only` operation; it must never become a hidden runtime fallback.

Record host model identity, prompt/Skill revision, code commit, rule fingerprint, random seed where relevant and every accepted/rejected task. Client integration tests must include both CLI and MCP entrypoints.

## 11. License and provenance policy

Keep independent implementations separate from copied code. Importing the upstream bridge does not eliminate its license obligations. The selected upstream eda-agent code is Apache-2.0; the reference rule skill is MIT; easyeda-agent's license includes an Apache-2.0 exception for its beautify subtree [S6-S8]. Preserve required notices for any reused source.

This repository includes no PCBWorld engine, checkpoint weights or PCBRouteAgent source. Referencing their architecture is not a claim of dependency. Still audit transitive runtime packages and assets before distribution; "not an autorouter" is not a legal exemption.

Do not assume published benchmark boards, library assets or model outputs inherit a repository's code license. Maintain a dependency inventory, provenance records and release notices.

## 12. Current implementation boundary

The attached alpha is a runnable vertical slice, not the completed product. It implements fixture snapshots, bounded A*/Dijkstra proposals, geometric candidate checks, atomic fixture edits, replacement, idempotency, checkpoints, restoration, audit records, transfer/replay, CLI and legacy MCP stdio. Yen and Prim helpers are included and tested.

It also includes a source-pinned, experimental Machine-B adapter that captures raw native geometry and invokes an explicit-waypoint precheck/write helper. It never saves automatically, reports native results as unverified, persists uncertain-write states and refuses blind retries. It does not normalize arbitrary native boards into the fixture model or provide a qualified native patch/rollback pipeline.

See the backlog for the work required to complete Stage A. Native Altium execution, Windows behavior, the optional official SDK v2 adapter and real Claude/Codex sessions remain untested in the supplied environment. The evidence report records this explicitly.

## Sources

[S1] eda-agent bridge, inspected at commit `ba0a11494a9f870b0640615fe6f0758451e41467`: https://github.com/salitronic/eda-agent/blob/ba0a11494a9f870b0640615fe6f0758451e41467/src/eda_agent/bridge/altium_bridge.py

[S2] eda-agent explicit-waypoint helper, same commit: https://github.com/salitronic/eda-agent/blob/ba0a11494a9f870b0640615fe6f0758451e41467/src/eda_agent/tools/copper_edit.py

[S3] Reference workflow and rules: https://github.com/nengjiazhi-stack/jlc-pcb-layout-skill/tree/main/jlc-pcb-layout

[S4] Altium rule scoping and priority: https://www.altium.com/documentation/altium-designer/pcb/defining-scoping-managing-design-rules

[S5] Altium scripting and Undo coordination: https://www.altium.com/documentation/altium-designer/scripting/script-example-analysis

[S6] eda-agent license: https://github.com/salitronic/eda-agent/blob/main/LICENSE

[S7] Reference skill license: https://github.com/nengjiazhi-stack/jlc-pcb-layout-skill/blob/main/LICENSE

[S8] easyeda-agent license and component exception: https://github.com/zhoushoujianwork/easyeda-agent/blob/main/LICENSE

[S9] easyeda-agent workflow reference: https://github.com/zhoushoujianwork/easyeda-agent/tree/main

[S10] PCBRouteAgent method reference, no runtime dependency: https://github.com/chip-ai-agent/PCBRouteAgent

[S11] PCBWorld method reference, no runtime dependency: https://github.com/LGAI-Research/PCBWorld

[S12] Official MCP Python SDK: https://py.sdk.modelcontextprotocol.io/

[S13] Implemented legacy MCP lifecycle: https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle

[S14] Altium scripting API compatibility caveat: https://www.altium.com/documentation/altium-designer/scripting

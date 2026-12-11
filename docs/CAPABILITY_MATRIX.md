# Capability and evidence matrix

Last implementation baseline: 0.1.0a1. This file distinguishes runnable code,
contract tests and real editor qualification. Check the generated validation
report for the actual test count; do not infer native qualification from it.

| Capability | Implemented | Tested here | Actual Altium |
|---|---|---|---|
| CLI JSON input/output and failure codes | Shared registry, inline arguments and atomic file output | Subprocess parity and error-envelope tests | Not applicable to editor semantics |
| Versioned contract schemas and capability registry | Published schemas, strict validation, CLI and MCP discovery | Schema agreement, refusals and exact-unit migration | NOT_RUN |
| Board v2 fixture snapshot | Rich geometry, layer order, coverage, rule provenance | Shape, scope, identity and unit tests | Capture implemented, Machine B NOT_RUN |
| Local A*/Dijkstra route proposal | Integer octile costs, deterministic ties and expansion, heap and corridor budgets | 240 seeded A*/Dijkstra comparisons, candidate inspection and byte-for-byte replay | Not qualified |
| Connection plans and reservations | Durable host order, Prim suggestions, layer-specific hard reservations, scoped grants and receipt-driven verification | CLI, legacy MCP and SDK state parity, stale grants, native journal checks | Contract fake, Machine B NOT_RUN |
| Bounded neighbourhood repair | Compound fixture patch routes the target and restores broken pad pairs within the grant | Authorized crossing detour, scope refusals, attempt budgets and checkpointed displacement history | **Round-1 deferral**. Native compound repair execution requires multi-net readback and verification |
| Physical route alternatives | **Round-1 deferral**. `route.alternatives` requires waypoint routing and independent inspection of each candidate | Yen enumerates loopless paths on a supplied graph | Deferred |
| Trace width/clearance/edge capsule checks | Exact squared-distance comparisons and half-unit radii | Sampled geometry oracle, exact tangencies and one-unit violations | Not Altium DRC |
| Through, blind and buried vias in local search | Separate track layers, drill spans and per-layer copper | Intermediate-layer blockers, removed lands and hole spacing | NOT_RUN |
| Guarded same-net replacement | Fixture track/via delete and create, deterministic candidate IDs | Old values, mutation budget and expected pad-pair delta | NOT_RUN |
| Adversarial cases and solver benchmarks | Synthetic geometry, deterministic budgets, fake wire and disk faults | A*/Dijkstra fixture outcomes and per-transition crash tests. [Generated test matrix](TEST_MATRIX.md) | NOT_RUN |
| Machine B qualification and offline replay | B01–B14, B19 and B20 with recorded inputs and per-check results. B15–B18 deferred | Contract-fake campaign, replay, tampered evidence and operator gates | NOT_RUN. Fake release acceptance is BLOCKED. [Runner procedures](MACHINE_B_VALIDATION.md#run-and-replay-individual-cases) |
| Offline job and evidence exchange | Offline compilation, bounded execution, SHA-256 and optional HMAC, redaction and receipt-based import | Fixture replay, two-workspace contract fake, stop/replay and frontend parity | Machine B qualification NOT_RUN. [Operator commands](JOB_BUNDLES.md) |
| Native patch compilation and execution | Guarded track/arc create, update, delete and replacement. Through-via creation with style and drill-pair evidence | Contract fake, including partial writes, unrelated changes and independent readback | NOT_RUN |
| Existing via resize, move, span change and deletion | **Round-1 exclusion**. Via rows omit lock state. Geometry-map deletion matches ordinal and XY without verifying lock, net, dimensions or address. | Compiler protection refusals | NOT_RUN |
| Locked/protected object refusal | Fixture policy and A04 live identity/lock checks before each native write | Lock, ownership, ambiguity, stale address and protected net refusals | NOT_RUN |
| Target and branch connectivity | Physical pad-seeded walks joined to normalized copper, baseline pair preservation, supporting ratsnest reanalysis | Contract fake, capped/ambiguous walks and broken branch with zero ratsnest lines | NOT_RUN |
| Protected geometry | Whole-patch A05 remainder with live identities and native source digests | Changed IDs and source-only drift | NOT_RUN |
| Batch DRC and mandatory rules | Archived per-run HTML and SHA-256, checked descriptors and first-100 marker delta | Stale, stopped, missing, truncated and pre-existing violations | NOT_RUN |
| Requested durable patch | Verified save, geometry/rule fingerprints and fresh walks after reopen | Changed addresses, failed reopen, uncertain save and fake release gate | NOT_RUN |
| Idempotent patch receipts | Atomic fixture store and per-document Machine B journal | Replay, conflict, process interruption, per-step sync and cross-workspace refusal | NOT_RUN |
| Checkpoint, reconcile and restore | Fixture checkpoints and verified native save-copy, discard-close, backup, replacement and reopen | Contract fake, including unsaved copper, partial replacement and failed restore | NOT_RUN |
| Machine B single writer and persistence | OS lock, upstream claim, recorded lease break, explicit save and reopen | Contention, dead process, disk change and fresh row identities | NOT_RUN |
| Decision/event log | Yes | Yes | Native receipts available but unqualified |
| Fixture replay bundle | Yes | Yes | Not a native job-bundle executor |
| Built-in legacy MCP stdio | 2025-11-25 handshake and registry-generated tools | Compared fixture commands, refusals and final state against the CLI | NOT_RUN |
| Official MCP SDK v2 stdio | Registry-generated tools with the same service policy | SDK 2.3.0 subprocess handshake, discovery, lifecycle and refusal parity | NOT_RUN |
| Upstream bridge pin and document identity | Clean commit, script/protocol handshake, named open/focused board and in-call targeting | Contract-tested against the fake and an upstream singleton stand-in | NOT_RUN |
| Native session and capture | Operator-selected board, paged layout and identity reads, rules and stack between stamps | Contract fake | NOT_RUN |
| Scoped PCB copper, rule and verification primitives | Private typed adapter, guarded row writes, exact via mil text, batch DRC and connectivity probes | Contract fake, including partial and uncertain outcomes | NOT_RUN |
| Named document persistence | Save/copy/close/fixed reopen and ownership operations | In-memory persistence and identity tests | NOT_RUN |
| Legacy explicit-waypoint probe | Preview retired, native writes gated | Frontend refusals and legacy receipt/replay tests | NOT_RUN |
| Rich rule extraction and native snapshot normalization | Exact coord geometry, protected identities, rule precedence, top-layer width evidence and coverage | Two- and four-layer fixture routing, ambiguity and refusal tests | NOT_RUN |
| Schematic, library, placement, pours, manufacturing output | Product backlog | Not implemented | NOT_RUN |
| Whole-board autorouting / optional one-shot seed | Intentionally absent | Policy refusal tested | Disabled |
| PCBWorld/KiCad engine or pretrained policies | Not a dependency | Not applicable | Not used |

## Geometry limitations

Board v2 preserves native integer coordinates or integer micrometres, together with pad stacks, arcs, cutouts, regions, fills, polygons and rule scopes. The fixture solver checks exact or outward-bounded pad stacks, drills, copper arcs, fills, regions with holes, board boundaries and cutouts. Off-grid terminal access and per-layer indexed searches are tested. Native capture, protected readback and physical-walk identity remain separate checks. A partial-span via in a native walk requires stronger evidence for connectivity. Unsupported task geometry and mandatory rules produce explicit refusals. See [the solver and budgets](SOLVER.md), [the contract formats](CONTRACTS.md), [native edit coverage](NATIVE_EDITS.md), [native verification](NATIVE_VERIFICATION.md) and [Machine B recovery](NATIVE_RECOVERY.md).

The geometric connectivity model regards touching same-net copper on a shared
layer as connected and supported vias/pads as joining their declared layers. It
does not model thermal reliefs, plane splits or fabrication processes. It is not
a native electrical-signoff checker.

## Known gaps that are intentional release blockers

- Native capture coverage and identity joins still need Machine B qualification. See [the field mapping](NATIVE_NORMALIZATION.md).
- No complete native rule coverage/precedence translation.
- Machine B qualification must exercise partial-write recovery, directory flushes and checkpoint replacement on the operator’s filesystem.
- No proof that native Undo, save/reopen or DRC work on the user's version.
- No native write access from the shipped MCP tools.
- No authenticated live A-to-B relay yet.
- No trained model or automatically selected electrical topology.
- No performance qualification on large real boards.

A successful fixture demo is useful engineering evidence, but is not evidence
that the full product plan is completed or that a native board is ready to build.

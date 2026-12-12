# Capability and evidence matrix

The Altium-only native executor uses the script project and Python transport shipped in the wheel. Live qualification remains **NOT_RUN**. [Bridge provenance](../config/bridge-provenance.json)

The implementation column follows the command registry. Offline contracts exercise fixture behavior, contract-fake native operations and refusal paths. Each implemented or partial command has a test selector in the coverage matrix. No live Altium qualification has been recorded. [Command coverage](TEST_MATRIX.md) · [Machine A validation](machine-a-validation.json)

<!-- generated -->

| Command | Implementation | Tested on A | Native Altium |
|---|---|---|---|
| `capabilities` | implemented | Offline contract | NOT_RUN |
| `init` | implemented | Offline contract | NOT_RUN |
| `upgrade` | implemented | Offline contract | NOT_RUN |
| `snapshot` | implemented | Offline contract | NOT_RUN |
| `decision` | implemented | Offline contract | NOT_RUN |
| `route.propose` | partial | Offline contract | NOT_RUN |
| `plan.create` | implemented | Offline contract | NOT_RUN |
| `plan.status` | implemented | Offline contract | NOT_RUN |
| `plan.next` | implemented | Offline contract | NOT_RUN |
| `plan.reserve` | implemented | Offline contract | NOT_RUN |
| `plan.release` | implemented | Offline contract | NOT_RUN |
| `plan.authorize` | implemented | Offline contract | NOT_RUN |
| `plan.record` | implemented | Offline contract | NOT_RUN |
| `route.repair_propose` | partial | Offline contract | NOT_RUN |
| `route.preview` | implemented | Offline contract | NOT_RUN |
| `route.apply` | partial | Offline contract | NOT_RUN |
| `verify` | partial | Offline contract | NOT_RUN |
| `checkpoint.create` | implemented | Offline contract | NOT_RUN |
| `checkpoint.restore` | implemented | Offline contract | NOT_RUN |
| `history` | implemented | Offline contract | NOT_RUN |
| `bundle.native_export` | partial | Offline contract | NOT_RUN |
| `bundle.evidence_import` | partial | Offline contract | NOT_RUN |
| `bundle.evidence_replay` | implemented | Offline contract | NOT_RUN |
| `bundle.export` | implemented | Offline contract | NOT_RUN |
| `bundle.run` | implemented | Offline contract | NOT_RUN |
| `native.session` | partial | Offline contract | NOT_RUN |
| `native.capture` | partial | Offline contract | NOT_RUN |
| `native.preview` | partial | Refusal | NOT_RUN |
| `native.apply` | planned | Refusal | NOT_RUN |
| `native.drc` | partial | Offline contract | NOT_RUN |
| `native.verify` | partial | Offline contract | NOT_RUN |
| `edit.native_compile` | partial | Offline contract | NOT_RUN |
| `edit.native_patch` | partial | Offline contract | NOT_RUN |
| `native.reconcile` | partial | Offline contract | NOT_RUN |
| `native.restore` | partial | Offline contract | NOT_RUN |
| `native.resolve` | partial | Offline contract | NOT_RUN |
| `native.save` | partial | Offline contract | NOT_RUN |
| `native.reopen` | partial | Offline contract | NOT_RUN |
| `route.autoroute` | unsupported | Registry discovery | NOT_RUN |
| `pcb.normalize` | planned | Registry discovery | NOT_RUN |
| `route.shove` | unsupported | Registry discovery | NOT_RUN |
| `route.diff_pair` | unsupported | Registry discovery | NOT_RUN |
| `route.length_tune` | unsupported | Registry discovery | NOT_RUN |
| `check.polygon_connectivity` | unsupported | Registry discovery | NOT_RUN |
| `place.move` | unsupported | Registry discovery | NOT_RUN |
| `schematic.edit` | unsupported | Registry discovery | NOT_RUN |
| `library.edit` | unsupported | Registry discovery | NOT_RUN |
| `copper.pours` | unsupported | Registry discovery | NOT_RUN |
| `export.manufacturing` | unsupported | Registry discovery | NOT_RUN |
| `relay.submit` | unsupported | Registry discovery | NOT_RUN |

<!-- end generated -->

## Scope of the offline evidence

| Capability | Implemented scope | Tested on A | Native Altium |
|---|---|---|---|
| Solver geometry | Bounded A*/Dijkstra with finite widths, off-grid access and layer-specific via spans | Seeded oracle comparisons, clearance, drill and containment fixtures | NOT_RUN |
| Planning and repair | Host-ordered connections, Prim suggestions, scoped grants, reservations and compound fixture repairs | Search budgets, repair cycles, receipt lineage and frontend parity | NOT_RUN |
| Native copper edits | Track/arc create, update and delete. Through-via creation with rule and drill-pair evidence | Fake wire, protected-geometry readback, source identity and partial-write recovery | NOT_RUN |
| Existing via mutation | Round-1 exclusion. Via rows omit lock state and geometry-map deletion cannot verify lock, net, dimensions or address | Compiler protection refusals | NOT_RUN |
| Native compound repair | Round-1 deferral pending multi-net readback and verification | Explicit capability exclusion | NOT_RUN |
| Physical route alternatives | Round-1 deferral of `route.alternatives`. Each candidate requires scoped inspection | Yen graph-path tests and capability exclusion | NOT_RUN |
| Verification and recovery | Batch DRC, rule coverage, connectivity walks, journal, restore and requested save/reopen | Fake lost replies, stale reports, interrupted writes, disk and identity changes | NOT_RUN |
| MCP | Legacy stdio and optional official SDK v2 | Subprocess discovery and fixture lifecycle parity | NOT_RUN |
| Qualification and replay | B01–B14, B19 and B20. B15–B18 are deferred | Synthetic campaign, closed-schema replay and mutation tests. Fake release acceptance is BLOCKED | NOT_RUN |
| Schematic, library, placement, pours, manufacturing and live relay | Deferred by the registry | Discovery and policy gates | NOT_RUN |

## Geometry limitations

Board v2 preserves native integer coordinates or integer micrometres, together with pad stacks, arcs, cutouts, regions, fills, polygons and rule scopes. The fixture solver checks exact or outward-bounded pad stacks, drills, copper arcs, fills, regions with holes, board boundaries and cutouts. Off-grid terminal access and per-layer indexed searches are tested. Native capture, protected readback and physical-walk identity remain separate checks. A partial-span via in a native walk requires stronger evidence for connectivity. Unsupported task geometry and mandatory rules produce explicit refusals. See [the solver and budgets](SOLVER.md), [the contract formats](CONTRACTS.md), [native edit coverage](NATIVE_EDITS.md), [native verification](NATIVE_VERIFICATION.md) and [Machine B recovery](NATIVE_RECOVERY.md).

The geometric connectivity model regards touching same-net copper on a shared
layer as connected and supported vias/pads as joining their declared layers. It
does not model thermal reliefs, plane splits or fabrication processes. It is not
a native electrical-signoff checker.

## Release gates

Windows offline execution and interactive host sessions have distinct fields in the validation report. Native release requires verification on the pinned bridge and the operator’s Altium installation, including recovery on its filesystem. Large-board performance and electrical design sign-off remain outside the offline evidence. [Machine B qualification](MACHINE_B_VALIDATION.md)

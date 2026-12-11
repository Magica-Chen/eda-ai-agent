# Implementation backlog and engineering handoff

This backlog completes the plan; it is not a list of claims about finished code.
There are only two delivery stages. Within Stage A, the work packages below can
be developed in dependency order on Machine A without a live Altium installation.
Stage B supplies actual native evidence and any corrective iterations.

## Stage A work packages

| ID | Deliverable | Dependencies | Acceptance gate | Alpha status |
|---|---|---|---|---|
| A01 | Versioned board/task/patch/check schemas and capability registry | None | Unknown fields/mandatory constraints fail closed; units explicit | Small fixture subset implemented |
| A02 | Shared command service, CLI, Skill and MCP parity | A01 | Same validation and effects through both frontends; JSON-only automation results | CLI, legacy stdio and official SDK 2.3.0 fixture lifecycle and refusal parity tested |
| A03 | Pinned upstream bridge integration and adapter ABI | A01 | No arbitrary process/script entrypoint; document identity on each mutation; version mismatch refuses | Raw capture and waypoint probe implemented, native-unverified |
| A04 | Loss-aware native board and rule extraction | A03 | Layer spans, pad shapes, arcs, cutouts, fills, IDs, rule precedence and provenance preserved or rejected | Implemented and contract-tested on Machine A, Machine B NOT_RUN |
| A05 | Native read/write primitive matrix | A03/A04 | Create, update, replace and delete, explicit scope, readback and protection | Scoped track/arc edits and through-via creation contract-tested, existing vias protected, Machine B NOT_RUN |
| A06 | Native transaction, recovery and receipt manager | A05 | Interrupted write reconciles; partial replacement never silently accepted; saved checkpoints recover | Fixture atomic store implemented; native uncertain-write guard only |
| A07 | Local solver library and geometry kernel | A01 | A*/Dijkstra oracle comparisons, finite-width geometry, budgets, deterministic seed/ordering | Restricted A*/Dijkstra plus generic Yen/Prim implemented |
| A08 | Exact pad access, richer geometry and efficient spatial indexing | A04/A07 | Off-grid/rotated pads and obstacles tested; no rounding-based clearance gaps | Not implemented |
| A09 | Multi-connection plan registry and bounded repair | A06/A08 | Preserved corridor reservations; explicitly authorized neighborhood only; cycle/stall detection | Workspace registry, checked bounded fixture repair and receipt-driven transitions implemented |
| A10 | Native DRC, connectivity and save/reopen verification | A04/A06 | Report sources and covered rules; unknown never pass; baseline regressions identified | Fixture subset only |
| A11 | Schematic/PCB consistency and schematic read/write | A03/A06 | Pin/net identities preserved; ERC, crossref and ECO behavior checked | Planned |
| A12 | Component placement and silkscreen operations | A05/A10 | No movement of protected parts; copper consequences handled, not ignored | Planned |
| A13 | Library evidence and construction | A03/A06 | Symbol pin to footprint pad mapping; sources and pin 1 verified | Planned |
| A14 | Pours, output jobs and deliverables | A10/A11 | Fresh fills, explicit save, output checksums and manifest | Planned |
| A15 | Native job bundles and thin B executor | A06/A10 | Integrity, board/rule preconditions, bounded commands, durable receipts, no speculative continuation | Implemented offline with the contract fake; Machine B qualification NOT_RUN |
| A16 | Optional authenticated A-to-B relay | A15 | Least privilege, authenticated client, local IPC only, no raw command endpoint | Planned, not a first offline-validation prerequisite |
| A17 | Adversarial fixtures, replay and error injection | All affected modules | All promised features have success/refusal/interruption cases | Synthetic adversarial cases, registry coverage matrix, A*/Dijkstra benchmarks and replayable B01–B14/B19/B20 procedures implemented on A. Native qualification NOT_RUN |
| A18 | Packaging, pinned artifacts and operator documentation | A02/A03/A17 | Installable on clean A/B environments; dependency/license inventory; no customer data | Release sdist/wheel, offline install smoke, inventory, data scan and operator guide. Windows CI configured. Live Machine B qualification NOT_RUN |

### What "complete development on A" means

Implement the supported release matrix, not just stubs and command names. It is
acceptable for the live validation label to remain UNVERIFIED until B is used.
It is not acceptable for a method to return mock success in the Altium backend.
Declare unsupported native features and exclude them from a release claim until
they have real implementations and evidence.

The alpha delivered with this document covers an executable architectural slice.
Its passing tests do not close A05-A16 or establish full Stage-A completion.

## Suggested repository evolution

```text
src/eda_ai_agent/
  domain/             versioned snapshots, rules, tasks, patches and reports
  application/        command registry, workflow and shared policy
  planning/           task/corridor registry, candidate comparison and failure evidence
  algorithms/         local search and graph helpers
  geometry/           finite-width predicates and spatial indexing
  adapters/altium/    upstream bridge wrapper, normalization and command mapping
  execution/          prepared mutations, receipts, recovery and leases
  verification/       native DRC, connectivity, persistence and coverage
  interfaces/         CLI, MCP and later remote client
  artifacts/          evidence bundles and release manifests
skills/eda-ai-agent/   short control instructions and scoped references
bridge/               pinned upstream artifacts or build manifest, not guessed APIs
schemas/              published machine contracts
fixtures/             synthetic cases and sanitized native captures
scripts/              build, package, offline validation and Machine-B qualification
```

Do not perform this directory expansion merely for aesthetics. The alpha keeps
modules flat; split them as real complexity emerges. Do not maintain two copies
of solver code under the Skill and Python package.

## Native adapter implementation checklist

1. Inventory required capabilities in the pinned upstream, including active-view
   assumptions and silent versus GUI-dependent operations. Record observed API
   shapes; do not infer them from command names.
2. Normalize exact native coordinates and layers. Preserve rule scope and original
   identities. Keep unsupported shapes in an explicit coverage report rather than
   dropping them from geometry.
3. Build a deterministic patch compiler. Native object creation and deletion must
   be addressable and read back. Existing locked/user-owned objects require
   explicit authority; replacing a same-net segment is not unrestricted consent.
4. Check document identity and native preconditions immediately before mutation.
   Set an execution lease and ensure another queued client cannot interleave
   conflicting writes. Document the human-edit race and detect it on readback.
5. Capture a checkpoint of actual native content, including unsaved edits if
   promised. A copy of the last saved file is not a checkpoint of current memory.
6. Journal PREPARED/SENT durably, execute, and reconcile actual geometry and IDs.
   A timeout or missing acknowledgement is IN_DOUBT, not permission to retry.
7. Verify affected connectivity, protected-content hashes, native DRC delta and
   rule coverage. Run global DRC at defined boundaries and final acceptance,
   rather than expensively after every short segment.
8. Save only after accepting the candidate under policy. Reopen/reload and verify
   again before declaring durable completion. Never silently overwrite the sole
   user original during qualification.

## Stage B qualification and feedback loop

| ID | Native case | Expected behavior |
|---|---|---|
| B01 | Wrong application/document/bridge version | Refuse before mutation |
| B02 | Snapshot known board, units and layer mapping | Match independently measured integer units, pad centre and ordered layer mapping exactly before writes |
| B03 | Add a short legal trace | Correct net/layer/width; readback and DRC evidence |
| B04 | Add a supported via | Correct span, size, drill and connectivity |
| B05 | Replace an existing connection | Old segments actually gone, new route connected |
| B06 | Locked or unrelated copper | No unauthorized change |
| B07 | Narrow corridor and diagonal obstacle | No finite-width collision or corner clipping |
| B08 | Multi-terminal branch preservation | No previously connected endpoint disconnected |
| B09 | Stale board/rule snapshot | Reject stale candidate |
| B10 | Lost acknowledgement after mutation | Reconcile; no duplicate copper |
| B11 | Modal dialog and bridge stall | Bounded stop, explicit state and recovery guidance |
| B12 | Save/reopen | Same geometry/connectivity/constraints after reopen |
| B13 | Native DRC unavailable or failed | NOT_RUN/FAIL, never PASS |
| B14 | Unsupported differential/impedance constraint | Refuse or report explicitly unsupported |
| B15 | Schematic mutation and crossref | **DEFERRED.** Pin/net identity preserved; ERC and PCB comparison |
| B16 | Library creation | **DEFERRED.** Correct geometry, orientation, pins/pads and saved instance |
| B17 | Component/label editing | **DEFERRED.** Protected anchors preserved and final placement verified |
| B18 | Pour and manufacturing export | **DEFERRED.** Fresh copper, saved state, real expected output files |
| B19 | CLI versus MCP | Same contracts and side effects under identical policy |
| B20 | A-to-B task exchange or relay | Same revision, verified payload and attributable result |

The read-only PowerShell probe records the session and capture. Run B01–B14, B19 and B20 using the qualification runner and the phased gates. B15–B18 remain deferred. [Machine B handover](MACHINE_B_HANDOVER.md) · [Case procedure](MACHINE_B_VALIDATION.md)

## Definition of done for any feature

- Implementation exists; schema and error codes are documented.
- Positive, negative and mutation-refusal tests exist.
- Caller cannot bypass policy through CLI, MCP, files or a generic command.
- Unit/fixture status and native status are separate.
- Source revision, Altium version and evidence are recorded.
- A retry, interruption and recovery policy is defined and tested where applicable.
- Saved/reopened design behavior is verified when durability is claimed.
- Dependencies and copied-source notices are included in the release inventory.

## Handoff prompt for a coding agent

Read `docs/IMPLEMENTATION_PLAN.md`, `docs/CAPABILITY_MATRIX.md`, this backlog,
`docs/MACHINE_B_VALIDATION.md`, and the repository Skill. Preserve `agent_only`.
Start by running the supplied tests, then implement the next incomplete work
package with typed contracts and refusal cases. Do not add a PCBWorld engine,
autorouter fallback, generic script execution, fabricated native results, or a
second independent implementation of CLI/MCP policy. Mark real Altium cases
NOT_RUN until Machine B evidence is returned. Include read and write behavior in
each completed module, while keeping unsafe live operations gated.

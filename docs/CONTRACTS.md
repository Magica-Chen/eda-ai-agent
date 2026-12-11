# Offline routing contracts

The JSON Schemas in `schemas/` define the wire formats used by the Python service. The registry names the command argument schema and the success result schema. Command envelopes live in `commands.v1.json`. The service checks argument names and document containers first. Domain checks can then report a specific refusal, such as `POLICY_DENIED` for a routing mode or `UNSUPPORTED_CONSTRAINT` for an unknown task field. The full argument schema must pass before the handler can open a native port or change fixture state.

| Contract | Required evidence and meaning |
|---|---|
| `eda-ai-agent.board.v2` | Board ID, revision, units, y-up frame, closed outline and cutouts, ordered layer IDs, pads, tracks, arcs, vias, fills, regions, polygons, keepouts, protections, constraints and coverage. Each object ID is unique in the snapshot. Optional native kind and address identify its source for that live read. |
| `eda-ai-agent.constraints.v1` | Unit-tagged rules with unique names, both raw scopes, priority, enabled/mandatory flags, origin, source revision and typed values. Origins are native rule, project hard constraint, recommendation and preference. |
| `eda-ai-agent.task.v2` | One named net and two pad IDs, integer width and grid, bounded corridor, route layers, authorized via spans, budgets, deletion IDs and public decision summary. An excluded rule records its exact name and the reason it falls outside this task. |
| `eda-ai-agent.plan.v1` | Host order, board units and fingerprint, pad pairs, attempts, receipt IDs, reservations, expiring grants, displacement edges and budgets. [Planning commands](PLANNING.md) |
| `eda-ai-agent.patch.v2` | Board and constraint fingerprints, units, task, operation ID, track/arc/via additions, old-value-guarded updates and deletions, a mutation cap and the expected sets of connected/disconnected pad pairs. The executor checks the actual pair delta and preserves prior connections. |
| `eda-ai-agent.receipt.v1` | Payload hash, operation ID, backend and lifecycle status. The fixture also records before/after hashes, checkpoint ID and checks. Reuse with another payload fails. Replay after restore reports whether the recorded effect is still current. |
| `eda-ai-agent.check-report.v1` | Each named check carries a status and source revision. The aggregate is the first status present in the order FAIL, UNKNOWN, NOT_RUN, PASS. A report requires at least one check. |
| `eda-ai-agent.bundle.v1` | Versioned envelope with a SHA-256 over its payload. The payload binds the fixture board, patch and runtime version. Replay validates the embedded base and patch before initializing a workspace. |

## Calling commands

CLI and both MCP servers derive their commands from the capability registry. Discovery reports the command's schema IDs, effect, read-only hint, interfaces and implementation state. The `supported` list describes fixture service features. Planned native write commands are visible for discovery and return `NATIVE_EXECUTOR_REQUIRED` before execution.

Supply a JSON argument object as CLI `--args` or MCP `arguments`. The CLI also accepts named flags, reads document arguments from files, and can atomically write a returned document with `--out`. MCP receives documents inline. The workspace, native checkout and board are operator launch settings. Native session inspection and capture use the configured checkout and board. The retired waypoint preview returns `NATIVE_PROBE_DEPRECATED` for a valid, configured request. [Adapter ABI](ADAPTER_ABI.md)

CLI stdout contains one JSON result. Successful commands return `ok: true`. Refusals return `ok: false` and an `error` object with `code`, `message` and `details`. Exit codes are 0 for success, 2 for a refusal and 1 for an unexpected `INTERNAL_ERROR`. MCP returns the same object in structured content and as JSON text and sets `isError` on failures. Transport framing errors use JSON-RPC errors.

## Units, geometry and authority

Use `{"name":"um"}` or `{"name":"altium_coord","per_mil":10000}` consistently across board, constraints, task and patch. Coordinates and dimensions are integers. Angles are degrees. One native coordinate is exactly 127/50,000 µm. `contracts.convert_length` returns the value, destination units and rounding policy. Inexact results require explicit `floor`, `ceil` or `nearest_even`. Route evidence stores axial and diagonal integer distances. For any-angle access, add the square roots of the squared lengths in `evidence.length.access_squared`.

A contour starts at a line vertex. Each following vertex gives the end of the incoming edge. An arc vertex also gives center, radius and start/end angles. Repeat the first position to close each contour. Pad layers name occupied copper. Optional per-layer stack entries carry shape, offsets and removed copper. Via spans name the low and high layer IDs in stack order. New tracks use only `route_layers`. A via occupies every layer in its authorized span, including intermediate layers unavailable to tracks. An empty `via_spans` forbids every via.

Pad-stack offsets are in the pad frame. Explicit custom contours are in the absolute board frame. `pad_entries.source` and `pad_entries.target` optionally select exact landing points on copper outside the drill. The patch identifies off-grid access tracks by ID. The fixture resolves per-layer lands, bore spans, filled contours and board cutouts. Empty net names denote unassigned copper, which participates in clearance checks and contributes no required pad pairs. The `hole_clearance` rule measures minimum bore-to-bore separation in board units. Unresolved mandatory hole rules block a task. [Shape support and approximation bounds](SOLVER.md)

A signal-only route can proceed with an untouched plane elsewhere in the stack. The fixture refuses a non-signal route layer, an authorized via span that traverses one, or deletion of copper that touches one. Whole-board verification includes every layer and refuses boards with unmodelled planes. Polygonal or curved copper, custom stacks and restricted keepouts remain available in the snapshot. The support check returns blocking object IDs. A distant foreign object may be retained unchanged when its conservative bounds clear the entire corridor plus clearance. Unknown bounds and same-net topology on modeled layers require a conservative refusal.

Fixture routing requires uniform clearance, minimum width and edge clearance. For a complete native rule enumeration with no enabled edge rule, the fixture enforces board containment with no additional edge offset. An unresolved native edge rule blocks routing. The fixture intersects enabled mandatory global limits, including width bounds, via style and permitted route layers. A mandatory rule of a known kind with a non-global scope blocks routing until scope evaluation is implemented. A task may exclude only a rule of unknown kind whose explicit net list omits the task net or is absent. The task must record the rule name and reason. Recommendations and preferences remain in the fingerprint.

## Execution and migration

Fixture receipts use `backend=fixture` and `APPLIED_UNVERIFIED`. The lifecycle also defines PROPOSED, PRECHECKED, PREPARED, SENT, READBACK_VERIFIED, NATIVE_CHECKED, SAVED, REOPEN_VERIFIED, ACCEPTED, REJECTED and IN_DOUBT. Machine B qualification remains NOT_RUN. Historical native waypoint receipts retain their original request hash, replay and recovery checks.

Use `eda-ai-agent upgrade --input V1.json --out V2.json`. For a task or patch also pass `--board ORIGINAL-V1-BOARD.json`. A patch requires its exact original base fingerprint to establish deletion guards and the expected connectivity delta, including transitive pad pairs. Initialize a new fixture workspace with the upgraded snapshot. The upgrader orders legacy via layers by the board stack and requires contiguous membership. It preserves µm geometry, identifies the original rule revision by digest and retains finite legacy numeric length evidence as an exact ratio. The service accepts canonical v2 board/task/patch documents.

| Refusal | Condition |
|---|---|
| `INVALID_SCHEMA`, `UNSUPPORTED_MODEL_FIELD`, `UNSUPPORTED_PATCH_FIELD` | Malformed data, unknown fields, list/type errors, duplicate IDs or invalid geometry. |
| `UNIT_MISMATCH`, `INEXACT_UNIT_CONVERSION`, `INVALID_SPAN` | Inconsistent units, an unapproved rounding step or an unknown/reversed span. |
| `UNSUPPORTED_CONSTRAINT`, `UNSUPPORTED_GEOMETRY` | A mandatory rule is unresolved, or the task needs geometry/mutations outside kernel support. Arc mutations and updates are representable. |
| `STALE_SNAPSHOT`, `STALE_CONSTRAINTS`, `STALE_OBJECT` | The board, rules or expected old fields changed. |
| `PROTECTED_OBJECT`, `OUT_OF_SCOPE`, `EDIT_BUDGET_EXCEEDED` | Unauthorized copper, layers, corridor or mutation count. |
| `CONNECTIVITY_DELTA_MISMATCH`, `CONNECTIVITY_REGRESSION` | Unexpected new connections or lost existing connections. |
| `INTEGRITY_FAILURE`, `VERSION_MISMATCH`, `IDEMPOTENCY_CONFLICT` | Bundle tampering, incompatible runtime or operation ID reuse with a different payload. |

# Planning several connections

A plan binds named pad pairs, the host’s order and finite routing budgets to one board snapshot. The workspace keeps plans, attempted requests, proposals, object ownership and fixture receipts in its locked, atomically replaced `state.json`. `plan.status` returns the published plan document. Its base fingerprint identifies the snapshot at creation. Each attempt and patch binds the board revision it actually used. [Plan schema](../schemas/plan.v1.json)

## Create and select work

Run `snapshot` to obtain the board ID, units and fingerprint. Pass a specification like this to `plan create --plan FILE`, substituting the fingerprint and pad IDs from that snapshot.

```json
{
  "id": "escape",
  "board_id": "ordinary-signal-demo",
  "base_fingerprint": "<snapshot fingerprint>",
  "units": {"name": "um"},
  "connections": [
    {"id": "signal", "net": "SIGNAL", "source": "U1.1", "target": "J1.1"}
  ],
  "order": ["signal"],
  "budgets": {"max_attempts_per_connection": 4, "max_total_attempts": 8, "max_repair_depth": 2}
}
```

`plan.next` selects the first pending connection in the host’s order and returns active reservations and applicable grants. A null connection leaves completed work, outstanding proposals, verification or explicit replanning to the host. For nets with three or more registered pads, the plan includes a non-electrical Prim suggestion with squared distances in board units. The host controls the actual connections and order.

Record the objective, corridor, layers, constraints, alternative considered and expected checks in the task decision summary. Use `route.propose` with the task, `plan_id` and `connection_id`. A unique matching pair is recognized automatically. Proposals change plan state only. Inspect the candidate with `route.preview` before a separate `route.apply`.

## Reservations and grants

`plan.reserve` accepts an ID, owner connection, layer IDs and either an axis-aligned `rect` or vertices of a simple `polygon` in board units. Give the polygon vertices once around its boundary. Every other connection, including an unplanned task in this workspace, routes with finite-width clearance to the region. Vias respect reservations on intermediate layers. Preview and apply check the current reservations, including ones registered after proposal. The restoration of a neighbour is checked as that neighbour’s connection.

The owner can use its own corridor. Reservations expire when their owner is verified or explicitly skipped. `plan.release` retires a reservation ID early. Use a fresh ID for a new reservation.

Obtain **operator approval** before calling `plan.authorize`. A grant names the connection, a rectangular neighbourhood, allowed layers, concrete object IDs and/or nets, allowed reservation IDs, deletion and total mutation limits, the current board fingerprint and the approval description. For example, a grant for the crossing in the planning regression uses these fields:

```json
{
  "id": "repair-crossing", "connection_id": "a",
  "region": [500, 500, 11500, 7500], "layers": ["Top", "Bottom"],
  "object_ids": ["cross"], "nets": [], "reservation_ids": [],
  "max_deletions": 1, "max_mutations": 32,
  "expires_on_fingerprint_change": "<snapshot fingerprint>",
  "operator_approval": "Operator approved replacing cross and restoring its pad pair."
}
```

The task corridor, route layers and complete via spans must fit the grant. A reservation exception must name an active reservation in the same plan and applies only to its intersection with the grant rectangle on authorized layers. The remaining parts of a rectangle or polygon still require full copper clearance, including across the grant boundary. A new board fingerprint requires a new grant. Locked, owned, poured and protected copper retain their usual guards. [Repair and reservation regressions](../tests/test_planning.py)

## Repair and verification

After a failed attempt, call `route.repair_propose` with the plan, connection, grant and bounded task. The CLI accepts `--out FILE` to write the candidate for `route preview --patch FILE` and `route apply --patch FILE`. An explicit `object_ids` list selects the deletions. By default the solver uses the grant’s named objects and concrete blockers from the previous failure on permitted nets. A net grant alone never enumerates an entire net for deletion.

The solver stages guarded deletions in memory, routes the target, then routes any formerly connected pad pairs that still need restoration. Each leg uses the local search kernel. Independent inspection replays the legs, checks their reservations, membership, geometry and bounds, and compares the final connectivity of the board with the original. A compound patch can be previewed, applied and replayed in its issuing workspace. The local fixture commits every leg and its receipt together. A failed proposal leaves copper intact. Missing object or region authority returns `OUT_OF_SCOPE` with the needed scope or search evidence.

`plan.record` takes one evidence reference or a skip reason:

- `operation_id` links a registered proposal or receipt. Fixture apply records `applied`. Recording the receipt reruns geometry and target connectivity on the current board using the proposal’s task scope. This permits verification of a signal-only route with an untouched plane elsewhere in the stack. A checkpoint restore reopens affected connections and restores copper ownership and displacement history to the checkpoint. Attempts and historical receipts survive rollback.
- `attempt_key` references a failure already observed by the service. The connection retains its attempt keys, last failure and proposal and receipt IDs.
- `skip_reason` records an explicit decision to skip an uncompleted connection and retires its reservations.

Attempts are charged before search. Repeating the same connection, board and task under the same authority, reservations and search options returns `REPEATED_ATTEMPT`. Renaming a task or grant, revising its explanatory text, spelling out defaults, or explicitly naming the same resolved deletions preserves the attempt key. Budget exhaustion returns `PLAN_STALLED` with the failure summary. The plan records which other connections an **applied** repair displaced. A proposed reverse or longer cycle returns `REPAIR_CYCLE`, blocks its members and stops plan routing. Review the evidence and obtain a changed scope before restarting.

## Normalized native boards

Initialize the workspace with the normalized capture’s `board`. Use its native integer coordinates and pad IDs. For a planned single-net Machine B edit, use the plan workspace as the executor’s state directory. The executor checks the registered payload and current reservations while holding the workspace lock. Native compound repair execution is deferred in round 1. Normalized native boards support repair proposal and preview. Compound execution is fixture-only because the native transaction and A10 verification contracts cover one touched net.

After native execution, use `plan.record` with the patch operation ID and a fresh normalized `capture`. The service validates the raw capture, reads the document-bound Machine B journal and checks the proposal digest, operation, receipt and observed fingerprint. An optional `verification_id` selects a later A10 diagnostic explicitly bound to that patch. Readback can establish `applied`. Verification requires passing target connectivity, protected geometry and native readback from the matching A10 report. The stored report preserves each check’s source revision. Replaying the patch receipt against the same verified capture retains the diagnostic evidence. A fixture receipt cannot verify a native plan.

`route.alternatives` is deferred in round 1. Converting Yen channel paths into checked physical routes needs a waypoint search that carries heading, via budget, bore history and terminal-access conflicts across channel boundaries. The planner currently uses inspected, complete pad-to-pad proposals. [Solver graph](SOLVER.md)

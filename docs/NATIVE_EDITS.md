# Native copper edits

`edit native_compile --patch patch.json --capture capture.json` checks a patch against an A04 capture and returns the ordered steps for review. The CLI, legacy MCP and SDK MCP can compile offline. They return `NATIVE_EXECUTOR_REQUIRED` for `edit.native_patch`. The in-process Machine B executor takes a document-bound adapter and an absolute state directory from its host. It compiles the original patch again. Machine B editor qualification and native DRC are **NOT_RUN**.

## Supported operations

| Patch mutation | Pinned adapter operation | Evidence and limits |
|---|---|---|
| Add tracks or arcs | `rows.create_rows`, one batch per kind | Explicit net, layer, width and integer coordinates. Arc angles must convert exactly to integer ten-thousandths of a degree. Each returned address must identify the requested geometry in both readers. |
| Update a track or arc | `rows.write_rows`, one addressed row | Old geometry, net, layer, free ownership, lock, keepout and pour state are guarded in the row. The executor requests undo and verification. Deletion and update guards use captured integer row angles. An update preserves the full precision of each untouched layout angle. |
| Delete a track or arc | `rows.delete_rows`, one predicate per target | Live address, all observed geometry cells, layer, net, free owner, unlocked, non-keepout and non-pour. Require one match, one removal and zero remaining. |
| Replace tracks or arcs | Guarded delete followed by create | Name the old ID in the task allowlist, supply its old values and give the addition a new patch ID. Each intermediate state is reread. |
| Add through-vias | `pcb.place_vias` | Encode each integer XY, diameter and drill as decimal mil text with four fractional digits. Confirm the unique full-stack geometry, net and live address with the layout and via-row readers. |
| Resize, move, change span or delete an existing via | **Round-1 exclusion** | Both free and owned vias lack lock evidence in the pinned via-row projection. The geometry map can remove a free via by ordinal and XY without checking net, lock, dimensions or address. A move or span replacement would require that same removal. |

The wire builders and accepted keys are listed in the [adapter ABI](ADAPTER_ABI.md). The matching and TSV semantics are described in the [upstream inventory](UPSTREAM_INVENTORY.md#guarded-rows-and-geometry-maps). The relevant Pascal sources are `RowsCreate.pas:1819–1949,1996–2061`, `RowsPcb.pas:1401–1540`, `RowsPadVia.pas:232–249,517–534` and `PCB.pas:10850–10926,31610–31653,31828–31847`.

## Scope and compilation

The compiler reconstructs the normalized board from the raw capture and checks the session, board ID, units, base fingerprint and rule fingerprint. It accepts either the published A04 fingerprint or the complete board digest used by fixture-generated patches. Execution also binds the live addresses. Updates and deletions require explicit authorization in `task.allow_delete_ids`. Locked, owned, poured, foreign, ambiguous and lock-unknown copper remains protected.

The shared patch validator checks the full changed copper against the corridor, task net and authorized layers. It enforces width, mutation and via budgets, modeled clearance, target connectivity and the declared pad-pair delta. New copper must join the source component. The track subset is octilinear. For an arc, the kernel takes the extrema of its counter-clockwise sweep plus its half-width. Foreign copper, keepouts and other arcs must clear the conservative envelope. Same-net copper inside it must touch an actual arc endpoint to certify the same connection in the fixture graph. Full circles and interactions requiring an interior arc contact receive `UNSUPPORTED_GEOMETRY`.

Through-vias require the declared span and dimensions, a matching non-backdrill layer pair, signal layers and a resolved, global routing via style. The compiler recognizes descriptors with the six explicit minimum, preferred and maximum width and hole-width values in mils. It checks both intervals and uses the exact preferred values. A04 retains the original descriptor and rule fingerprint. The normalized capture exposes the newly placed via as lock-unknown for subsequent edits.

## Execution and readback

1. Order deletions by ID, then updates by ID, then additions by kind (track, arc, via) and ID. Encode every step against the pinned ABI and simulate its layout-to-row matches. An intermediate identity collision returns `AMBIGUOUS_OBJECT` before the first write.
2. Before each write, recheck the session and capture the entire focused PCB. Check pending target addresses, protection and old values, the rule fingerprint and the full board against the last verified state. The adapter also binds the acting request to the expected document.
3. Record the operation checkpoint in `PREPARED` and the per-step capture in `STEP_PREPARED`, then append `SENT` before dispatch. Keep the raw acknowledgement for the attempted step, including failed counts, individual results and addresses. A partial or failed acknowledgement stops the plan immediately.
4. Recapture after each acknowledged step. Additions must exist exactly once at a new address, updates must keep the old address with only the requested changes, and deleted geometry and addresses must disappear. Remove just the identified target observations from each normalized board, including their raw row/layout evidence hashes and counts. Compare digests of the remaining documents, including rules, component data, coverage and non-target copper.
5. Take a final capture, compare it to the verified state and recompute pad-pair connectivity against the original board. Record the outcome in the document journal. The executor serializes writers and preserves the evidence for replay or reconciliation. See [Machine B transaction recovery](NATIVE_RECOVERY.md).

| Outcome | Meaning |
|---|---|
| `READBACK_VERIFIED` | All edit acknowledgements, document comparisons and the observed connectivity delta passed. The executor then performs [native verification](NATIVE_VERIFICATION.md) before acceptance. |
| `REJECTED` | The attempt failed and fresh readback proved the pre-dispatch document intact. After any dispatched write, the comparison uses the original baseline. |
| `IN_DOUBT` | A partial change, drift, uncertain outstanding write or unproven readback needs reconciliation. |

Compile-time refusals return a domain error before dispatch. `STALE_OBJECT` identifies a changed guard or address. `PROTECTED_OBJECT` covers protected nets and uneditable targets. `STALE_SNAPSHOT`, `STALE_CONSTRAINTS` and `WRONG_DOCUMENT` identify stale or mismatched inputs. Unrepresentable geometry, unresolved rules and unauthorized fields return `UNSUPPORTED_GEOMETRY`, `UNSUPPORTED_CONSTRAINT` and `UNSUPPORTED_PATCH_FIELD` respectively. `NATIVE_PARTIAL` and `READBACK_MISMATCH` describe execution failures in the outcome.

The creator sorts its synthetic row labels lexicographically. Equal-width numeric labels preserve the plan order for batches of ten or more. Reads paginate in board iterator order. Row writes use the same iterator to find requested addresses and report results by live ID. Free-object deletes walk twice and report aggregate counts. The executor treats selection as UI state during update readback. The relevant handlers are `RowsCore.pas:941–989,1066–1072`, `RowsCreate.pas:1888–1948,2021–2062`, `RowsPcb.pas:794–844,1455–1463,1525–1535` and `RowsPadVia.pas:2035–2083,2224–2263`.

The pinned rows creator can register an object after a setter fails and return a live address for that failed row. A row writer can count an attempted row as written while reporting verification failure. The via placer skips unknown named nets or layers and continues its batch. The delete handler removes every matching free object and counts what remains on a second walk. Tests exercise those cases with the strict `contract_fake` peer.

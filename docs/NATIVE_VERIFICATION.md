# Machine B native verification

The operator-local executor verifies each patch against the bound board while holding the document lock and upstream claim. Qualification on a live Altium installation is pending. The offline peer labels its receipts and observations `contract_fake`. Its exported `release_acceptance` is always `BLOCKED`. A real operation reports `INCOMPLETE` for release qualification. The Machine B campaign supplies the independent release decision.

## Operator commands

Prepend `python -m eda_ai_agent.machine_b --upstream-checkout CHECKOUT --state-dir STATE --board-path BOARD`. Supply the exact resolved board path for `--ack-board`. Use the same absolute state directory for all executor invocations.

```text
native patch --patch PATCH --capture CAPTURE --ack-board BOARD
native patch --patch PATCH --capture CAPTURE --ack-board BOARD --durable
native drc DRC_ID --ack-board BOARD
native verify VERIFY_ID --patch-operation-id PATCH_ID --ack-board BOARD
```

Choose one patch invocation. The result records `durable_requested`, and the request hash binds that choice. Replaying the ID returns the recorded outcome. Each diagnostic takes its own operation ID. Use a fresh ID for a fresh observation. Batch DRC can place violation markers. Both diagnostics take the lease and journal their evidence. Diagnostics preserve the preceding patch's restore eligibility. Machine A's CLI and both MCP servers expose the interfaces and return `NATIVE_EXECUTOR_REQUIRED`.

`native drc` checks the current absolute violation count and required-rule coverage. `native verify` compares the current board to a specific patch's baseline and proven readback, including a reconciled readback. A verified reopen establishes the new reference for live addresses. A patch without the necessary journal evidence cannot supply a comparison. A diagnostic issues a check result without applying or saving copper.

## Evidence in the receipt

Each CheckReport names seven checks. Its `source_revision` joins the normalized capture fingerprint and archived HTML SHA-256 with a colon. The suffix `no-report` identifies a step without archived HTML. The journal records baseline, verified edit steps, post-edit checks and lifecycle transitions. The final report is in `receipt.checks`.

| Check | Evidence used |
|---|---|
| native_write | Per-step acknowledgement and affected counts, or the A06 reconciliation proof |
| native_readback | Independent row and layout observations and a fresh, identity-sensitive board digest |
| target_connectivity | Physical walks for the requested terminals and all previously connected pairs on the touched net |
| protected_geometry | A05 remainder, including protected objects, native row identity and source-only geometry |
| native_drc | Fresh batch HTML, native markers and the baseline-to-post violation delta |
| required_rule_coverage | Enabled mandatory constraints matched to the checked-rule table |
| save_reload | Confirmed save and disk change, reopened board and rule fingerprints, fresh physical walks |

The aggregate uses `FAIL > UNKNOWN > NOT_RUN > PASS`. The executor reaches `ACCEPTED` only when every required check passes. An in-memory request leaves `save_reload` at `NOT_RUN`, so its full seven-check aggregate can be `NOT_RUN`. A durable request requires seven passes. `NATIVE_CHECKED` precedes any requested save. `SAVED` and `REOPEN_VERIFIED` record the persistence milestones. The file-backed fixture backend continues to report `native_drc: NOT_RUN`.

## DRC and rule coverage

The executor requests `pcb.run_drc` in batch mode with `allow_modal=false`. Altium writes a shared `drc_batch_report.html` in the bridge workspace. Under a workspace report lock the executor reads file metadata before and after the call. A newly present file or changed (mtime in ns, byte size) is required. It reads the fresh file, checks stability and archives the exact bytes in an exclusive per-run HTML file beside the document journal. Evidence records the relative archive path, SHA-256, metadata, response flags and marker records.

The executor checks batch mode, the bound document, reported path, HTML Filename, `drc_confirmed`, summary counts, a nonempty checked-rule table and its Total. It reads UTF-8 and Windows-1252 reports and hashes the original bytes. Altium's optional waived-violation count is preserved when present. The report supplies a warning count and the stop-limit message separately. Missing, stale, unconfirmed, malformed, inconsistent or stopped reports yield `UNKNOWN`. Visible markers from an earlier run cannot establish a fresh result.

The captured ConstraintSet supplies required rule names, kinds, descriptors and DRC switches. Coverage requires at least one enabled clearance rule and one enabled width rule. Every enabled rule of either kind must appear as checked. The required set also includes enabled mandatory board-edge clearance, routing layers, via style and rules with unsupported semantics. Each must be eligible for DRC and match a unique checked descriptor after whitespace and case normalization. Each run lists the required rules and their `checked` flags. `missing_enabled_kinds` identifies an electrical rule kind absent from the enabled sheet. A missing or ambiguous rule yields `INCOMPLETE` coverage and an `UNKNOWN` coverage check. A confirmed standalone run with violations yields `native_drc: FAIL` even when coverage is incomplete. The executor reads no rule-approval sidecar.

Before the first copper mutation and again after verified readback, the executor collects DRC and connectivity. Complete marker lists are matched one to one by rule name, unordered pairs of primitive type and net, violation layer and location. For a board-level marker with two empty primitive types, the description also identifies the violation. Each location coordinate is rounded from mils to integer coord. The maximum difference on each axis is **100 coord (0.01 mil)**. Maximum matching handles repeated markers within tolerance. The result retains pre-existing pairs, resolved markers and new markers. Indices into the new list distinguish the task net and other nets. A new violation anywhere fails the patch. Known pre-existing violations remain visible. Altium embeds the first 100 markers and counts all violations. With truncated details, an increase in the total or the count for any rule checked in both runs proves a regression. The delta records `total_change` and `rule_count_increases`. From a zero baseline, every visible post-edit marker is new. Equal or decreasing counts without a proven increase leave a truncated delta `UNKNOWN`. Unaccounted waivers also prevent a passing delta.

## Connectivity and protected geometry

The native walk seeds each pad on the touched net after checking its component/name uniqueness in the raw pad capture. Both selection switches are false. Each uncapped reply must contain the seed first, consistent per-kind counts, nets and a unique normalized match for every object. The join starts with kind, net and layer. For concentric pad faces or a via, its reported centre must identify one object within one coord per axis. Its bounds may grow uniformly with solder-mask expansion. The width and height increases may differ by two coord from independent edge rounding. Uniformly offset single lands use the rotated copper centre. Tracks, arcs, fills and regions must match all four edges within one coord. A validated walk prefix containing a second named net proves a short when its contacts are independent of uncertain via spans. If the raw capture contains a partial or unresolved span and the walk visits a via, the complete walk must map to objects with proven through spans for all visited vias. Without that evidence, unresolved shapes, ambiguous bounds, inconsistent walks, caps and visits to blind or buried vias leave connectivity `UNKNOWN`. Post-edit walks must reach every task pair and every pair connected in the baseline, including branches. A separate geometric projection checks the submitted patch delta during A05 readback.

Altium reanalyzes nets with existing connection objects in `pcb.get_unrouted_nets(reanalyze=true)`. A previously routed net can break with zero ratsnest lines. The executor retains the returned counts as supporting evidence. Unattributed `(no net)` copper leaves connectivity unknown unless the walk also proves a short. The walk's native via predicate spans layers without checking the via's actual span. See the [pinned handler inventory](UPSTREAM_INVENTORY.md).

Protected geometry is the normalized board after subtracting only authorized targets and their proven layout and row observations. The comparison includes live addresses and native source records for unsupported and locked objects. A difference fails the check. Evidence records both digests, changed IDs and affected board fields.

## Durability and recovery

With `--durable`, the executor verifies the A06 save acknowledgement and independently changed disk metadata, closes without saving, reopens the exact path and captures the board again. It compares the stable geometry and rule fingerprints across the address change and reruns the target and branch walks under fresh identities. The reopened evidence includes fingerprints and the walks. Altium file ages have two-second resolution. Checkpoints use fresh destinations. An ordinary save with inconclusive evidence remains `IN_DOUBT`.

After a confirmed save, a reopen error or fingerprint mismatch yields a failed durability check at `SAVED`. An incomplete reopened walk yields `UNKNOWN`. These outcomes leave the document available for subsequent operations once the operator has the bound board open and focused. An uncertain save blocks new operations. Geometry alone cannot reconcile it. See [native recovery](NATIVE_RECOVERY.md).

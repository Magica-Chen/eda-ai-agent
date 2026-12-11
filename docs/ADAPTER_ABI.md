# Altium adapter ABI

Machine B imports the bridge singleton from a clean checkout of `salitronic/eda-agent` at the commit in `config/upstream-pin.json`. Its first IPC request is `application.ping`. The adapter requires protocol 2 and script 2026.12.10.1, and records the Altium version, workspace and process selection. `native session` and `native capture` are reads available through the registry. Native writes require a separate Machine B executor. Qualification on an actual Altium host is **NOT_RUN**. [Pin](../config/upstream-pin.json) · [Capability matrix](CAPABILITY_MATRIX.md)

## Dispatch and identity

Every operation binds an absolute Windows PCB filename. **Focused** requires the active-document read to name the bound path. The project list can omit a free board or list its basename as unloaded. Only an entry for the exact path can establish a conflicting loaded state. The adapter inspects the actual front document with `front=true` both before and after listing. A normal bridge call may restore the session document. The acting request also carries `target_document`. **Loaded** allows an explicit focus or activation. When the list cannot establish residency, the dispatcher resolves the absolute target with `Client.GetDocumentByPath` before the handler runs. **Closed** applies only to the fixed reopen step, after saving, a successful close, a check for a remaining open or focused board, and a host filesystem check. **Session** reads inspect host state. A preflight mismatch raises `WRONG_DOCUMENT`. Binding the target does not serialize a sequence against human edits or other publishers. [Upstream inventory, transport and targeting](UPSTREAM_INVENTORY.md#transport-host-and-target-document)

The table lists the round-one wire keys and their consumers at the pinned commit. Pascal paths are relative to `scripts/altium/`. A question mark marks an optional key. Focused and loaded calls also require `target_document`, consumed by `StatusForm.pas:3043-3089,3122-3170,3332-3351`. The Python bridge consumes `front=true` on the active-document read. The fake rejects keys outside this profile, including other host options such as project targeting or row-table files. Upstream may extend a polling window. Results retain the raw payload and diagnostics alongside checked fields. Page results keep their original payloads. All lengths in row inputs are signed integer coordinates (10,000 per mil). Row angles use integers in 1/10,000 degree. Layout arc angles are in degrees. Rule descriptors and detailed layer data retain their upstream units. Inventory citations are line numbers in the [pinned source inventory](UPSTREAM_INVENTORY.md).

| Bridge verb | Effect | Wire keys | Units | Response | Timeout | Target | Inventory lines | Pinned source | Other keys read upstream |
|---|---|---|---|---|---:|---|---|---|---|
| `application.ping` | read | — | — | pong, protocol_version, script_version, altium_version, workspace_dir | 30 | session | 16–21 | Application.pas:7-69 | — |
| `application.get_open_documents` | read | — | — | raw array of documents with file_path, loaded and modified | 30 | session | 263–265 | Application.pas:127-197 | — |
| `application.get_active_document` | read | `front` | — | file_path when available, empty object otherwise | 30 | session | 38–46, Application.pas 199–281, altium_bridge.py 826–866 | Application.pas:199-283, src/eda_agent/bridge/altium_bridge.py:862-866 | — |
| `pcb.focus_board` | write | `board_path` | — | focused, board | 30 | loaded | 44–46 | PCB.pas:18691-18725 | — |
| `pcb.get_layout_model` | read | `section offset limit` | coord | section, units, coord_per_mil and section body | 120 | focused | 52–106, 117–120, 263–265 | PCB.pas:29986-30069 | `kinds layer trace selected` |
| `pcb.get_design_rules` | read | — | mixed | rules, count, board_path | 30 | focused | 113–116 | PCB.pas:533-638 | — |
| `pcb.get_rule_properties` | read | `name` | mixed | name, rule_kind, enabled, priority, descriptor and subtype fields | 30 | focused | 121–123 | PCB.pas:1375-1438 | — |
| `pcb.find_dominant_rule` | read | `object1 ?object2 ?rule_name ?rule_kind` | — | rule_kind, found, rule when found | 30 | focused | 134–137 | PCB.pas:24158-24220 | — |
| `pcb.get_drill_pairs` | read | — | — | pairs, count | 30 | focused | 128–129 | PCB.pas:24586-24611 | — |
| `pcb.get_differential_pairs` | read | — | mil | pairs, count | 30 | focused | 130–131 | PCB.pas:19466-19586 | — |
| `pcb.get_diff_pair_rules` | read | — | descriptor | diff_pair_rules, count | 30 | focused | 130–131 | PCB.pas:13075-13121 | — |
| `pcb.get_room_rules` | read | — | mil | room_rules, count | 30 | focused | 132–133 | PCB.pas:15187-15257 | — |
| `pcb.layer_info` | read | — | — | board_path, library, electrical_layers, names | 30 | focused | 65–67 | PCB.pas:8758-8869 | `names used_layers` |
| `pcb.get_layer_stackup` | read | — | mil | layers, layer_count, board_name | 30 | focused | 68–71 | PCB.pas:7101-7177 | — |
| `rows.read_rows` | read | `doc kind fields where offset limit ?units ?poured` | coord | doc, kind, units, fields, rows, count, offset, more | 30 | focused | 182–188 | Rows.pas:105-120, RowsPcb.pas:56-69,1191-1224, RowsPadVia.pas:1975-2010 | `net owner designator pattern layer bounds profile` |
| `rows.create_rows` | write | `doc kind rows` | coord | rows, created, failed, ids | 30 | focused | 190–194 | Rows.pas:193-210, RowsCreate.pas:1781-1818, RowsCore.pas:734-740,1376-1389 | `rows_file table_file profile` |
| `rows.write_rows` | write | `doc kind rows undo verify ?units` | coord | rows, written, failed, results | 30 | focused | 195–200 | Rows.pas:134-178, RowsPcb.pas:1315-1350, RowsPadVia.pas:2118-2150, RowsCore.pas:734-740,1376-1389 | `net owner designator pattern poured layer bounds rows_file table_file profile` |
| `rows.delete_rows` | write | `doc kind where` | coord | matched, removed, left | 30 | focused | 201–206 | Rows.pas:211-228, RowsCreate.pas:1957-2017 | `net owner designator pattern poured layer bounds all profile` |
| `pcb.place_vias` | write | `board_path vias` | mil text | placed, failed, unknown_layers, unknown_nets | 30 | focused | 157–160 | PCB.pas:6358-6366,10758-10927 | — |
| `pcb.run_drc` | write | `allow_modal` | native report | mode, board_path, drc_triggered, drc_confirmed, batch_returned, report_present, report_path, violation_count, violations | 120 | focused | 237–248 | PCB.pas:3178-3249 | — |
| `pcb.get_unrouted_nets` | write | `reanalyze` | — | unrouted_nets, net_count, total_unrouted, reanalyzed | 30 | focused | 253–256 | PCB.pas:13753-13838 | — |
| `pcb.connected_copper` | read | `object_type filter max include_objects select clear_selection` | mil | total, capped, nets, objects | 120 | focused | 257–262 | PCB.pas:14714-14755,14861-14892 | — |
| `application.get_edited_documents` | read | `file_path` | — | documents, lost, journal, journal_write_failures | 30 | focused | 265–267 | Application.pas:2012-2048 | `project_path` |
| `application.save_document` | write | `file_path` | — | file_path, saved, was_modified, reason | 60 | focused | 271–273 | Application.pas:1286-1339 | — |
| `application.close_document` | write | `file_path discard` | — | file_path, closed, discarded, project_may_hold_edit | 120 | focused | 276–278 | Application.pas:333-394 | — |
| `pcb.save_copy_as` | write | `board_path target_path ?backup_path` | — | source, target, target_existed, written, backup, open_board_path | 120 | focused | 283–285 | PCB.pas:9686-9711,30115-30228 | `check_only` |
| `application.run_process` (private reopen only) | write | `process_name parameters` | — | success | 30 | closed | 279–282 | Application.pas:396-442 | — |
| `application.set_active_document` (private reopen only) | write | `file_path` | — | success, file_path | 30 | loaded | 279–282 | Application.pas:1004-1099 | `project_path` |
| `application.exit_active_command` | write | — | — | pcb_post_process, sch_post_process, dirty_before, dirty_after | 30 | focused | 274–275 | Application.pas:1538-1581 | — |
| `application.document_owners` | read | — | — | documents, session | 30 | session | 231–233 | Application.pas:1714-1747 | — |
| `application.claim_document` | write | `file_path` | — | document, session, previous_owner | 30 | focused | 231–233 | Application.pas:1750-1771 | — |
| `application.release_document` | write | `file_path` | — | released, session | 30 | focused | 231–233 | Application.pas:1902-1950 | — |

For PCB rows, the dispatcher reads `doc` and `kind`, and calls the profiler (`Rows.pas:85-99`, `RowsCore.pas:115-119`). The track/arc and via scope readers consume the optional filters listed above. The `poured` filter belongs to tracks and arcs (`RowsPcb.pas:1134-1164`, `RowsPadVia.pas:1700-1749`).

Row inputs omit the wire `units` key. Read and write handlers validate an optional unit tag against the empty string, `mil`, `mils` or `mm`, then process the cells as native integers. Create and delete take no unit tag. Numeric cells range from −2,147,483,647 to 2,147,483,647. The wire uses canonical decimal integers. Row writes set undo and verify to true. [UnitsProblem and row integer validation](UPSTREAM_INVENTORY.md#guarded-rows-and-geometry-maps)

Save-copy always sends the bound `board_path` and a `backup_path` of `target_path + ".bak"`. An existing target is copied there before the overwrite. A fresh target returns an empty backup path. Ordinary close sends `discard=false`. The private checkpoint restore profile sends `discard=true` after exact-path acknowledgement. Two private ownership profiles use the session target mode and the same fixed filename to address a closed document during recovery (Application.pas:1750–1771,1902–1950). The edited-document query sends only the bound filename plus the common dispatch target. Acknowledging lost edits requires a separate upstream operation.

The DRC request fixes `allow_modal=false`. The pad walk fixes `include_objects=true`, `select=false` and `clear_selection=false`. Reopen uses only `WorkspaceManager:OpenObject` with the bound document. Ratsnest reanalysis can change connection objects, so the reanalyzing query has write effect.

Section reads accept board, pads, copper, rules, classes, stamp and components. Pads and copper are paged. A change in the file, loop, serial, counts or component poses between the opening and closing stamps refuses the capture. An unchanged stamp can miss a manual geometry edit. Live row addresses expire across reload. A write can include both a nonzero written count and failed readback. Inspect all counts, per-row diagnostics and actual geometry. The adapter never replays an uncertain write. [Upstream inventory, verification and persistence](UPSTREAM_INVENTORY.md#native-verification-persistence-and-recovery)

## Refusals and evidence

Unlisted commands return `NATIVE_VERB_DENIED` before transport access. This includes autoroute, route_round, autoroute_apply, seed jobs, generic run_process, launch_command, execute_menu, script execution/eval, UI automation, unroute, gloss, clean_net, tidy_tracks, lock_net_routing, rule setters, unrestricted batch/object modification or deletion, nearest-object or selection deletes, geometry-map dump/apply, project restore and checkpoint put-back. Direct dispatch of either reopen wire name is refused. Reopen only constructs fixed arguments for the session's bound filename. Geometry-map files and raw callers' filter strings have no adapter parameter. [Upstream inventory, excluded entry points](UPSTREAM_INVENTORY.md#entry-points-excluded-from-the-routing-allowlist)

A withdrawn timeout returns `NATIVE_NOT_SENT`. A consumed request or lost acknowledgement returns `IN_DOUBT`. Upstream command failures retain the upstream code and details under `NATIVE_COMMAND_FAILED`. Changed checkout identity or a dirty tree yields `UPSTREAM_VERSION_MISMATCH`. A host protocol or script mismatch yields `VERSION_MISMATCH`.

The contract backend models a board, persistence and deterministic transport faults. Results carry `backend=contract_fake` and native validation remains `NOT_RUN`. A synthetic report cannot be used for native evidence. The legacy waypoint preview returns `NATIVE_PROBE_DEPRECATED`, and native write commands return `NATIVE_EXECUTOR_REQUIRED`. Historical waypoint receipts keep their replay and recovery guards.

Native capture includes poured track and arc rows with the fixed read filter `poured=include`. The default row read retains the bridge default. Via rows omit this filter. See [native normalization](NATIVE_NORMALIZATION.md).

The text projection of `rows.read_rows` is read-only. Its exact wire keys are `doc,kind,fields,where,offset,limit,target_document`. It fixes `doc=pcb`, `kind=text`, an empty `where`, and the fields `id,owner,designator,role,layer,text,shown,left,bottom,right,top,locked`. Bounds use integer coord. Source: `scripts/altium/Rows.pas:105-120` and `scripts/altium/RowsPcb.pas:56-69,381-425,1008-1026`.

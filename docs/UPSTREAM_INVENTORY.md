# Altium bridge provenance and historical source inventory

This inventory covers `salitronic/eda-agent` at `ba0a11494a9f870b0640615fe6f0758451e41467`. The product now ships its own Python transport and 15 Pascal units in the wheel. [Vendored files and hashes](../config/bridge-provenance.json) · [Current ABI and script attachment](ADAPTER_ABI.md)
Citations are checkout-relative unless prefixed **local**. The scope gate describes source support. Machine-B qualification remains **NOT_RUN**. The attach paths, names and versions below describe the historical source at this commit. The owned bridge is eda-ai-agent.altium, script eda-ai-agent.1, protocol 2.
Python tool names below refer to registered async functions. For example, the PCB, row and waypoint functions are nested under registration functions.
(`src/eda_agent/tools/pcb.py:1405-1417`, `src/eda_agent/tools/rows.py:490-519`, `src/eda_agent/tools/copper_edit.py:74-77`)

## Transport, host and target document

- **Attach.** In an interactive Altium session, File → Run Script → Altium_API → Dispatcher.pas → StartMCPServer calls `StartMCPPump`.
  The visible status form arms a timer and returns to the editor. The timer checks for pause and guards against re-entry.
  (`scripts/altium/Dispatcher.pas:17-42`, `scripts/altium/StatusForm.pas:3632-3667`, `scripts/altium/StatusForm.pas:3724-3754`, `scripts/altium/StatusForm.pas:3950-3974`)
- Windows also has `cli.cmd_relaunch(prjscr=None,dry_run=False,force=False,restart=False)`. It resolves a running instance, checks for a modal and an existing responder on the ordinary launch path,
  and starts the fixed script project/procedure via the Altium executable. Starting a host changes application state.
  (`src/eda_agent/cli.py:192-200`, `src/eda_agent/cli.py:485-548`)
- `tools.application.app_attach()` calls `AltiumBridge.attach()` (process check, workspace, keepalive) then `ping()`. Inspect both `attached` and `script_loaded`.
  `application.ping` → `App_Ping` returns `pong, script_version, altium_version, protocol_version, cast_errors, workspace_dir, script_projects`. The compiled constants here are `2026.12.10.1` and `2`.
  (`src/eda_agent/tools/application.py:707-732`, `src/eda_agent/bridge/altium_bridge.py:1225-1233`, `scripts/altium/Application.pas:7-68`, `scripts/altium/Main.pas:16-33`)
- `eda_agent.bridge.get_bridge()` returns a process singleton. Its `send_command(command,params=None,timeout=None)` and `send_command_async(command,params=None,timeout=None)`
  take a bridge verb, a dictionary and seconds. Normal direct async calls run on this server's worker. Multiple publishers can submit to the same host.
  (`src/eda_agent/bridge/__init__.py:5-8`, `src/eda_agent/bridge/altium_bridge.py:1428-1439`, `src/eda_agent/bridge/altium_bridge.py:2201-2216`, `src/eda_agent/bridge/altium_bridge.py:2229-2245`, `src/eda_agent/bridge/altium_bridge.py:2362-2389`, `src/eda_agent/bridge/altium_bridge.py:2418-2425`)
- IPC directory precedence is `EDA_AGENT_WORKSPACE`, an existing bound workspace, then platform default. The Windows pointer is under ProgramData.
  A request carries `protocol_version,id,command,params` and optionally `session_doc_path,actor,writes`. The client stages UTF-8 with BOM and renames to `request_<id>.json`.
  (`src/eda_agent/config.py:33-34`, `src/eda_agent/config.py:54-71`, `src/eda_agent/config.py:91-114`, `src/eda_agent/bridge/altium_bridge.py:730-761`, `src/eda_agent/bridge/altium_bridge.py:1441-1462`)
- `ProcessSingleRequest` reads and deletes the request before dispatch. Pascal checks the envelope and rejects a supplied mismatching protocol version.
  `WriteResponseFile` writes **directly** to `response_<id>.json`. Python retries incomplete JSON, consumes the result and can raise `AltiumCommandError` for persistent corruption.
  (`scripts/altium/StatusForm.pas:3233-3249`, `scripts/altium/StatusForm.pas:3269-3295`, `scripts/altium/Main.pas:3661-3675`, `scripts/altium/Main.pas:4082-4094`, `src/eda_agent/bridge/altium_bridge.py:1617-1664`)
- Wire success is `{protocol_version,id,success:true,data,error:null}`. Python returns the data plus applicable envelope notes. Handler failures carry code/message and optional details and normally raise a mapped exception.
  A Python-side policy refusal can instead return `{success:false,error:{code,message}}`. A successful envelope can carry a partial edit in its data.
  (`scripts/altium/Main.pas:3270-3277`, `scripts/altium/Main.pas:3450-3524`, `src/eda_agent/bridge/altium_bridge.py:2143-2169`, `src/eda_agent/bridge/altium_bridge.py:2179-2216`, `scripts/altium/PCB.pas:10739-10747`)
- Default polling window is 10 seconds. A progress file can extend the deadline up to 30 times, and queued work or maintenance has a separate extension path. A modal can produce an early timeout.
  A timeout on a published request triggers withdrawal if its file still exists. Inspect `AltiumTimeoutError.details["request_withdrawn"]`. Once consumed, completion can outlive the caller.
  (`src/eda_agent/config.py:267-289`, `src/eda_agent/bridge/altium_bridge.py:66-78`, `src/eda_agent/bridge/altium_bridge.py:1560-1587`, `src/eda_agent/bridge/altium_bridge.py:1670-1706`, `src/eda_agent/bridge/altium_bridge.py:2020-2052`, `src/eda_agent/bridge/altium_bridge.py:2123-2141`)
- **Adapter decision.** Record a durable operation ID before dispatch and reconcile any lost write response against the actual board. The transport ID correlates a single request file.
  A second call constructs another request. A worker or GUI timer serializes individual commands, while a checkpoint/preview/apply sequence spans several.
  (`src/eda_agent/bridge/altium_bridge.py:730-742`, `src/eda_agent/bridge/altium_bridge.py:2110-2133`, `scripts/altium/StatusForm.pas:3632-3667`, `src/eda_agent/tools/copper_edit.py:203-224`)
- **Read target.** `GetPCBBoardAnywhere` takes the front PCB when possible. Otherwise it can resolve a board from project context, open/show it, and restore the old view, or decline ambiguity.
  `ResolvePCBBoard(path)` opens/shows the named board and checks its filename. `GetPCBBoardForMutation` uses the front PCB or one unambiguous open board.
  (`scripts/altium/Main.pas:1602-1645`, `scripts/altium/Main.pas:1668-1716`, `scripts/altium/Main.pas:1732-1779`, `scripts/altium/Main.pas:1812-1879`)
- **Pin in the call that acts.** The dispatcher restores session focus, then `EnsureTarget` can front/check an explicit `target_document` and `target_project` before the handler.
  Independently, `StackBoard` consumes `board_path`, and `RowsFocusedBoard` compares the focused PCB with the resolved board. Choose target handling per command.
  (`scripts/altium/StatusForm.pas:3043-3089`, `scripts/altium/StatusForm.pas:3189-3211`, `scripts/altium/StatusForm.pas:3323-3351`, `scripts/altium/PCB.pas:6358-6366`, `scripts/altium/RowsCore.pas:1537-1581`)
- `pcb_focus_board(board_path)` → `pcb.focus_board` → `PCB_FocusBoard` resolves the absolute path, shows the PCB, verifies the front document, and returns `{focused:true,board}` or an error. A separate call can change focus again. Retain the in-call target check above.
  (`src/eda_agent/tools/pcb.py:1420-1440`, `scripts/altium/PCB.pas:18691-18725`, `scripts/altium/StatusForm.pas:3323-3351`)
- **B11 modal diagnostics.** On the Windows host, `app_ui_snapshot()` reads visible UI state, `app_wait_for_dialog(title="",timeout=30.0)` returns a matching dialog or timeout, and `app_read_window(dialog_title="",with_text=True)` reads controls and optional text. They use OS accessibility APIs outside bridge IPC and pass `reads_only=True`, so B11 can inspect a blocked host with `EDA_AGENT_UI_AUTOMATION=0`.
  (`src/eda_agent/tools/uiauto.py:3-14`, `src/eda_agent/tools/uiauto.py:88-96`, `src/eda_agent/tools/uiauto.py:1475-1517`, `src/eda_agent/tools/uiauto.py:1549-1603`, `src/eda_agent/ui/windows.py:1328-1354`)

## Board and object reads

**Principal read contract.** `layout.read_altium.read_live_board(expect_file,page=1500,fresh=False)` calls
`read_board(send,page=1500,expect_file="")`. The raw verb is `pcb.get_layout_model` → `PCB_GetLayoutModel(Params,RequestId)`.
Pass `section`, plus `offset,limit` for pages. The wrapper checks `board.file`, reads several sections, and returns a Python `LayoutBoard`.
Raw replies carry `section,units:"coord",coord_per_mil:10000`. Bad sections/kinds/layers and an unavailable PCB yield explicit errors.
(`src/eda_agent/layout/read_altium.py:26-46`, `src/eda_agent/layout/read_altium.py:613-665`, `src/eda_agent/layout/read_altium.py:764-801`, `scripts/altium/PCB.pas:29986-30068`)

- **Precision.** Raw layout lengths/positions are integer native coordinates. `MilsToCoordF` rounds mils × 10,000 and `CoordToMilsF` divides by 10,000.
  Preserve original integers, angle representation, axis and board origin in snapshots. Python converts lengths to float mils and flattens board outline arcs at a default 0.05 mil tolerance.
  (`scripts/altium/Utils.pas:12-26`, `scripts/altium/PCB.pas:28669-28691`, `scripts/altium/PCB.pas:28787-28792`, `src/eda_agent/layout/read_altium.py:37-79`)
- **Board section.** `LmBoardSection` yields full `file`, `origin:[x,y]`, `outline`, `layers`, `mech_layers`, `split_planes`. A line vertex is `[x,y]`,
  an arc vertex `[x,y,cx,cy,r,angle1,angle2]`. The traversal reads the outline without rebuilding it. Vertices are ordered elements of this read.
  (`scripts/altium/PCB.pas:28652-28692`, `scripts/altium/PCB.pas:28754-28792`)
- `tools.pcb.pcb_get_board_outline()` → `pcb.get_board_outline` → `PCB_GetBoardOutline` also returns `point_count,vertices,closing,closed,bounding_rect`.
  These are mil coordinates, with an explicit closure check at index `PointCount`. Use it to cross-check a disposable fixture's outline.
  (`src/eda_agent/tools/pcb.py:8064-8079`, `scripts/altium/PCB.pas:7928-7966`, `scripts/altium/PCB.pas:7970-8014`)
- **Layers.** Board-section `layers[].id` is a layer **string**, alongside editable name, kind, order and copper thickness. Split planes associate layer, net and regions.
  `pcb_layer_info(names=None,used_layers=False)` → `pcb.layer_info` → `PCB_LayerInfo` resolves numeric ID, token, normalized layer and user name. This reader can target the library board when a PcbLib is frontmost.
  (`scripts/altium/PCB.pas:28695-28744`, `scripts/altium/PCB.pas:28754-28792`, `src/eda_agent/tools/pcb.py:9704-9737`, `scripts/altium/PCB.pas:8758-8831`)
- `pcb_get_layer_stackup()` calls `bridge.stackup.layer_stackup(bridge,timeout=None)` → `pcb.get_layer_stackup` → `PCB_GetLayerStackup`.
  Output includes `layer_id,order,name,copper_thickness_mils,dielectric_type,dielectric_height_mils,dielectric_constant`. Missing heights may be filled from `pcb.physical_stack` → `PCB_PhysicalStack`.
  For a direct read, `pcb.get_physical_stack` dispatches with empty parameters. The public `pcb_physical_stack(style=None)` can also **set** stack style.
  (`src/eda_agent/tools/pcb.py:7378-7390`, `src/eda_agent/bridge/stackup.py:19-50`, `scripts/altium/PCB.pas:7101-7126`, `scripts/altium/PCB.pas:7140-7176`, `scripts/altium/PCB.pas:6519-6565`, `scripts/altium/PCB.pas:35397-35399`, `src/eda_agent/tools/pcb.py:3128-3150`)
- **Nets/classes.** `pcb_get_nets()` → `pcb.get_nets` → `PCB_GetNets` iterates net objects and returns `{nets:[name,...],count}`.
  Layout `classes` → `LmClassesSection` supplies net classes and differential-pair memberships. A net name identifies declared membership. Use a connectivity query for physical membership.
  (`src/eda_agent/tools/pcb.py:1409-1417`, `scripts/altium/PCB.pas:133-170`, `scripts/altium/PCB.pas:29809-29896`, `src/eda_agent/layout/read_altium.py:657-665`, `scripts/altium/PCB.pas:14659-14687`)
- **Components.** `section=components` → `LmComponentsSection` returns `components[]` with ref, footprint, comment, x/y, rotation, layer, locked, height, bounding box, mechanical primitives and bodies.
  Preserve the ref and footprint association. The normalized Python component can derive a courtyard from bodies or pads if it lacks the expected mechanical primitives.
  (`scripts/altium/PCB.pas:28846-28893`, `scripts/altium/PCB.pas:28949-28992`, `src/eda_agent/layout/read_altium.py:209-247`)
- **Pads.** `section=pads` → `LmPadsSection` returns `pads,offset,count,more`. Each pad has owner designator, pad name, net, absolute x/y, rotation, native layer and stack mode.
  Each multilayer pad has entries for signal layers (plane connections require separate evidence). Entries include shape, X/Y sizes, corner percentage, offsets and pad-removed flag for multilayer pads.
  (`scripts/altium/PCB.pas:29026-29061`, `scripts/altium/PCB.pas:29078-29111`, `scripts/altium/PCB.pas:29119-29152`)
- Pad fields also include top/mid/bottom fallback shapes and sizes, hole size/type/width/rotation, plating and mask data. `LmShapeName` maps custom to a label and defaults its result to round.
  A custom outline cannot be reconstructed from that label and two sizes. Bind endpoints to a unique observed pad, and block unsupported pad stacks in A04.
  (`scripts/altium/PCB.pas:28562-28572`, `scripts/altium/PCB.pas:28999-29025`, `scripts/altium/PCB.pas:29113-29137`, `src/eda_agent/layout/read_altium.py:250-279`)
- `pcb_object_outline(expansion=0,layer="",limit=200)` → `pcb.object_outline` → `PCB_ObjectOutline` reads contours for the current selection on a specified layer. Through pads and vias default to top copper.
  It returns per-object contours and holes in mils with arcs flattened, plus failure and truncation counts/flags. Bind the selection to the intended pad before using this evidence for custom geometry.
  (`src/eda_agent/tools/pcb.py:7585-7614`, `scripts/altium/PCB.pas:14133-14176`, `scripts/altium/PCB.pas:14184-14233`)
- **Copper.** `pcb_get_copper(kinds="",layer="",selected=False,offset=0,limit=1500)` selects `section=copper` → `LmCopperSection`.
  Page using `count,more`. Rows carry kind `k`, layer, net, owning component, keepout, in_polygon, parent pour and pour net. This payload lacks stable primitive IDs and a general lock field.
  (`src/eda_agent/tools/pcb.py:10407-10455`, `scripts/altium/PCB.pas:29480-29510`, `scripts/altium/PCB.pas:29670-29672`, `scripts/altium/PCB.pas:30013-30052`)
- Tracks encode `v=[x1,y1,x2,y2,width]`. Arcs encode `[cx,cy,r,start_angle,end_angle,line_width]`.
  Vias encode `[x,y,size,hole]`, low/high layer names, per-intersected-signal-layer sizes and mask data. Preserve explicit span and annuli for clearance.
  (`scripts/altium/PCB.pas:29496-29534`, `src/eda_agent/layout/read_altium.py:319-333`)
- `pcb_get_vias(net="",offset=0,limit=0)` → `pcb.get_vias` → `PCB_GetVias` offers a separate check in absolute mils.
  It returns x/y, size, hole size, net, low/high layer, total matching count, returned, offset and more. The array position is a page position.
  (`src/eda_agent/tools/pcb.py:9418-9446`, `scripts/altium/PCB.pas:13127-13150`, `scripts/altium/PCB.pas:13163-13197`)
- **Regions, fills, cutouts and pours.** Region rows carry native kind, cutout/copper booleans, outer `pts`, holes and optional true-arc `shape`.
  A fill records rectangular corners and rotation. A polygon row describes its boundary with line/arc vertices, name and pour-over flag. Its poured primitives are attributed separately.
  (`scripts/altium/PCB.pas:28592-28622`, `scripts/altium/PCB.pas:29209-29261`, `scripts/altium/PCB.pas:29469-29486`, `scripts/altium/PCB.pas:29536-29578`)
- `pcb_get_pour_outline(index,name="")` → `pcb.pour_outline` → `PCB_PourOutline` reads the nominal boundary including arcs and closing vertex.
  `pcb_get_pour_copper(index,name="")` → `pcb.pour_copper` → `PCB_PourCopper` reads poured region contours and holes in mils. Hatched strokes are counted and available through copper extraction. Both use a shifting board index with an optional name guard.
  (`src/eda_agent/tools/pcb.py:10081-10129`, `scripts/altium/PCB.pas:14045-14107`, `scripts/altium/PCB.pas:14236-14285`, `scripts/altium/PCB.pas:14290-14343`)
- **Keepouts.** Layout extraction carries `IsKeepout`. Python also treats KeepOutLayer as a keepout. For restrictions by object type,
  `tools.generic.obj_query(object_type,properties,scope="active_doc",filter="",limit=0)` → `generic.query_objects` → `Gen_QueryObjects` can request `IsKeepoutForCopper/Track/Via/SMDPad/THPad` on tracks, arcs, fills and regions. A04 should preserve restrictions or reject the affected geometry.
  (`scripts/altium/PCB.pas:29405-29407`, `src/eda_agent/layout/read_altium.py:292-307`, `src/eda_agent/tools/generic.py:775-793`, `scripts/altium/Generic.pas:5986-6025`, `scripts/altium/PCBGeneric.pas:1401-1423`)
- **Consistency of projection.** The normalized reader may export a temporary board ASCII file, read/delete it, and fall back to paged script reads.
  It repairs pour net assignments and filters apparent cutouts. A changing stamp prevents caching the result but the caller still receives it. Keep raw section data and independently check capture consistency.
  (`scripts/altium/PCB.pas:29968-29983`, `src/eda_agent/layout/read_altium.py:381-413`, `src/eda_agent/layout/read_altium.py:646-659`, `src/eda_agent/layout/read_altium.py:678-712`, `src/eda_agent/layout/read_altium.py:783-801`)
- **Renderer read used by the local probe.** Direct `send_command_async("generic.get_pcb_geometry",{},timeout=120.0)` → `Gen_GetPcbGeometry`. It resolves a board with `GetPCBBoardAnywhere`.
  Output is counts, bbox, outline, tracks, arcs, pads, vias, texts, regions, components and layer display settings. It iterates seven object types, uses float mils for lengths, and omits board path, rules, fill/polygon records and general primitive identities.
  (`src/eda_agent/tools/route.py:29-50`, `scripts/altium/Generic.pas:20552-20625`, `scripts/altium/Generic.pas:20643-20685`, `scripts/altium/Generic.pas:20726-20758`, `scripts/altium/Generic.pas:20875-20949`)

## Rules and precedence

- `tools.pcb.pcb_get_design_rules()` → `pcb.get_design_rules` → `PCB_GetDesignRules`. Board read, no arguments. It enumerates rule objects and returns
  `rules[],count,board_path`, with name, native kind ordinal, enabled, priority, both scope expressions, comment, descriptor, schematic origin, DRC enabled and, for some kinds, `gap_mm`.
  Record ordinal plus descriptor and version. The upstream wrapper cautions that ordinals vary by build.
  (`src/eda_agent/tools/pcb.py:3929-3951`, `scripts/altium/PCB.pas:533-582`, `scripts/altium/PCB.pas:586-648`)
- Layout `section=rules` → `LmRulesSection` gives `rules[]` with `scope1,scope2`, a separate `typed[]` joined by name, and `rooms[]`.
  Typed reads expose clearance gap, width min/max/preferred **on eTopLayer**, and hole-size limits in native coordinates. They do not enumerate the width triple independently on every routing layer.
  (`scripts/altium/PCB.pas:29675-29752`, `scripts/altium/PCB.pas:29760-29805`, `src/eda_agent/layout/read_altium.py:584-599`)
- `pcb_get_rule_properties(name)` → `pcb.get_rule_properties` → `PCB_GetRuleProperties` looks up an existing rule by name. Missing name/unknown rule is an error.
  The clearance subtype adds `object_clearances` in mils by pair of object kinds. `gap_mm` and the descriptor have different representations. Board-outline clearance's per-object table is a documented gap.
  (`src/eda_agent/tools/pcb.py:3932-3938`, `src/eda_agent/tools/pcb.py:11226-11254`, `scripts/altium/PCB.pas:1295-1330`, `scripts/altium/PCB.pas:1375-1437`)
- **Via style and routing layers.** Layout rules preserve their descriptors/scopes. Python recognizes the “routing via” and “routing layers” prefixes and parses numeric descriptor fields.
  The waypoint helper takes preferred via diameter/hole from a matched rule or substitutes defaults. The typed layout arrays above lack a complete per-layer permission matrix and typed via-style table.
  Require evidence for permitted layers, span, drill and diameter before enabling a via style. A default selected by the helper supplies no such evidence.
  (`src/eda_agent/layout/rules.py:28-38`, `src/eda_agent/layout/rules.py:63-82`, `src/eda_agent/layout/copper_edit.py:127-138`, `scripts/altium/PCB.pas:29716-29777`)
- **Drill spans.** `pcb_get_drill_pairs()` → `pcb.get_drill_pairs` → `PCB_GetDrillPairs` reads the resolved board's `count,pairs[]`. Each pair has an index, low/high layer names, description, backdrill and plot flags. A failed pair lookup skips its row. A04 should check count and span before authorizing a via.
  (`src/eda_agent/tools/pcb.py:1867-1875`, `scripts/altium/PCB.pas:24562-24579`, `scripts/altium/PCB.pas:24586-24611`)
- **Differential pairs.** `pcb_get_differential_pairs()` → `pcb.get_differential_pairs` → `PCB_GetDifferentialPairs` returns `count,pairs[]` with member net names, lengths and skew in mils. `pcb_get_diff_pair_rules()` → `pcb.get_diff_pair_rules` → `PCB_GetDiffPairRules` returns `count,diff_pair_rules[]` with enabled state, both scopes, comment and descriptor. Join membership to applicable rules for A04/B14.
  (`src/eda_agent/tools/pcb.py:6927-6947`, `src/eda_agent/tools/pcb.py:9403-9415`, `scripts/altium/PCB.pas:19525-19587`, `scripts/altium/PCB.pas:13084-13120`)
- **Rooms.** `pcb_get_room_rules()` → `pcb.get_room_rules` → `PCB_GetRoomRules` returns `count,room_rules[]` with enabled state, confinement kind, scope, comment and bounds in mils. An unreadable bounding rectangle defaults to zeros. A04/B14 should refuse affected edits when drill, pair or room constraints are unsupported or unresolved.
  (`src/eda_agent/tools/pcb.py:10636-10647`, `scripts/altium/PCB.pas:15198-15204`, `scripts/altium/PCB.pas:15215-15255`)
- **Native scope tests.** `pcb_find_dominant_rule(object1,object2="",rule_name="",rule_kind=None)` → `pcb.find_dominant_rule` → `PCB_FindDominantRule` uses Altium's unary/pair resolution.
  Object references are designator, designator.pad or net:name. Result is `{rule_kind,found,rule?}`. `pcb_check_rule_scope(rule_name,object1,object2="")` → `pcb.rule_scope_check` → `PCB_RuleScopeCheck` returns scope inclusion and applicability for existing objects.
  (`src/eda_agent/tools/pcb.py:1742-1778`, `src/eda_agent/tools/pcb.py:1819-1846`, `scripts/altium/PCB.pas:24080-24121`, `scripts/altium/PCB.pas:24158-24219`, `scripts/altium/PCB.pas:24439-24523`)
- `pcb_measure_clearance(object1,object2)` → `pcb.measure_clearance` → `PCB_MeasureClearance` additionally accepts uniquely matched primitive filters. It reports distance in mm/mils and the native clearance rule, gap and violation.
  These probes need real objects. The local layout rule evaluator sorts enabled rules by priority, skips unknown predicates, and can return zero clearance when no applicable gap was found.
  (`src/eda_agent/tools/pcb.py:1780-1816`, `scripts/altium/PCB.pas:24223-24292`, `scripts/altium/PCB.pas:24359-24436`, `src/eda_agent/layout/rules.py:324-339`, `src/eda_agent/layout/rules.py:405-436`)

## Copper edits, addressing and permissions

### Additions and the waypoint helper

- **Track batch.** `tools.pcb.pcb_place_tracks(tracks=None,board_path="",file="")` → `pcb.place_tracks` → `PCB_PlaceTracks`. Use the inline list and an explicit board.
  Wire rows are comma-separated `x1,y1,x2,y2,width,layer,net` in mils, joined by pipes. The public wrapper checks staircases/short segments. The handler binds known nets, skips unknown names and zero-length segments, and inserts accepted tracks.
  Reply has `placed,failed,zero_length,unknown_layers,unknown_nets`, with current-layer information when used. No created handles. Each batch may partly succeed.
  (`src/eda_agent/tools/pcb.py:8629-8648`, `src/eda_agent/tools/pcb.py:8673-8700`, `scripts/altium/PCB.pas:10551-10587`, `scripts/altium/PCB.pas:10656-10747`)
- **A08 pad-entry stubs.** Both Python wrappers, `pcb_place_tracks` (rows with `net_name`) and `pcb_apply_geometry_map` (new tracks with `net`), run `staircase.find` then `staircase.short`. The latter flags lengths above 0.001 mil and below track width unless marked `stub=True`. The flag applies only to the short-track test. Verify actual pad/via entry before setting it. A05/A08 must enforce geometry checks themselves when dispatching raw verbs.
  (`src/eda_agent/tools/pcb.py:8673-8686`, `src/eda_agent/tools/pcb.py:6442-6456`, `src/eda_agent/layout/staircase.py:23-41`, `src/eda_agent/layout/staircase.py:181-207`, `scripts/altium/PCB.pas:10656-10747`)
- The bridge also dispatches `pcb.place_track` → `PCB_PlaceTrack`. A direct call takes x1/y1/x2/y2, width, layer, net_name and optional keepout. The handler uses `GetPCBBoardAnywhere`.
  It returns `placed:true` plus geometry, layer and keepout. Use the path-targeted batch or row create for a single addition as well.
  (`scripts/altium/PCB.pas:10420-10470`, `scripts/altium/PCB.pas:10477-10518`, `scripts/altium/PCB.pas:10574-10584`, `scripts/altium/PCB.pas:35429-35436`)
- **Via.** `pcb_place_via(x,y,net="",size=50,hole_size=28,low_layer="TopLayer",high_layer="BottomLayer",size_mm=None,hole_size_mm=None)`
  → `pcb.place_via` → `PCB_PlaceVia`. Direct wire dimensions and absolute x/y are mils. The handler validates size, layer names and named net, binds the via, and returns `placed,x,y,size,hole_size,low_layer,high_layer`. No new ID.
  (`src/eda_agent/tools/pcb.py:8579-8589`, `src/eda_agent/tools/pcb.py:8610-8626`, `scripts/altium/PCB.pas:10308-10367`, `scripts/altium/PCB.pas:10378-10412`)
- Prefer `pcb_place_vias(vias=None,board_path="",file="")` → `pcb.place_vias` → `PCB_PlaceVias`.
  Each wire row is `x,y,size,hole_size,low_layer,high_layer,net`. The wrapper validates rows, while the Pascal parser supplies defaults for malformed numeric text. It returns placed/failed counts and unresolved layer/net strings.
  Start with explicit through spans. Read the actual net, span, sizes and drill before accepting an addition.
  (`src/eda_agent/tools/pcb.py:8703-8719`, `src/eda_agent/tools/pcb.py:8733-8770`, `scripts/altium/PCB.pas:10758-10785`, `scripts/altium/PCB.pas:10850-10926`)
- **Arc.** `pcb_place_arc(x_center,y_center,radius,start_angle=0,end_angle=360,width=10,layer="TopLayer",keepout=None)` → `pcb.place_arc` → `PCB_PlaceArc`.
  Single-arc placement accepts mils/degrees, uses the resolved board, returns placed geometry and keepout, and takes no net. For a netted arc, `pcb_place_arcs(arcs,width=10,layer="",net="",keepout=None,board_path="")`
  → `pcb.place_arcs` → `PCB_PlaceArcs` takes center, radius, angles, width, layer, net and keepout per row. It returns batch counts and unknown names. Created objects require separate identity reads.
  (`src/eda_agent/tools/pcb.py:8773-8828`, `scripts/altium/PCB.pas:11617-11659`, `scripts/altium/PCB.pas:11672-11709`, `scripts/altium/PCB.pas:10933-10978`, `scripts/altium/PCB.pas:11070-11138`)
- **Explicit path.** `tools.copper_edit.pcb_route_path(expect_file,net,start,waypoints,layer="",width=0,via_size=0,hole_size=0,diagonal_first=False,clearance=0,dry_run=False)`.
  This is a registered Python composite. Its read calls `read_live_board(...,fresh=True)`. Its write calls the two batch handlers above. No Pascal `pcb_route_path` handler is needed.
  `start` and waypoints take absolute x/y in mils, with optional layer and waypoint `through`. Width, sizes and clearance are mils. A different layer at a waypoint requests a via.
  (`src/eda_agent/tools/copper_edit.py:25-71`, `src/eda_agent/tools/copper_edit.py:150-209`, `src/eda_agent/layout/copper_edit.py:359-405`)
- Precheck constructs straight/45-degree legs, resolves the net/layers, evaluates finite copper shapes and compares foreign-net clearance with the maximum of the selected gap and the caller's floor.
  It skips same-net collisions and checks keepout penetration and outline crossing. It does not establish that chosen endpoints are pads, or that a positive edge-clearance rule is met.
  (`src/eda_agent/layout/copper_edit.py:55-76`, `src/eda_agent/layout/copper_edit.py:98-138`, `src/eda_agent/layout/copper_edit.py:337-405`)
- The result is `{tracks,vias,clashes,written}`, with `piece,with,layer,gap,required` per clash, or an error. Dry run or a clash exits before placement.
  Apply rechecks `expect_file` then sends track and via batches separately. It sets `written=true` after they return, even when counts show failures.
  `placed.{tracks,vias}.{placed,failed}` strips native diagnostics and contains no object IDs. Keep full native results for reconciliation.
  (`src/eda_agent/tools/copper_edit.py:40-71`, `src/eda_agent/tools/copper_edit.py:198-224`, `src/eda_agent/layout/copper_edit.py:381-405`)
- `pcb_drag_copper(expect_file,dx=0,dy=0,via=None,track=None,clearance=0,dry_run=False)` resolves a unique seed by mil geometry, plans moves for connected copper, and returns old/new geometry, refusals and clashes. On apply, `generic.batch_modify` → `Gen_BatchModify` sets via X/Y and stretches track endpoints. Filters use old coordinates and optional net. A match count other than one produces a warning after the write. Exclude this multi-object drag from A05's single-object update.
  (`src/eda_agent/tools/copper_edit.py:227-261`, `src/eda_agent/tools/copper_edit.py:265-325`, `scripts/altium/Generic.pas:6906-6947`, `src/eda_agent/layout/read_altium.py:37-46`)
- `pcb_fanout_pads(expect_file,designators=None,nets=None,pads=None,width=0,via_size=0,hole_size=0,low_layer="",high_layer="",max_distance=60,clearance=0,dry_run=False)` plans track/via pairs for selected pads in mils. It returns planned geometry, skipped pads and unknown names. Apply rechecks focus and calls the track/via batch verbs. Keep generated fanouts outside the explicit-waypoint allowlist.
  (`src/eda_agent/tools/copper_edit.py:51-71`, `src/eda_agent/tools/copper_edit.py:76-123`, `src/eda_agent/tools/copper_edit.py:127-147`)

### Guarded rows and geometry maps

- **Identity read.** `tools.rows.rows_read(doc,kind,scope=None,layer="",where="",fields="",offset=0,limit=5000,units="",library_path="",profile=False,document_path="")`
  → `rows.read_rows`. For PCB track/arc use `RowsPcbTrackRead/RowsPcbArcRead` → `RowsPcbRead`. Pad/via use `RowsPcbPadRead/RowsPcbViaRead` → `RowsPVPcbRead`.
  The PCB must be frontmost. Rows encode fields and cell arrays, count, offset, more, scanned and note. The Python wrapper takes `units="coord"` for integer lengths and 1/10,000-degree angles (default mm). Omit `units` on raw IPC. PCB read/write validate the optional tag with `UnitsProblem` before forcing native coordinates (`scripts/altium/Utils.pas:85-93`, `scripts/altium/RowsPcb.pas:1191-1197,1317-1323`).
  (`src/eda_agent/tools/rows.py:42-66`, `src/eda_agent/tools/rows.py:506-519`, `src/eda_agent/tools/rows.py:557-578`, `scripts/altium/Rows.pas:107-127`, `scripts/altium/RowsPcb.pas:1180-1189`, `scripts/altium/RowsPcb.pas:1277-1286`, `scripts/altium/RowsPadVia.pas:2302-2321`, `scripts/altium/RowsCore.pas:640-658`, `scripts/altium/RowsCore.pas:1552-1581`)
- `id` is a stringified live `I_ObjectAddress`. Row writes search for that address within the current scope. Geometry maps instead use a dump ordinal plus old geometry.
  Upstream explicitly describes the lack of a known handle surviving save/reopen. Use addresses only within a verified live snapshot. Across reload, re-identify by document, kind, owner, net, span/layer and unique geometry.
  (`scripts/altium/RowsPcb.pas:777-807`, `scripts/altium/RowsPadVia.pas:2181-2209`, `src/eda_agent/geometry_map.py:3-20`)
- **Create with returned IDs.** `rows_create(kind,footprint="",rows=None,like="",units="",library_path="",profile=False,symbol="",part=1,mode=0,functions_from_description=False,document_path="",doc="")`
  → `rows.create_rows` → `RowsPcbCreate` for PCB track/arc/text/region. For copper, give `doc="pcb"`, explicit layer, net and complete geometry. Board via creation is absent from this dispatch.
  All layers/named nets are checked first. The handler then reports `rows,created,failed,ids,note`. Python fills `results[{row,id,ok}]` from IDs. A setter failure can still leave an added object with an address. Inspect failed counts and geometry.
  (`src/eda_agent/tools/rows.py:467-476`, `src/eda_agent/tools/rows.py:688-722`, `scripts/altium/Rows.pas:193-209`, `scripts/altium/RowsCreate.pas:1813-1827`, `scripts/altium/RowsCreate.pas:1842-1879`, `scripts/altium/RowsCreate.pas:1893-1950`)
- **Update.** `rows_write(doc,kind,rows,scope=None,units="",library_path="",profile=False,undo=True,document_path="",verify=True)`
  → `rows.write_rows` → `RowsPcbTrackWrite/RowsPcbArcWrite` or `RowsPcbViaWrite`. Inputs include live ID, `?field` old-value guards and fields to change.
  Track endpoints, width and layer and arc center/radius/angles/width/layer are writable. Via size, hole and some stack fields are writable. Via x/y and low/high layer are read-only in this API.
  (`src/eda_agent/tools/rows.py:581-615`, `scripts/altium/Rows.pas:167-181`, `scripts/altium/RowsPcb.pas:36-53`, `scripts/altium/RowsPcb.pas:678-702`, `scripts/altium/RowsPadVia.pas:41-49`, `scripts/altium/RowsPadVia.pas:2302-2311`)
- Row update validates IDs, guards and target layers before writing. Application and readback run per object and report `written,failed,results` and notes. A mid-write failure can leave earlier changes.
  Keep undo/verify enabled, guard lock and ownership where exposed, and reconcile the complete patch. Via row fields omit `locked`, so obtain it independently.
  (`scripts/altium/RowsPcb.pas:1371-1394`, `scripts/altium/RowsPcb.pas:1396-1453`, `scripts/altium/RowsPcb.pas:1462-1540`, `scripts/altium/RowsPadVia.pas:41-49`, `scripts/altium/RowsPadVia.pas:2181-2217`, `scripts/altium/RowsPadVia.pas:2248-2271`, `scripts/altium/PCBGeneric.pas:1428-1431`)
- **Delete by rows.** `rows_delete(doc,kind,symbol="",part=None,mode=None,where="",library_path="",profile=False,document_path="",everything=False,footprint="",layer="",scope=None)`
  → `rows.delete_rows` → `RowsPcbDelete`. PCB supports free tracks/arcs/text/regions. The handler forces free owner and excludes poured objects, requires criteria or explicit all, removes matches, then walks again.
  Reply is `{doc,kind,matched,removed,left,route}`. For a track, compile an ID/old-fields predicate with lock and net guards. Require exactly the intended identities and verify the delta. PCB via is absent from the row delete dispatch.
  (`src/eda_agent/tools/rows.py:819-833`, `src/eda_agent/tools/rows.py:884-927`, `scripts/altium/Rows.pas:211-227`, `scripts/altium/RowsCreate.pas:1982-2026`, `scripts/altium/RowsCreate.pas:2028-2063`)
- The Python delete wrapper has no `units` argument. It interprets PCB `where` lengths and scope bounds as mm and scales them to wire integers. Passing native coordinates to the wrapper scales them again or fails validation. For A05, encode old geometry and bounds in integer `coord` and call raw `rows.delete_rows` with the verified target and predicates.
  (`src/eda_agent/tools/rows.py:56-66`, `src/eda_agent/tools/rows.py:253-284`, `src/eda_agent/tools/rows.py:819-833`, `src/eda_agent/tools/rows.py:909-917`, `scripts/altium/RowsCreate.pas:1983-2001`, `scripts/altium/RowsCreate.pas:2020-2025`)
- **Move, delete and replace using free primitives.** `pcb_apply_geometry_map(map_path,board_path,tolerance_mil=0.01,angle_tolerance_deg=1e-4,dry_run=False,repour=True,region_shape="rebuild",kinds="",layer="",nets="",selected=False,name="",bounds="")`
  → `pcb.dump_free_primitives` / `PCB_DumpFreePrimitives`, then `pcb.apply_free_primitives` / `PCB_ApplyFreePrimitives`. Both use map-specific board resolution. Map geometry is absolute mils, dump/edit files carry native coordinate integers.
  (`src/eda_agent/tools/pcb.py:6309-6359`, `src/eda_agent/tools/pcb.py:6458-6489`, `src/eda_agent/tools/pcb.py:6505-6525`, `src/eda_agent/geometry_map.py:3-20`, `scripts/altium/PCB.pas:9686-9711`, `scripts/altium/PCB.pas:31038-31120`, `scripts/altium/PCB.pas:31460-31530`)
- Map track keys include layer/width/endpoints, arc keys include layer/width/center/radius/angles, via keys are x/y. A via move changes x/y. A via delete removes that matched object.
  Matching can pair identical duplicates by multiplicity. The apply pass skips stale/missing ordinals and continues with matches and creates. A mixed delete/create is one edit group with partial outcomes.
  (`src/eda_agent/geometry_map.py:37-52`, `src/eda_agent/geometry_map.py:219-264`, `scripts/altium/PCB.pas:31564-31582`, `scripts/altium/PCB.pas:31620-31722`, `scripts/altium/PCB.pas:31744-31781`, `scripts/altium/PCB.pas:31828-31847`, `scripts/altium/PCB.pas:32355-32390`)
- The dump excludes component, polygon and dimension members and can filter by net through `GmKeep`. Apply rechecks free membership and old geometry. Neither phase guards `Moveable`, and apply does not recheck net membership for an existing track/via. Geometry-map via creation always sets TopLayer–BottomLayer.
  Before each map apply, A05 must independently verify the unique current match, `locked=false`, authorized net and span for every affected existing track/via. If that state can change before mutation, refuse the edit. Verify the resulting delta.
  (`scripts/altium/PCB.pas:31004-31035`, `scripts/altium/PCB.pas:31153-31164`, `scripts/altium/PCB.pas:31219-31229`, `scripts/altium/PCB.pas:31618-31653`, `scripts/altium/PCB.pas:31755-31794`, `scripts/altium/PCB.pas:31828-31847`, `scripts/altium/PCB.pas:32379-32390`)
- Dry run writes a dump and returns `match`. Apply also returns `applied,stale,missing,deleted,created,create_failed,create_refused,*_readback_off,by_kind`. Shared workspace filenames are `geometry_dump.tsv` and `geometry_edits.tsv`.
  Compile only allowed fields into executor-owned files, serialize both phases, disable repour, require complete unique matches and checkpoint before dispatch. Verify via net/span/lock separately from its x/y match.
  (`src/eda_agent/tools/pcb.py:6458-6516`, `src/eda_agent/geometry_map.py:37-52`, `scripts/altium/PCB.pas:32355-32390`, `scripts/altium/PCB.pas:32533-32558`)
- **Nearest-object delete.** `pcb_delete_object(x,y,layer="",object_type="track")` → `pcb.delete_object` → `PCB_DeleteObject`. It searches within 100 mils on an unambiguous board.
  It deletes the chosen match *before* returning its net, layer, bbox, distance and number of equally close alternatives. Exclude it from ID-bound edits.
  (`src/eda_agent/tools/pcb.py:9917-9959`, `scripts/altium/PCB.pas:13306-13342`, `scripts/altium/PCB.pas:13425-13476`)

### Locking, selection and protected content

- Track/arc row schemas expose `locked,selected,keepout,poured,owner`. Generic PCB properties expose `Locked = not Moveable`, component membership and polygon membership. Selection is mutable UI state.
  `pcb_get_selected_objects(properties="ObjectId,X,Y,Layer,Net")` → `pcb.get_selected_objects` → `PCB_GetSelectedObjects` enumerates selected objects and returns `objects,count`. Treat `ObjectId` as an object type, and record live row addresses separately.
  (`scripts/altium/RowsPcb.pas:36-53`, `scripts/altium/PCBGeneric.pas:1397-1404`, `scripts/altium/PCBGeneric.pas:1428-1435`, `src/eda_agent/tools/pcb.py:8082-8106`, `scripts/altium/PCB.pas:8017-8085`, `scripts/altium/Generic.pas:20655-20673`)
- `pcb_lock_net_routing(nets,lock,lock_components=False)` → `pcb.lock_net_routing` → `PCB_LockNetRouting` changes track/arc/via Moveable flags and optionally parts attached to those nets.
  Keep lock-changing tools outside routing authority. Validate both locked objects and operator-protected nets. Owning a scope requires separate operator authorization.
  (`src/eda_agent/tools/pcb.py:7168-7213`, `scripts/altium/PCB.pas:5060-5108`, `scripts/altium/PCB.pas:5118-5169`)
- `app_document_owners()`, `app_claim_document(file_path)`, `app_release_document(file_path="")` map to `application.document_owners/claim_document/release_document` and `App_DocumentOwners/App_ClaimDocument/App_ReleaseDocument`.
  The first reports session/held/age. Claim takes over ownership. Release relinquishes it. The per-document refusal expires on idle and depends on request write classification and actor. Human edits can interleave.
  (`src/eda_agent/tools/application.py:1383-1433`, `scripts/altium/Application.pas:2104-2108`, `scripts/altium/StatusForm.pas:2895-2915`, `scripts/altium/StatusForm.pas:3384-3406`)

## Native verification, persistence and recovery

- **Batch DRC.** `tools.pcb.pcb_run_drc(allow_modal=False,detail="full")` → `pcb.run_drc` → `PCB_RunDRC` on the resolved board, with a 120-second polling window.
  The default calls `Board.RunBatchDesignRuleCheck(report_path,0,False,False)`, reads native violation objects and writes a workspace HTML report. It refuses shelved polygons that could raise a blocking dialog.
  The optional modal path focuses the board and runs the PCB checker dialog. Leave that path disabled on the unattended executor.
  (`src/eda_agent/tools/pcb.py:4103-4119`, `src/eda_agent/tools/pcb.py:4145-4158`, `scripts/altium/PCB.pas:3178-3189`, `scripts/altium/PCB.pas:3216-3250`, `scripts/altium/PCB.pas:3262-3291`)
- Wire fields include `mode,board_path,drc_triggered,drc_confirmed,batch_returned,report_present,report_path,violation_count,violations` in batch mode. At most 100 records are embedded.
  Each record can include rule, name, description, location and the two implicated primitives. The shared report path and best-effort deletion mean a file-existence check can accept an old report.
  Archive a fresh report per run under the executor lease and compare its origin, coverage and violation delta against the baseline.
  (`scripts/altium/PCB.pas:3021-3129`, `scripts/altium/PCB.pas:3229-3248`)
- Python `enrich_drc` parses report counts, checked rules and stop limit when available, reads the rule sheet, computes its fingerprint, and checks approvals, rule changes and ignored pours.
  `verdict` distinguishes unconfirmed, incomplete, failed, changed/unapproved rules and waivers. A rule-read exception yields `rules_unknown`. The decision function does not require every mandatory rule to appear in the report. A10 must check that coverage explicitly.
  (`src/eda_agent/export/drc_rules.py:180-201`, `src/eda_agent/export/drc_rules.py:237-266`, `src/eda_agent/export/drc_rules.py:314-367`)
- `pcb_drc_rules(action="show",note="")` reads `pcb.get_design_rules`. The `show` and `changes` actions read the approved sheet beside the board, `<board-stem>.DrcRules.json`. Only `approve` writes it. A confirmed, complete, violation-free run with readable rules and no baseline yields `pass_unapproved_rules`. A10 can use an existing approved sheet or evaluate raw `pcb.run_drc` and its HTML report against independently approved rules. Keep approval outside the routing job.
  (`src/eda_agent/tools/pcb.py:3954-4011`, `src/eda_agent/export/drc_rules.py:25-31`, `src/eda_agent/export/drc_rules.py:52-56`, `src/eda_agent/export/drc_rules.py:237-256`, `src/eda_agent/export/drc_rules.py:314-365`)
- `pcb_get_clearance_violations(net="",offset=0,limit=200)` → `pcb.get_clearance_violations` → `PCB_GetClearanceViolations`.
  This read pages existing violation objects by substring and returns count, returned, has_more, records and `drc_triggered:false`. Zero records can precede the first run.
  (`src/eda_agent/tools/pcb.py:4065-4100`, `scripts/altium/PCB.pas:12927-12994`)
- **Ratsnest.** `pcb_get_unrouted_nets(reanalyze=True)` → `pcb.get_unrouted_nets` → `PCB_GetUnroutedNets`.
  `ReanalyzeConnectedNets` calls `AnalyzeNet` only for nets with existing `eConnectionObject`s. A replacement can break a previously fully routed net while it still has zero ratsnest lines. Reanalysis skips it in that state. False reads stored lines.
  Returns `unrouted_nets[{net,unrouted_connections}],net_count,total_unrouted,reanalyzed`. B08 should compare the affected pad pairs before and after using the physical walk and a layer-aware connectivity graph.
  (`src/eda_agent/tools/pcb.py:10028-10051`, `scripts/altium/PCB.pas:13717-13749`, `scripts/altium/PCB.pas:13770-13832`)
- **Physical component walk.** `pcb_connected_copper(object_type="",filter="",pad="",limit=20000,include_objects=False,select=False,clear_selection=False)`
  → `pcb.connected_copper` → `PCB_ConnectedCopper`. Pad shorthand builds a component/name filter. The handler picks the **first** seed match, walks spatial neighbors with zero native primitive distance, and returns per-kind counts, nets, total, capped and optional object descriptions with layer/net/bounds in mils.
  Missing seed, invalid kind and noncopper seed can error. A capped traversal is incomplete. Selection options alter UI state. Set both to false for verification.
  (`src/eda_agent/tools/pcb.py:10251-10258`, `src/eda_agent/tools/pcb.py:10296-10317`, `scripts/altium/PCB.pas:14668-14688`, `scripts/altium/PCB.pas:14734-14815`, `scripts/altium/PCB.pas:14832-14891`)
- The touch predicate treats every via as spanning layers. Returned object descriptions have no pad designator/name or row address. B08 must test branch preservation by uniquely mapped terminals, and exclude blind/buried spans until the check distinguishes them.
  (`scripts/altium/Library.pas:19464-19467`, `scripts/altium/PCB.pas:14681-14688`, `scripts/altium/PCB.pas:14839-14848`)
- **Modified and revision.** `tools.application.app_list_documents()` → `application.get_open_documents` → `App_GetOpenDocuments` returns document rows including path, kind, loaded, modified and bridge edit metadata.
  `DocIsModified` defaults false on failure. API edits can leave the editor flag false. `section=stamp` → `LmStampSection` returns file, loop, command serial, primitive counts and component poses. A manual track drag can leave all these unchanged.
  (`src/eda_agent/tools/application.py:1476-1505`, `scripts/altium/Application.pas:165-196`, `scripts/altium/Main.pas:1500-1514`, `scripts/altium/PCB.pas:29898-29961`, `src/eda_agent/layout/read_altium.py:747-761`)
- `app_edited_documents(project_path="",file_path="",acknowledge_lost=False)` → `application.get_edited_documents` → `App_GetEditedDocuments` reads the bridge's `EdRecord` by full path. Returns unsaved `documents`, `lost`, journal path and write-failure count. Entries include session, last command and file ages. Check alongside the editor's dirty flag for manual edits. The wrapper uses the separate `application.acknowledge_lost` verb to clear evidence. The raw read accepts only file/project path filters.
  (`src/eda_agent/tools/application.py:1436-1473`, `scripts/altium/Application.pas:1974-1982`, `scripts/altium/Application.pas:2003-2048`)
- `export.drc_rules.fingerprint(rules)` hashes a sorted subset of rule fields and truncates SHA-256 to 16 hex characters. The selected fields omit the pairwise clearance table.
  For job freshness, hash the normalized geometry, protections and complete supported rules alongside board identity. Recheck before dispatch and after reopen.
  (`src/eda_agent/export/drc_rules.py:25-49`, `scripts/altium/PCB.pas:1403-1411`, `scripts/altium/PCB.pas:29898-29937`)
- **Save.** `app_save_document(file_path="")` → `application.save_document` → `App_SaveDocument`. On the named open document it records modification state, sets modified, calls `DoFileSave`, and checks increased disk file age.
  Returns `file_path,saved,was_modified,reason`. Errors include NO_DOCUMENT and NOT_OPEN. `FileAge` ticks every two seconds. Two rapid saves can yield `saved=false` even if written. An active editor command can also prevent the save. Require the exact path and independently check persistence.
  (`src/eda_agent/tools/application.py:759-787`, `scripts/altium/Application.pas:1286-1338`)
- If a crashed edit left an open transaction blocking `DoFileSave`, the executor can call `app_exit_active_command()` → `application.exit_active_command` → `App_ExitActiveCommand`. It unwinds PCB and schematic server transactions, returns server status and dirty counts before/after, and performs no save. Reconcile the target, then retry the named document's save.
  (`src/eda_agent/tools/application.py:790-808`, `scripts/altium/Application.pas:1326-1338`, `scripts/altium/Application.pas:1538-1580`)
- **Close.** `app_close_document(file_path,discard_changes=False)` → `application.close_document` → `App_CloseDocument`. Its wire parameters are `file_path` and `discard`. It checks the resident document path and refuses modified state by default.
  The discard path clears modified before closing. The handler checks whether the document is still loaded and returns closed/discarded/project_may_hold_edit/file_path. Closing changes editor state.
  (`src/eda_agent/tools/application.py:833-867`, `scripts/altium/Application.pas:333-393`)
- **Reopen.** `bridge.reopen.save_close_reopen(bridge,path,save=True)` calls those save/close verbs, checks the file, invokes fixed `application.run_process` for WorkspaceManager:OpenObject and `application.set_active_document`.
  Pascal entries are `App_RunProcess` and `App_SetActiveDocument`. Returns `ok,file_path,saved,closed,reopened` on success or stage-specific details on handled failures. Both the initial save and OpenObject calls can propagate bridge exceptions.
  After close, `os.path.isfile(path)` checks the Python host's filesystem. Run the helper on Machine B with the validated Altium path. Re-read the native-coordinate snapshot, rules and connectivity under newly resolved identities.
  (`src/eda_agent/bridge/reopen.py:14-48`, `scripts/altium/Application.pas:396-455`, `scripts/altium/Application.pas:1004-1062`, `scripts/altium/Application.pas:2089-2096`)
- **One-board checkpoint candidate.** `pcb_save_copy_as(target_path,source_path="",backup=True)` → `pcb.save_copy_as` → `PCB_SaveCopyAs`. The raw handler reads `board_path,target_path,backup_path`. It refuses an open destination and backs up an existing target when a backup path is supplied.
  The handler points the live document to the copy for one save, restores its filename/modified flag in finally, and reports `source,target,target_existed,written,backup,open_board_path`. Verify the copy by opening/reading it on B, including unsaved baseline copper.
  (`src/eda_agent/tools/pcb.py:6048-6102`, `scripts/altium/PCB.pas:30123-30174`, `scripts/altium/PCB.pas:30176-30227`)
- **Project checkpoint.** `app_checkpoint(label="",save_first=True,project_path="")` can call `project.save` → `Proj_Save`, then `checkpoint.take` uses `application.save_document_copy` → `App_SaveDocumentCopy` for design files.
  It stores a manifest/blob set. A failed preliminary save can still yield a checkpoint. Files can be skipped for size or recorded as unwritten. Require the intended document in the manifest.
  (`src/eda_agent/tools/application.py:953-979`, `src/eda_agent/tools/application.py:995-1032`, `src/eda_agent/checkpoint.py:217-238`, `src/eda_agent/checkpoint.py:434-482`, `scripts/altium/Application.pas:1779-1864`, `scripts/altium/Project.pas:525-575`)
- Both `PCB_SaveCopyAs` and `App_SaveDocumentCopy` test for a changed destination `FileAge` to set `written`. Overwriting a copy within the same two-second tick can report false even if its contents changed. Prefer a fresh checkpoint path and verify its contents before an edit.
  (`scripts/altium/PCB.pas:30192-30215`, `scripts/altium/Application.pas:1841-1869`, `scripts/altium/Application.pas:1326-1332`)
- `app_restore_checkpoint(checkpoint_id,prune_added=False)` uses `checkpoint.put_back`, can close the project without saving and reopen it (`project.close/open` → `Proj_Close/Proj_Open`).
  Reports restored, unchanged, missing_blobs, not_restored and not_in_checkpoint. It compares **on-disk** size/mtime to choose work and can return before closing when nothing differs. Exercise an in-memory-only edit on B before promising recovery.
  (`src/eda_agent/tools/application.py:1041-1083`, `src/eda_agent/checkpoint.py:161-171`, `src/eda_agent/checkpoint.py:498-532`, `src/eda_agent/checkpoint.py:544-566`, `scripts/altium/Project.pas:176-201`, `scripts/altium/Project.pas:577-613`)
- **Undo.** `PcbBeginEdit/PcbEndEdit` bracket PCBServer.PreProcess/PostProcess. Row writes can record object begin/end-modify messages for editor Undo.
  I found no typed round-1 call taking a receipt and undoing that specific operation. The upstream application tool describes checkpoint restore as its rollback path. Verify recovered contents after interruption.
  (`scripts/altium/Main.pas:1311-1326`, `scripts/altium/RowsPcb.pas:1452-1488`, `src/eda_agent/tools/application.py:953-971`, `scripts/altium/Application.pas:2083-2114`)

## Entry points excluded from the routing allowlist

- `tools.route.pcb_autoroute`, `pcb_route_round` and `pcb_autoroute_apply` launch routing jobs or apply their generated tracks/vias, with optional repour.
  Upstream also conditionally permits the native PCB autorouter process family via a user preference. Exclude all of these in agent_only mode.
  (`src/eda_agent/tools/route.py:191-222`, `src/eda_agent/tools/route.py:262-288`, `src/eda_agent/tools/route.py:622-675`, `src/eda_agent/tools/route.py:778-789`, `src/eda_agent/tools/route.py:870-897`, `src/eda_agent/safety.py:77-95`)
- `obj_run_process(process_name,parameters="",launcher=False)` dispatches `generic.run_process` or, with `launcher=True`, `generic.launch_command` → `Gen_LaunchCommand`. These verbs, `application.run_process` and `application.execute_menu` accept broader editor actions.
  The Python `obj_run_process` wrapper refuses RunScript, RunScriptFile and RunScriptText before dispatch. Do not expose arbitrary process, script, menu or raw bridge dispatch to a job. Keep reopen's constant operation private.
  (`src/eda_agent/tools/generic.py:2007-2065`, `src/eda_agent/safety.py:39-74`, `scripts/altium/Generic.pas:6301-6347`, `scripts/altium/Generic.pas:6392-6436`, `scripts/altium/Application.pas:396-455`, `scripts/altium/Application.pas:498-528`, `src/eda_agent/bridge/reopen.py:39-44`)
- Exclude GUI input in `tools.uiauto`, including `app_canvas`, `app_invoke_element`, `app_click_menu`, `app_press_dialog_button` and `app_drive_dialogs`. These registered tools drive Win32/accessibility outside bridge IPC. Input is enabled by default. Set `EDA_AGENT_UI_AUTOMATION=0` on B and retain only the three read-only B11 diagnostics listed above.
  (`src/eda_agent/tools/__init__.py:187`, `src/eda_agent/tools/uiauto.py:3-18`, `src/eda_agent/tools/uiauto.py:88-96`, `src/eda_agent/tools/uiauto.py:388-405`, `src/eda_agent/tools/uiauto.py:495-512`, `src/eda_agent/tools/uiauto.py:695-718`, `src/eda_agent/tools/uiauto.py:1433-1472`, `src/eda_agent/tools/uiauto.py:1606-1674`, `src/eda_agent/ui/windows.py:155-177`)
- Exclude `pcb.unroute` → `PCB_Unroute` (bulk removal, optionally including locked routes), `pcb.gloss` → `PCB_Gloss` (Gloss/Retrace on selected nets), and `pcb.clean_net` → `PCB_CleanNet` (native net cleanup, no script undo). Also exclude `pcb_tidy_tracks`, which calls `layout.route.gloss.gloss` and applies a delete/create geometry map. Its defaults cover every net and signal layer.
  (`src/eda_agent/tools/pcb.py:5034-5054`, `scripts/altium/PCB.pas:35500`, `scripts/altium/PCB.pas:28266-28284`, `scripts/altium/PCB.pas:35395`, `src/eda_agent/tools/pcb.py:1849-1864`, `scripts/altium/PCB.pas:24530-24552`, `scripts/altium/PCB.pas:35373`, `src/eda_agent/tools/pcb.py:6528-6564`, `src/eda_agent/tools/pcb.py:6593-6612`)
- Exclude open-ended object/filter/batch mutations, broad selection deletion, lock and rule changes, arbitrary geometry-map files and project-wide restore from the caller-facing routing contract. A private compiler may use a tightly scoped primitive.
  Generic deletes can match footprint/pour objects. Multi-item modify can partially apply. The map format can also create polygons and change the board outline.
  (`src/eda_agent/tools/generic.py:998-1015`, `src/eda_agent/tools/generic.py:1243-1287`, `src/eda_agent/tools/rows.py:859-886`, `src/eda_agent/tools/pcb.py:6335-6359`, `src/eda_agent/tools/pcb.py:7168-7208`, `src/eda_agent/tools/pcb.py:4014-4062`, `src/eda_agent/tools/pcb.py:11257-11273`, `src/eda_agent/tools/pcb.py:11542-11543`, `src/eda_agent/checkpoint.py:508-564`)

## Compatibility with the current local probe

1. **Call signatures match the pin.** The collector selects the registered `pcb_route_path` function, with valid keywords. Micrometres divided by 25.4 yields the mils the helper formats. The probe's single-layer, integer-µm input deliberately restricts what upstream can represent.
   **Local** `src/eda_ai_agent/native.py:44-55`, `src/eda_ai_agent/native.py:75-106`. Upstream `src/eda_agent/tools/copper_edit.py:25-29`, `src/eda_agent/tools/copper_edit.py:150-162`, `src/eda_agent/layout/copper_edit.py:369-405`, `scripts/altium/Utils.pas:18-25`.
2. **Checkout identity and running host can diverge.** Local checks Git status/HEAD and Python import location. It does not check the compiled script, Altium build, workspace or instance reported by ping. Record and verify those before B mutations.
   **Local** `src/eda_ai_agent/native.py:31-55`. Upstream `src/eda_agent/bridge/altium_bridge.py:1184-1223`, `src/eda_agent/bridge/altium_bridge.py:2399-2415`, `scripts/altium/Application.pas:28-68`.
3. **Freshness covers a different representation from precheck.** The probe hashes renderer output, including display color/visibility and omitting rule state, fills and polygon boundaries. The helper plans from the sectioned layout model. A visibility change can invalidate a token, while a rule-only change can leave it intact.
   Local compares paths around the capture, but the intervening generic response has no document path. Bind the expected document within each request and fingerprint supported rules and geometry together.
   **Local** `src/eda_ai_agent/native.py:57-72`, `src/eda_ai_agent/native.py:122-135`. Upstream `scripts/altium/Generic.pas:20643-20647`, `scripts/altium/Generic.pas:20890-20949`, `src/eda_agent/layout/read_altium.py:623-665`, `scripts/altium/StatusForm.pas:3335-3351`.
4. **Write results describe attempts.** The local placed/failed check uses the correct nested shape. The helper recomputes its plan at apply time, then returns counts without IDs. The local post-capture stores raw data without matching the actual new copper against every authorized segment. Keep APPLIED_UNVERIFIED_NATIVE until readback.
   **Local** `src/eda_ai_agent/native.py:125-149`. Upstream `src/eda_agent/tools/copper_edit.py:51-71`, `src/eda_agent/tools/copper_edit.py:203-224`.
5. **Ownership and exceptions.** Calling the collected function directly supplies no upstream tool-call context of its own. The owner check uses a writes bit derived from that context. Local locks/receipts live under a selectable workspace. Use a document-scoped B lease and recovery record.
   Upstream `AltiumError` derives from Exception. Before SENT, capture/preview errors can escape the local CLI's JSON exception handlers. After SENT the probe records only exception text, losing structured withdrawal/recovery details.
   **Local** `src/eda_ai_agent/native.py:44-55`, `src/eda_ai_agent/native.py:109-153`, `src/eda_ai_agent/cli.py:68-82`. Upstream `src/eda_agent/bridge/altium_bridge.py:846-859`, `src/eda_agent/bridge/altium_bridge.py:2033-2052`, `src/eda_agent/bridge/altium_bridge.py:2112-2117`, `src/eda_agent/bridge/exceptions.py:86-112`, `scripts/altium/StatusForm.pas:3389-3403`.

## Scope gate

SUPPORTED_BY_UPSTREAM indicates an implemented primitive for the operation named. PARTIAL identifies missing guarantees for the proposed routing contract. MISSING applies to the specific requested operation. Each recommendation is for the Machine-B candidate.

| Round-1 operation | Source support | Adapter decision and deciding evidence |
|---|---|---|
| Snapshot | PARTIAL | A04 captures native-coordinate geometry, ownership, locks, drill pairs, differential-pair members/rules and room rules. Refuse ambiguous or unsupported geometry and inconsistent reads. `scripts/altium/PCB.pas:29480-29543`, `scripts/altium/PCB.pas:24586-24611`, `scripts/altium/PCB.pas:19535-19585`, `scripts/altium/PCB.pas:13103-13120`, `scripts/altium/PCB.pas:15223-15255`, `src/eda_agent/layout/read_altium.py:783-801` |
| Rules | PARTIAL | A04 joins scopes, priority and rule values with `pcb.get_drill_pairs`, `pcb.get_diff_pair_rules`, `pcb.get_differential_pairs` and `pcb.get_room_rules`. Refuse unresolved routing layers, widths, via styles or applicable B14 constraints. `scripts/altium/PCB.pas:29697-29705`, `scripts/altium/PCB.pas:29738-29777`, `scripts/altium/PCB.pas:24586-24611`, `scripts/altium/PCB.pas:13103-13120`, `scripts/altium/PCB.pas:19548-19578`, `scripts/altium/PCB.pas:15223-15255` |
| Add track | SUPPORTED_BY_UPSTREAM | Prefer raw `rows.create_rows` on the verified target with integer `coord` lengths. Check per-row live IDs and failed counts, then read back endpoints, width, layer and net. `scripts/altium/RowsCreate.pas:1813-1827`, `scripts/altium/RowsCreate.pas:1893-1950` |
| Add via | SUPPORTED_BY_UPSTREAM | Prefer path-targeted raw `pcb.place_vias` in mils for validated through vias. Check counts, then use `rows_read` in `coord` to identify each new via uniquely and verify net, span, diameter and drill. `scripts/altium/PCB.pas:10758-10785`, `scripts/altium/PCB.pas:10850-10926`, `src/eda_agent/tools/rows.py:506-519`, `scripts/altium/RowsPadVia.pas:41-49`, `scripts/altium/RowsPadVia.pas:2181-2209` |
| Update track/via | PARTIAL | Use guarded row updates for writable fields. For a via position map, pre-verify unique identity, authorized net, span and `locked=false` immediately before apply. Via row span is read-only. The drag helper can move other copper. `scripts/altium/RowsPcb.pas:1396-1450`, `scripts/altium/RowsPadVia.pas:41-49`, `scripts/altium/PCB.pas:31618-31653`, `scripts/altium/PCB.pas:31828-31847`, `src/eda_agent/tools/copper_edit.py:294-325` |
| Delete track/via | PARTIAL | For tracks call raw `rows.delete_rows` with integer `coord` geometry guards, ID, net and lock predicates. For via map deletion pre-verify unique match, authorized net, span and `locked=false`. Verify the exact delta. `src/eda_agent/tools/rows.py:909-917`, `scripts/altium/RowsCreate.pas:1983-2026`, `scripts/altium/PCB.pas:31618-31653`, `scripts/altium/PCB.pas:31828-31847` |
| Replace | PARTIAL | A06 checkpoints and journals before bounded delete/create. Use raw row deletes in `coord` where supported. Before any map apply verify unique existing targets, `locked=false`, authorized net and span. A create can fail after deletion. Reconcile the full delta. `scripts/altium/RowsCreate.pas:1994-2026`, `scripts/altium/PCB.pas:31618-31653`, `scripts/altium/PCB.pas:31755-31774`, `scripts/altium/PCB.pas:32355-32390`, `scripts/altium/PCB.pas:32539-32558` |
| Run native DRC | SUPPORTED_BY_UPSTREAM | Use batch mode. Supply the approved `pcb_drc_rules` baseline for enriched results, or evaluate raw `pcb.run_drc` and its fresh HTML report against approved rules. A10 checks coverage, waivers, limits and violation changes. `src/eda_agent/tools/pcb.py:3954-3993`, `scripts/altium/PCB.pas:3216-3248`, `src/eda_agent/export/drc_rules.py:237-266`, `src/eda_agent/export/drc_rules.py:314-367` |
| Verify connectivity | PARTIAL | Reanalysis can skip a newly broken net with no existing ratsnest line. B08 compares affected pad pairs using uniquely seeded, complete `pcb_connected_copper` walks and an independent layer-aware graph. Restrict unsupported spans. `scripts/altium/PCB.pas:13728-13749`, `scripts/altium/PCB.pas:14753-14766`, `scripts/altium/PCB.pas:14839-14890`, `scripts/altium/Library.pas:19464-19467` |
| Save one document | SUPPORTED_BY_UPSTREAM | Check the named document and `application.get_edited_documents`. Use `application.exit_active_command` for an abandoned transaction. Account for the two-second `FileAge` tick and verify persisted geometry on reload. `scripts/altium/Application.pas:1310-1338`, `scripts/altium/Application.pas:1538-1580`, `scripts/altium/Application.pas:2003-2048` |
| Close/reopen | SUPPORTED_BY_UPSTREAM | Run on B with a locally visible path. Handle save/OpenObject exceptions and stage failures, check the dirty/lost journal and board/project identity, then rebuild live object mappings. `src/eda_agent/bridge/reopen.py:19-48`, `scripts/altium/Application.pas:2003-2048`, `src/eda_agent/geometry_map.py:3-15` |
| Undo by operation ID | MISSING | Undo recording, transaction unwind and the document edit journal provide no receipt-addressed rollback. Recover unsettled writes from a verified checkpoint. `scripts/altium/RowsPcb.pas:1452-1488`, `scripts/altium/Application.pas:1538-1580`, `scripts/altium/Application.pas:1974-1982`, `src/eda_agent/tools/application.py:953-971` |
| Checkpoint and restore | PARTIAL | Verify the copy's unsaved baseline copper at a fresh path. Both copy handlers compare `FileAge` at two-second resolution. Project restore can skip disk-unchanged files. Verify recovery before enabling replacement. `scripts/altium/PCB.pas:30192-30227`, `scripts/altium/Application.pas:1841-1869`, `scripts/altium/Application.pas:1326-1332`, `src/eda_agent/checkpoint.py:498-521` |

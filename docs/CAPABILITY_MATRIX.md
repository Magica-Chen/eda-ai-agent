# Capability and evidence matrix

Last implementation baseline: 0.1.0a1. This file distinguishes runnable code,
contract tests and real editor qualification. Check the generated validation
report for the actual test count; do not infer native qualification from it.

| Capability | Implemented | Tested here | Actual Altium |
|---|---|---|---|
| CLI JSON input/output and failure codes | Yes | Subprocess and service tests | Not applicable to editor semantics |
| Snapshot of a fixture board | Yes | Yes | Not a native snapshot |
| Local A*/Dijkstra route proposal | Yes, bounded subset | Yes | Not qualified |
| Yen alternatives / Prim topology | Generic graph helpers | Yes | Not integrated native routing |
| Trace width/clearance/edge capsule checks | Restricted geometry | Yes | Not Altium DRC |
| Through vias in local search | Fixture model | Yes | Native probe does not add vias |
| Same-net scoped replacement | Fixture model | Yes | Native replacement not implemented |
| Locked/protected object refusal | Fixture model | Yes | Complete native protection not implemented |
| Existing pad connectivity preservation | Fixture model | Yes | Native normalization needed |
| Atomic patch + idempotent receipt | Fixture store | Yes | Native transaction not implemented |
| Checkpoint and restore | Fixture store | Yes | Not native Undo or native file recovery |
| Decision/event log | Yes | Yes | Native receipts available but unqualified |
| Fixture replay bundle | Yes | Yes | Not a native job-bundle executor |
| Built-in legacy MCP stdio | Yes, 2025-11-25 subset | Handshake/tool subprocess tests | No actual AI-host integration tested |
| Official MCP SDK v2 wrapper | Code included | NOT_RUN; dependency unavailable | NOT_RUN |
| Upstream bridge pin/document guards | Experimental adapter | Fake-port contract tests | NOT_RUN |
| Raw Altium geometry capture | Experimental adapter | Contract only | NOT_RUN |
| Native explicit-waypoint preview/addition | Experimental adapter | Fake-port contract only | NOT_RUN |
| Native DRC, save/reopen and full recovery | Planned integration | NOT_RUN | NOT_RUN |
| Rich rule extraction and native snapshot normalization | Planned | Not implemented | NOT_RUN |
| Schematic, library, placement, pours, manufacturing output | Product backlog | Not implemented | NOT_RUN |
| Whole-board autorouting / optional one-shot seed | Intentionally absent | Policy refusal tested | Disabled |
| PCBWorld/KiCad engine or pretrained policies | Not a dependency | Not applicable | Not used |

## Geometry limitations

The fixture schema supports rectangular outlines/keepouts, round pads, straight
tracks, circular through-via copper and a uniform clearance/width subset. Search
terminals must align to the selected grid. Coordinates are integer micrometres,
not a claim of lossless native precision. Native arcs, unusual pad shapes,
polygons, plane fills, blind/buried vias, differential rules, impedance and length
matching cannot be silently projected into this model.

The geometric connectivity model regards touching same-net copper on a shared
layer as connected and supported vias/pads as joining their declared layers. It
does not model thermal reliefs, plane splits or fabrication processes. It is not
a native electrical-signoff checker.

## Known gaps that are intentional release blockers

- No automatic conversion from a raw native capture to the fixture board model.
- No complete native rule coverage/precedence translation.
- No native transaction guaranteeing rollback across a partial write.
- No proof that native Undo, save/reopen or DRC work on the user's version.
- No native write access from the shipped MCP tools.
- No authenticated live A-to-B relay yet.
- No trained model or automatically selected electrical topology.
- No performance qualification on large real boards.

A successful fixture demo is useful engineering evidence, but is not evidence
that the full product plan is completed or that a native board is ready to build.

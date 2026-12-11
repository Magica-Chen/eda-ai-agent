# Bounded local routing

`route.propose` connects two named pad entries in one authorized rectangle. The task supplies the grid spacing and copper dimensions in board units, permitted track layers, drill spans and via count. Existing copper stays on the board unless the task authorizes deletion of its ID and the object passes the edit guards.

## Graph and costs

A state records XY, layer, incoming direction, vias used and whether the arrival was by via. The search starts on each authorized source-pad layer with direction −1. A track advances one grid step in one of eight directions. A via changes layer within an authorized span, consumes one via and preserves the incoming track direction. A same-layer track cannot reverse over the preceding track. After a via, the new layer permits either direction. When the first bore can constrain a second transition, the state also retains its XY. This prevents a cheaper arrival from discarding a legal drilling history. The goal is the exact target entry on an authorized copper layer.

| Transition | Integer cost |
|---|---:|
| Axial grid step | 1000 |
| Diagonal grid step | 1414 |
| Change of track direction after the first track step | Task `bend_cost`, default 200 |
| Authorized via transition | Task `via_cost`, default 12000 |

Bend and via costs accept zero or a positive integer. A bend adds to the step cost. Patch evidence records all four prices under `cost_model` and the total under `search_cost`. These costs are per grid step, independent of board units. For physical length, add `length.axial + √2 × length.diagonal` and the square root of each entry in `length.access_squared`.

For target offsets `dx, dy` measured in grid steps, A* uses `1000 × |dx − dy| + 1414 × min(dx,dy)`, with both offsets absolute. This is the shortest cost on the obstacle-free eight-neighbour plane. One diagonal costs between one and two axial moves. Removing obstacles, bends, layers and via costs can only reduce the shortest cost. The triangle inequality bounds the heuristic change across each planar step by its cost, and a via leaves planar distance unchanged. A* adds one via cost when the current layer has no target landing. Only a layer transition can remove this lower bound. This gives an admissible, consistent heuristic. Dijkstra uses zero. For off-grid access, evaluate the same metric on the exact offsets divided by grid pitch. Round the edge cost up and the heuristic down to integer cost units. The triangle inequality still holds. Popping the goal gives the minimum cost for this graph.

Both searches order the heap by `(f, g, state)`, where `g` is accumulated cost and `f = g + heuristic`. Equal-cost arrivals keep the first parent. The eight grid directions have fixed IDs. Both searches assign the remaining access directions in sorted order of their reduced integer vectors before expanding any state. Oracle boards use fixed seeds for replay.

## Terminal access

The pad centre is the default entry. Supply `pad_entries.source` or `pad_entries.target` in integer board coordinates for a displaced land or drilled terminal. The point must lie on certified metal on the selected layer and outside its bore. At an off-grid terminal the search tries the eight nearest grid centres, ordered by squared distance and XY. Each access track keeps its exact endpoints and width and goes through the ordinary clearance, edge, corridor and overlap checks. Any-angle terminal tracks permit access along a rotated pad axis when the endpoints represent it. The patch lists their IDs in `evidence.access_tracks` and keeps them separate from merged grid tracks.

Each branch remembers its source access when a grid track on the same layer could retrace it. The state also records target approaches that share positive length with the source access or a grid step already taken on their layer. These restrictions persist across via transitions. Branches with different legal terminal approaches can reach the same grid point and continue independently.

## Transition checks

The shared geometry kernel compares squared distances using integers and fractions. The closest point on a segment is either an endpoint or an interior projection whose squared distance is the squared cross product divided by the squared segment length. Segment intersections have zero distance. For disjoint segments the minimum occurs at an endpoint. Rectangle checks include the interior and all four edges.

Track, round-pad and via radii retain half a board unit for odd diameters. Clearance equal to the required separation passes. Same-net copper that touches on a shared layer is connected. The complete track capsule must fit inside the corridor and board-edge margin. Same-net tracks cannot be stacked along a positive common length. Through vias must clear obstacles on every traversed layer. A forbidden transition never enters the queue.

Before emitting a candidate, the solver checks all assembled tracks for positive-length overlap on a shared layer. `SELF_OVERLAPPING_CANDIDATE` identifies both track IDs, the layer, the endpoints of the overlap and the search cost. It describes the rejected candidate. Other routes may exist.

The service independently inspects the reconstructed patch, including merged copper, changed-object scope and pad-pair connectivity. Routing, inspection, fixture verification and native delta readback share the shape predicates.

| Shape | Collision and contact treatment |
|---|---|
| Straight tracks, round or oval pads, rectangles, rounded rectangles, octagons | Exact for cardinal orientations. A rounded rectangle is its reduced rectangle plus a disk. Its corner radius is the specified percentage of half the shorter side. Octagon corners are chamfered by one quarter of the shorter side. |
| Rotated pads and fills | Rotate each local vertex and copper offset about the pad origin or fill midpoint. At non-cardinal angles, rational Taylor coefficients bounded to one part in a trillion per coordinate give an outward radial allowance proportional to local size and offset. An inscribed, scaled copy certifies contact. Exact grid or terminal coordinates retain their original precision. |
| Pad stacks, plated pads, holes | Resolve lands per layer and reserve the round, square or slotted bore on every pierced layer. A non-cardinal square or slot uses the same outward rotation allowance. Removed lands supply no contact witness. A plated land permits same-net attachment when contact with the remaining annulus can be proved. Inner witness disks and points lie outside the bore. Without enough evidence for contact, verification refuses the object pair. |
| Through, blind and buried vias | Use the drill and the actual annulus diameter on each layer of the ordered span. Check a global hole-to-hole spacing rule across shared drilled layers, including between two proposed bores. Native creation remains limited to qualified full-stack geometry. |
| Copper arcs | Split the counter-clockwise sweep at 15-degree boundaries and enclose each monotone subarc in its rational XY bounding rectangle expanded by half the width. Contact witnesses use sample disks and chord tubes reduced by the maximum sagitta and rotation error. |
| Regions, poured copper, explicit custom contours and polygon keepouts | Exact for simple line contours with disjoint internal holes. Explicit fixture copper contours use absolute board coordinates. A native polygon placement boundary can reserve space on a foreign net. Observed pour children supply actual copper. An unknown same-net pour blocks topology claims. |
| Polygonal board and cutouts | Check the expanded copper against the complement of the allowed area. For arcs with verified cardinal endpoints, rational points on the circle give inscribed chords and consecutive tangents give a circumscribed polygon. Use the inner bound for the board and the outer bound for cutouts. For other contour arcs, exclude the entire uncertain box around the chord and circle from usable board area, or add that box to an obstacle. |
| Missing geometry or rule authority | Custom pads without contours, uncertain plane connections, unavailable restrictions, invalid ring topology and native true-arc regions lacking centres can produce explicit refusals. Native bounding boxes alone cannot certify electrical contact. |

Equality passes against the represented clearance envelope. Conservative envelopes can reject physically legal routes. A potential same-net contact in the band between the inner and outer shapes returns `UNSUPPORTED_GEOMETRY` unless connectivity is already established.

## Spatial index and timing

Each search builds one uniform-grid index per layer over the projected copper, drill and keepout bounds. A cell is four routing pitches wide. Queries expand by the applicable clearance and send surviving candidates to the exact predicates. A box spanning more than 256 cells uses a per-layer spill list. Large queries scan the layer. Independent inspection rebuilds its index from the resulting board.

On the Intel Core Ultra 7 265K in MVGP12, five runs of the 50 mm fixture with 2,000 foreign tracks took 0.087–0.092 s for A* proposal and 0.149–0.155 s for independent inspection. The 0.5 mm grid has a clear central lane and requires 100 expansions. Moving one track across the direct path required a detour and 852 expansions. Five detour proposals took 0.109–0.120 s, with 0.147–0.149 s for inspection. The regression also compares indexed blocker IDs against a full scan on randomized shapes and layers. [Benchmark fixture](../tests/test_rich_geometry.py)

## Budgets and failure evidence

| Argument | Default | Maximum | Accounting |
|---|---:|---:|---|
| `max_expansions` | 50000 | 200000 | Live non-goal states expanded. Popping the goal is free. |
| `max_open_set` | 100000 | 400000 | Heap entries, including superseded entries until popped. Checked before each insertion. |
| `max_corridor_cells` | 250000 | 1000000 | Grid centres in the closed rectangle times authorized track layers, before clearance filtering or search. |

All limits are positive integers. `SEARCH_BUDGET_EXHAUSTED` identifies the first exhausted budget in `error.details.budget_status`. `NO_PATH_IN_SEARCH_GRAPH` reports `graph_exhausted` when the queue empties. Either result is **not a proof of unroutability**.

- `limits`, `expanded`, `peak_open_set` and `corridor_cells` show the scope and actual resource use.
- `expanded_bounds` gives the minimum and maximum XY visited by expanded states in board units. It is null before the first expansion.
- `blockers` lists ID/count pairs by descending count, then ID. Counts describe rejected transitions and may include repeated approaches to one object. The labels `board_edge` and `corridor` identify boundary rejections.
- `cheapest_frontier` gives the cheapest discovered pending entry by heap order, including the entry interrupted by a limit. It contains the coordinates, layer, heading, via count and any prior bore in `state`, alongside `arrived_by_via`, `g`, `f` and the remaining planar octile cost to the target. An empty frontier is null. `closest_reached_cost` gives the smallest remaining planar cost among admitted states, including expanded ones, or null before seeding.
- Use `suggested_actions` with the evidence. For a cell cap, narrow the corridor or use a coarser grid with clear terminal access. When repeated attempts hit a corridor edge or the same blocker, review a wider corridor, another layer or a permitted through via. Deletion requires an explicit same-net object ID and edit authority.

## Graph helpers

Yen enumerates loopless paths on a supplied graph with nonnegative integer edge weights. Prim selects Euclidean MST edges using squared integer distances and reports their lengths separately. A09 uses Prim for labelled plan suggestions. Integrated Yen alternatives remain deferred. Realizing a Yen path would require a channel graph and an A* waypoint interface that carries heading and remaining vias across channel boundaries, followed by inspection of each assembled patch.

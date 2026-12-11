# Bounded local routing

`route.propose` connects two named, grid-aligned pad centres in one authorized rectangle. The task supplies the grid spacing and copper dimensions in board units, permitted track layers, through-via span and via count. Existing copper stays on the board unless the task authorizes deletion of its ID and the object passes the edit guards.

## Graph and costs

A state is `(x, y, layer, incoming_direction, vias_used)`. The search starts on each authorized source-pad layer with direction −1. A track advances one grid step in one of eight directions. A via changes layer at the current XY, consumes one via and preserves the incoming track direction. The goal is the target centre on any authorized target-pad layer.

| Transition | Integer cost |
|---|---:|
| Axial grid step | 1000 |
| Diagonal grid step | 1414 |
| Change of track direction after the first track step | Task `bend_cost`, default 200 |
| Through-via transition | Task `via_cost`, default 12000 |

Bend and via costs accept zero or a positive integer. A bend adds to the step cost. Patch evidence records all four prices under `cost_model` and the total under `search_cost`. These costs are per grid step, independent of board units. Physical length in board units is `length.axial + √2 × length.diagonal`.

For target offsets `dx, dy` measured in grid steps, A* uses `1000 × |dx − dy| + 1414 × min(dx,dy)`, with both offsets absolute. This is the shortest cost on the obstacle-free eight-neighbour plane. One diagonal costs between one and two axial moves. Removing obstacles, bends, layers and via costs can only reduce the shortest cost. The triangle inequality bounds the heuristic change across each planar step by its cost, and a via leaves the heuristic unchanged. This gives an admissible, consistent heuristic. Dijkstra uses zero. Popping the goal gives the minimum cost for this graph.

Both searches order the heap by `(f, g, state)`, where `g` is accumulated cost and `f = g + heuristic`. Equal-cost arrivals keep the first parent. Explicit direction ordering and sorted layer choices give repeatable candidates and evidence without a random seed or timer. Oracle boards use fixed seeds for replay.

## Transition checks

The shared geometry kernel compares squared distances using integers and fractions. The closest point on a segment is either an endpoint or an interior projection whose squared distance is the squared cross product divided by the squared segment length. Segment intersections have zero distance. For disjoint segments the minimum occurs at an endpoint. Rectangle checks include the interior and all four edges.

Track, round-pad and via radii retain half a board unit for odd diameters. Clearance equal to the required separation passes. Same-net copper that touches on a shared layer is connected. The complete track capsule must fit inside the corridor and board-edge margin. Same-net tracks cannot be stacked along a positive common length. Through vias must clear obstacles on every traversed layer. A forbidden transition never enters the queue.

The service independently inspects the reconstructed patch, checking merged copper, changed-object scope and pad-pair connectivity before returning a candidate. The native edit adapter also uses the kernel for supported primitives and its certified chord projection. Non-cardinal native arc endpoints come from a trigonometric projection. Arc routing and native DRC are outside the local search.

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
- `cheapest_frontier` gives the cheapest discovered pending entry by heap order, including the entry interrupted by a limit. It contains the state, `g`, `f` and the remaining planar octile cost to the target. An empty frontier is null. `closest_reached_cost` gives the smallest remaining planar cost among admitted states, including expanded ones, or null before seeding.
- Use `suggested_actions` with the evidence. For a cell cap, narrow the corridor or use a coarser grid that still reaches both centres. When repeated attempts hit a corridor edge or the same blocker, review a wider corridor, another layer or a permitted through via. Deletion requires an explicit same-net object ID and edit authority.

## Graph helpers

Yen enumerates loopless paths on a supplied graph with nonnegative integer edge weights. Prim selects Euclidean MST edges using squared integer distances and reports their lengths separately. Integrated alternatives are deferred to A09. Realizing a Yen path would require a channel graph and an A* waypoint interface that carries heading and remaining vias across channel boundaries, followed by inspection of each assembled patch.

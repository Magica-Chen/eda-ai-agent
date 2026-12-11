# Algorithm helpers

A*/Dijkstra are integrated into bounded pad-to-pad candidate generation. They
account for incoming direction, layer and via budget. Geometry checks operate on
finite-width segments, not only occupied grid points. A path is optimal only in
the represented graph under its cost/heuristic assumptions, not over all possible
PCB designs.

Yen K-shortest simple paths and Prim MST are generic tested helpers. They do not
provide a board-wide routing engine. Treat their output as alternatives/topology
proposals. A required chain, pair or sense topology takes precedence over a
shorter arbitrary tree.

Do not silently enable whole-board negotiation, automated rip-up or shove.
Use `route.repair_propose` for a failed plan connection with an operator-granted local scope. The fixture stages the requested deletions, routes the target and restores broken neighbour pairs before inspection.

Use A* first for ordinary local tasks. Use Dijkstra as a small-case oracle or to
inspect heuristic behavior. Stop before very fine grids or excessive search
budgets make tool execution unresponsive. Changing a corridor, layer or via
allowance is a design decision that must remain within operator authority.

A grid step costs 1000 axially or 1414 diagonally. The task can set nonnegative
integer bend and via costs. Read the applied rates in `evidence.cost_model`.
Use the same task and budgets when comparing algorithms.

For `SEARCH_BUDGET_EXHAUSTED`, compare the reported limits with expansions,
peak heap size and layered corridor-cell count. A narrower corridor or a
coarser grid can fit a cell cap. Check that each pad has a clear access segment to the new grid.
For `NO_PATH_IN_SEARCH_GRAPH`, review the expanded bounds and recurring
blocker IDs. The cheapest pending state includes its estimated remaining
planar cost, and an empty queue reports a null frontier. Consider a wider
corridor, another authorized layer or a through via. Scope any proposed
deletion to named, editable same-net copper. A refusal is not a proof of
unroutability.

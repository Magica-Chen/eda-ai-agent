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
Bounded rip-up/reroute is a planned feature; the current runtime can replace an
explicitly authorized set of same-net fixture tracks through a new proposal.

Use A* first for ordinary local tasks. Use Dijkstra as a small-case oracle or to
inspect heuristic behavior. Stop before very fine grids or excessive search
budgets make tool execution unresponsive. Changing a corridor, layer or via
allowance is a design decision that must remain within operator authority.

# Workflow and evidence contracts

The host AI chooses tasks and interprets results. The runtime validates geometry,
policy and state. A fixture result is never a native editor result.

## Task

Use schema `eda-ai-agent.task.v1` with mode agent_only, task_id, net, source/target
pad IDs, allowed_layers, width_um, grid_um, max_vias, corridor, allow_delete_ids,
and decision_summary. Include constraint_sources for traceability. If max_vias
is nonzero, provide via_diameter_um and via_drill_um and allow all layers traversed
by the supported through via.

The alpha uses integer micrometres, y-up, rectangular outlines/keepouts, round
pads/vias and straight tracks. Source/target centers must align to the grid.
Unsupported constraints are refused. Do not erase missing geometry or constraints
to get a snapshot accepted.

## Candidate patch

A proposal includes a board identity and base fingerprint, operation ID, task,
additions, deletions and evidence. Preview before mutation. The runtime rechecks
on apply, so a previously valid preview does not authorize stale edits.

Do not fabricate a new base fingerprint to bypass a stale refusal. Re-read and
replan. Do not allow arbitrary deletions on another net. Explicit same-net
replacement must also preserve previously connected pads and protected copper.

## Verification

The fixture checker handles only its declared geometry and connectivity subset.
Native DRC, signal integrity, fabrication suitability and persistence in Altium
remain unverified. Report those limits even after a visually plausible route.

The target product will additionally compare native DRC baseline/delta, rule
coverage, protected geometry and save/reopen state. Do not assume those planned
features are implemented because they appear in the roadmap.

## Failure decisions

SEARCH_BUDGET_EXHAUSTED: reconsider corridor/grid/layers within approved bounds.
NO_PATH_IN_SEARCH_GRAPH: do not claim physical impossibility.
STALE_SNAPSHOT: capture fresh observations and replan.
UNSUPPORTED_CONSTRAINT: stop or ask for an explicitly supported task scope.
CONNECTIVITY_REGRESSION: reject candidate; preserve prior connectivity.
RECOVERY_REQUIRED / IN_DOUBT: stop writes and reconcile native state.

A decision summary explains the intended action and evidence; it is not a request
for private internal reasoning. Ask for expanded authority only when the next
useful operation exceeds the existing scope.

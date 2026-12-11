# Workflow and evidence contracts

The host AI chooses tasks and interprets results. The runtime validates geometry,
policy and state. A fixture result is never a native editor result.

## Task

Use `eda-ai-agent.task.v2` with the board's unit descriptor, task ID, net, pad IDs, route layers, via spans, width, grid, corridor, budgets, deletion IDs and decision summary. For authorized vias, provide diameter and drill. The through span includes intermediate layers even when new tracks may use only its outer layers.

Keep the complete v2 geometry and rule set in the snapshot. The solver checks the supported shapes and returns IDs for geometry it cannot model in scope. Native integer coordinates and integer micrometres are distinct units. Source and target centers must align to the selected grid for search.

## Candidate patch

A proposal binds board and constraint fingerprints, deterministic operation ID, task, guarded mutations, budget, expected pad-pair delta and evidence. Preview before mutation. The runtime rechecks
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

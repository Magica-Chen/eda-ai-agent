# Two-machine execution

Machine A owns source development, host AI, CLI/MCP orchestration and offline
contracts. Machine B owns the real Altium session, pinned upstream bridge and
thin execution host. Machine B does not need a model or coding-agent installation.

## Stage A

Develop reads and writes together. Test against synthetic snapshots, the shared
application service, CLI/MCP and error-injection cases. Package the entire release
candidate and native validation cases. Passing offline tests does not qualify
native APIs. Read the main repository's implementation backlog for unfinished
features in the alpha.

## Stage B

Install the candidate and pinned bridge; use a saved disposable test board.
Capture real data, preview a bounded operation, obtain operator approval, write,
read back, run native checks, save/reopen and exercise recovery. Transfer actual
reports to A for fixes. Repeat affected tests after patches.

## Offline versus interactive

Offline: B captures -> A plans -> B executes -> A reviews feedback. The B executor
must stop on unexpected results; it cannot improvise new AI decisions without A.
Fixture replay bundles demonstrate integrity and idempotency but are not native
execution bundles.

An authenticated live relay is planned, not present. Never assume SSH or remote
MCP is available, and never expose the upstream bridge unauthenticated. Keep its
file IPC local to B.

Use GitHub for source/releases, not private board payloads by default. Keep
credentials, proprietary layouts and unsanitized native logs out of public issues.

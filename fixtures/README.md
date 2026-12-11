# Synthetic qualification fixtures

`adversarial.json` defines the expected outcomes and shared solver budgets.
Geometry cases apply listed changes to the repository's synthetic example board
and task. Native cases start with the pinned-wire contract fake. The fault plan
acts on an actual Machine B journal in a temporary directory. No customer
board, saved editor session or external router is required.

Run `python scripts/benchmark.py --json-out benchmark.json --markdown-out benchmark.md`.
Both algorithms receive the same inputs and limits. Wire length is the Euclidean
length of the proposed segments in the identified board units. Edit churn counts
proposed additions, updates and deletions. Failed runs retain available search
and proposal measurements. A missing measurement appears as null. The hash
covers the deterministic proposal and measured outcome. Unsupported tasks have
their own count. Performance measurements are descriptive.

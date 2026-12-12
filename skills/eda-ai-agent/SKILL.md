---
name: eda-ai-agent
description: Use the Altium-only CLI or MCP to inspect a planning workspace, propose and check bounded signal routes, apply fixture edits, and exchange native jobs with the Machine B operator through the eda-ai-agent CLI or MCP service.
---

# eda-ai-agent

Read `eda_capabilities` and the current snapshot. Record the design intent and select one eligible connection. Use the exact board units, layer IDs, constraints and fingerprints. Keep `agent_only` as the routing mode.

1. Inspect the connection plan, reservations and remaining budget. Obtain explicit scope for replacements or repairs.
2. Propose a candidate within the requested corridor. Preview it before applying. On a refusal, use the error code, affected objects and source revision to decide whether to revise the task.
3. For a fixture, apply the checked patch and verify the resulting snapshot. Report the receipt, connectivity delta, protected geometry and checks that remain `UNKNOWN` or `NOT_RUN`.
4. For native work, export a bounded job from the issuing workspace. The Machine B operator executes it locally on the acknowledged board. Replay or import the returned evidence on A.
5. Reconcile a pending operation before another write. Keep the original journal, checkpoint and operation ID. A stale lease or partial physical edit requires an operator decision.

## References and runtime

- [Command flags and MCP names](references/commands.md)
- [Task and verification workflow](references/workflow.md)
- [Local solver scope](references/algorithms.md)
- [Two-machine exchange](references/two-machine.md)

Use the separately installed runtime. In the release source, `docs/OPERATOR_GUIDE.md` lists commands, refusals and recovery paths. `docs/JOB_BUNDLES.md` and `docs/MACHINE_B_VALIDATION.md` describe transfer and native qualification. The Skill's `assets/` directory contains synthetic examples.

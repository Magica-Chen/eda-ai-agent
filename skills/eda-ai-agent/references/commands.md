# Command reference

## Machine A CLI and MCP

Run the CLI with the workspace selected by the operator. File flags read JSON locally. MCP tools take inline arguments. Each CLI command also accepts the same arguments in a JSON object with `--args`. Configure native session and capture with `--upstream-checkout` and `--board-path` at launch. Machine A refuses native writes and recovery commands with `NATIVE_EXECUTOR_REQUIRED`. The table shows the Machine A flags and MCP tool names.

| CLI invocation | MCP tool | State |
|---|---|---|
| `capabilities` | `eda_capabilities` | implemented |
| `init --board FILE` | `eda_init` | implemented |
| `upgrade --input FILE [--board FILE] [--out FILE]` | `eda_upgrade` | implemented |
| `snapshot` | `eda_snapshot` | implemented |
| `decision --summary SUMMARY [--task-id TASK_ID]` | `eda_decision_record` | implemented |
| `route propose [--plan-id PLAN_ID] [--connection-id CONNECTION_ID] [--authorization-id AUTHORIZATION_ID] --task FILE [--algorithm ALGORITHM] [--max-expansions MAX_EXPANSIONS] [--max-open-set MAX_OPEN_SET] [--max-corridor-cells MAX_CORRIDOR_CELLS] [--out FILE]` | `eda_route_propose` | partial |
| `plan create --plan FILE` | `eda_plan_create` | implemented |
| `plan status --plan-id PLAN_ID` | `eda_plan_status` | implemented |
| `plan next --plan-id PLAN_ID` | `eda_plan_next` | implemented |
| `plan reserve --plan-id PLAN_ID --reservation FILE` | `eda_plan_reserve` | implemented |
| `plan release --plan-id PLAN_ID --reservation-id RESERVATION_ID` | `eda_plan_release` | implemented |
| `plan authorize --plan-id PLAN_ID --authorization FILE` | `eda_plan_authorize` | implemented |
| `plan record [--capture FILE] [--verification-id VERIFICATION_ID] --plan-id PLAN_ID --connection-id CONNECTION_ID [--operation-id OPERATION_ID] [--attempt-key ATTEMPT_KEY] [--skip-reason SKIP_REASON]` | `eda_plan_record` | implemented |
| `route repair_propose --plan-id PLAN_ID --connection-id CONNECTION_ID --authorization-id AUTHORIZATION_ID --task FILE [--object-ids FILE] [--out FILE]` | `eda_route_repair_propose` | partial |
| `route preview --patch FILE` | `eda_patch_preview` | implemented |
| `route apply --patch FILE` | `eda_patch_apply` | partial |
| `verify` | `eda_verify` | partial |
| `checkpoint create` | `eda_checkpoint_create` | implemented |
| `checkpoint restore --id CHECKPOINT_ID --expect EXPECTED_FINGERPRINT` | `eda_checkpoint_restore` | implemented |
| `history` | `eda_history` | implemented |
| `bundle native_export --job-id JOB_ID --capture FILE --patch FILE [--durability DURABILITY] [--connection-id CONNECTION_ID] [--out FILE]` | `eda_bundle_native_export` | partial |
| `bundle evidence_import --evidence FILE` | `eda_bundle_evidence_import` | partial |
| `bundle evidence_replay --evidence FILE` | `eda_bundle_evidence_replay` | implemented |
| `bundle export --patch FILE [--out FILE]` | `eda_bundle_export` | implemented |
| `bundle run --file FILE` | `eda_bundle_run` | implemented |
| `native session [--out FILE]` | `eda_native_session` | partial |
| `native capture [--out FILE]` | `eda_native_capture` | partial |
| `native preview --request FILE` | `eda_native_preview` | partial |
| `native apply --request FILE` | `eda_native_apply` | planned |
| `native drc --operation-id OPERATION_ID --ack-board ACK_BOARD` | `eda_native_drc` | partial |
| `native verify --operation-id OPERATION_ID --patch-operation-id PATCH_OPERATION_ID --ack-board ACK_BOARD` | `eda_native_verify` | partial |
| `edit native_compile --patch FILE --capture FILE [--out FILE]` | `eda_edit_native_compile` | partial |
| `edit native_patch --patch FILE --capture FILE` | `eda_edit_native_patch` | partial |
| `native reconcile --operation-id OPERATION_ID` | `eda_native_reconcile` | partial |
| `native restore --operation-id OPERATION_ID --ack-board ACK_BOARD` | `eda_native_restore` | partial |
| `native resolve --operation-id OPERATION_ID --ack-board ACK_BOARD --reason REASON` | `eda_native_resolve` | partial |
| `native save --operation-id OPERATION_ID --ack-board ACK_BOARD` | `eda_native_save` | partial |
| `native reopen --operation-id OPERATION_ID --ack-board ACK_BOARD` | `eda_native_reopen` | partial |

## Machine B operator commands

Prepend `python -m eda_ai_agent.machine_b --upstream-checkout CHECKOUT --board-path BOARD --state-dir STATE` to each command below. Use the same absolute state directory for every workspace. Supply the exact board path for acknowledgement. Recovery takes the journaled operation ID as a positional argument. Save and reopen each take a fresh ID.

```text
native patch --patch PATCH --capture CAPTURE --ack-board BOARD
native reconcile OPERATION_ID
native restore OPERATION_ID --ack-board BOARD
native resolve OPERATION_ID --ack-board BOARD --reason REASON
native save OPERATION_ID --ack-board BOARD
native reopen OPERATION_ID --ack-board BOARD
native drc OPERATION_ID --ack-board BOARD
native verify OPERATION_ID --patch-operation-id PATCH_OPERATION_ID --ack-board BOARD
```

Add `--durable` to `native patch` for verified save and reopen. See [native verification](../../../docs/NATIVE_VERIFICATION.md).

After inspecting a stale lease, the operator can pass `--break-lease --reason REASON`. Restore of a production board requires `--production-override`. See the [Machine B recovery procedure](../../../docs/NATIVE_RECOVERY.md).

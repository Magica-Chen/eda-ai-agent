# Command reference

Run the CLI with the workspace selected by the operator. File flags read JSON locally. MCP tools take inline arguments. Each CLI command also accepts the same arguments in a JSON object with `--args`. Configure native session and capture with `--upstream-checkout` and `--board-path` at launch. Planned native commands return `NATIVE_EXECUTOR_REQUIRED`.

| CLI invocation | MCP tool | State |
|---|---|---|
| `capabilities` | `eda_capabilities` | implemented |
| `init --board FILE` | `eda_init` | implemented |
| `upgrade --input FILE [--board FILE] [--out FILE]` | `eda_upgrade` | implemented |
| `snapshot` | `eda_snapshot` | implemented |
| `decision --summary SUMMARY [--task-id TASK_ID]` | `eda_decision_record` | implemented |
| `route propose --task FILE [--algorithm ALGORITHM] [--max-expansions MAX_EXPANSIONS] [--out FILE]` | `eda_route_propose` | partial |
| `route preview --patch FILE` | `eda_patch_preview` | implemented |
| `route apply --patch FILE` | `eda_patch_apply` | partial |
| `verify` | `eda_verify` | partial |
| `checkpoint create` | `eda_checkpoint_create` | implemented |
| `checkpoint restore --id CHECKPOINT_ID --expect EXPECTED_FINGERPRINT` | `eda_checkpoint_restore` | implemented |
| `history` | `eda_history` | implemented |
| `bundle export --patch FILE [--out FILE]` | `eda_bundle_export` | implemented |
| `bundle run --file FILE` | `eda_bundle_run` | implemented |
| `native session [--out FILE]` | `eda_native_session` | partial |
| `native capture [--out FILE]` | `eda_native_capture` | partial |
| `native preview --request FILE` | `eda_native_preview` | partial |
| `native apply --request FILE` | `eda_native_apply` | planned |
| `native drc` | `eda_native_drc` | planned |
| `edit native_compile --patch FILE --capture FILE [--out FILE]` | `eda_edit_native_compile` | partial |
| `edit native_patch --patch FILE --capture FILE` | `eda_edit_native_patch` | partial |

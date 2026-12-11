# Native transaction recovery on Machine B

The local Machine B executor owns one bound Altium board and a persistent state directory. Configure the same absolute state directory for every invocation and workspace on that host. Keep it on a local volume that supports exclusive locks and file flushes. The operator controls access to this directory. It contains board geometry, rule evidence, unsaved checkpoints and original file backups. Machine A CLI and MCP return `NATIVE_EXECUTOR_REQUIRED` for native writes. Native editor qualification is **NOT_RUN**.

## Operator commands

In PowerShell, set the checkout, board and state directory once. The example uses a disposable board.

```powershell
$board = 'C:\Boards\rev_eda_ai_test.PcbDoc'
$hostArgs = @('--upstream-checkout', 'C:\src\eda-agent', '--board-path', $board, '--state-dir', 'D:\EDA-State')
python -m eda_ai_agent.machine_b @hostArgs native patch --patch patch.json --capture capture.json --ack-board $board
```

Use the operation ID in the patch or in the `DOCUMENT_IN_DOUBT` refusal for recovery. Reconcile first. Select restore or resolve only after reviewing the observed difference and the checkpoint.

```powershell
python -m eda_ai_agent.machine_b @hostArgs native reconcile edit-001
python -m eda_ai_agent.machine_b @hostArgs native restore edit-001 --ack-board $board
python -m eda_ai_agent.machine_b @hostArgs native resolve edit-001 --ack-board $board --reason 'Inspected both tracks and retained the manual repair'
```

Save and reopen each take their own new operation ID and an exact board path. Save after reviewing the candidate. Reopen requires a board that the editor can close with its changes saved.

```powershell
python -m eda_ai_agent.machine_b @hostArgs native save save-001 --ack-board $board
python -m eda_ai_agent.machine_b @hostArgs native reopen reload-001 --ack-board $board
```

## Journal and lease

The executor resolves the existing board with `os.path.realpath` before binding its editor and disk operations. The journal key hashes the case-folded, normalized canonical path and the A04 board identity derived from that path. Symlinks and junctions to the same board share a lock and journal. Use the canonical long path for acknowledgement. The adapter refuses 8.3 short spellings and loopback or administrative UNC shares. The executor takes both from its bound adapter. Request arguments cannot select the journal. Moving or renaming a file changes its identity. Retain the original path and state root through recovery.

Each line of `events.jsonl` is a UTF-8 JSON object containing the document, sequence, UTC time and phase. Operation records also include the operation ID. Before the first native call, the executor creates the permanent `events.jsonl` and `writer.lock` files, flushes them and reopens them by name for readback. Later journal writes append to the existing file. An incomplete line, a sequence discontinuity or a failed flush stops dispatch. Preserve damaged journals and checkpoints for inspection.

On POSIX, the executor calls `fsync` on each journal append and on the containing directory. It also syncs directory entries for new files, directories and the restored board. On Windows, it calls `os.fsync` on regular files. This flushes file data and associated file metadata on NTFS. It reopens and reads newly written files, flushes the installed board through its final pathname after replacement, and verifies its hash. Windows readback confirms current visibility. Persistence of a new directory entry or rename across sudden power loss still depends on the filesystem and storage device.

- `REQUEST` binds the ID to the SHA-256 of the action and its arguments, including the supplied capture for a patch. It preserves the observed baseline and original patch.
- `CHECKPOINT_REQUEST` identifies the fresh destination and edited-document evidence. `PREPARED` records the verified checkpoint filename, size, hash, live baseline fingerprint, starting disk evidence and compiled steps.
- `STEP_PREPARED` contains the immediate pre-step capture and guarded arguments. `SENT` records intent before each acting call. `ACK` preserves the patch or save reply when available. An interruption after `SENT` leaves dispatch uncertain.
- `RECONCILE`, `RESTORE` and `RESOLVE` record recovery attempts. `OUTCOME` contains the result and a versioned receipt. Historical entries remain available after restoration or resolution. An identical request returns the latest recorded outcome with `receipt.replayed=true`. A changed request with the same ID returns `IDEMPOTENCY_CONFLICT`.

A permanent OS lock file serializes writers using `fcntl` or `msvcrt`. The journal records the holder's PID, hostname and acquisition time. The executor also checks upstream owners, claims the named board and releases it on completion. An active OS lock returns `DOCUMENT_BUSY`. If a process dies, the OS releases the lock and the durable lease remains. Inspect the recorded holder, then add `--break-lease --reason '…'` to the recovery command. Breaking a lease records the reason and preserves any outstanding operation block. An active foreign upstream session can independently refuse a claim.

## Checkpoint, reconciliation and restore

```text
REQUEST -> checkpoint verified -> PREPARED -> SENT -> ACK -> readback
    |                                |          |              |
    |                                +----------+              +-> READBACK_VERIFIED
    |                                         interrupted
    +-> preflight refusal -> REJECTED              |
                                              IN_DOUBT
                                                  |
               +-------------------------- reconcile ---------------------+
               |                                |                         |
        baseline observed                full patch proved          PARTIAL / UNKNOWN
           NOT_APPLIED                  READBACK_VERIFIED                 |
               |                                |                  remains blocked
               +---------------------- unblocked                         |
                                                          verified restore or
                                                          operator resolution
```

The executor uses `application.get_edited_documents` and `pcb.save_copy_as` before editing. It checks the source and target acknowledgements, `written=true`, a fresh nonempty file and an unchanged live document, including its row addresses. The checkpoint represents unsaved memory. Altium reports copy and save results using a two-second `FileAge` tick. Every checkpoint uses a newly created private directory under executor state. An ordinary save requires both `saved=true` and independently changed disk evidence. A rapid save with an inconclusive reply remains uncertain.

An outstanding request or uncertain outcome blocks new patch, save and reopen operations across workspaces, including fresh IDs. Reconcile captures the board. A patch yields `NOT_APPLIED` only when the original session, stable fingerprint and full board digest, including native row addresses, match the baseline. An identical-geometry replacement with new addresses goes through patch readback. To prove `APPLIED`, the executor requires the final step to have been sent after all preceding steps passed readback. It compares both native row and layout observations, protected and non-target content, and the full patch's connectivity delta. A lost create reply requires unique geometry at new live addresses. An incomplete prefix or unrelated change produces an object-level diff and keeps the block. If capture fails, the outcome records the observation error. A save or reopen with missing persistence proof also stays blocked.

Restore requires the exact path. The default permits filenames ending in `_eda_ai_test.PcbDoc`. Restoring another board requires the operator's `--production-override` flag. A restore requires the latest checkpoint without an intervening edit, save or reopen. DRC and verification diagnostics preserve its eligibility. The executor verifies the checkpoint hash, activates and discard-closes the bound document if loaded, skips the close if already closed, and preserves the previously saved board in a fresh executor-owned `.pre-restore` file. It stages the replacement on the board's volume, replaces the file, then uses the fixed open-and-activate helper and captures fresh identities. The verified fingerprint must match the original baseline. Each restore attempt records its backup filename, including interrupted attempts. A mismatch stays blocked. Resolve records the operator's reason for releasing the block and preserves the uncertain status in the receipt.

The shared receipt schema identifies fixture, contract fake and native execution. The recovery command reports whether recovery succeeded. Its nested receipt describes the original operation. A restored or unapplied patch carries lifecycle `REJECTED` plus its recovery classification. A successful explicit save yields `SAVED` and a matching recapture after reopen yields `REOPEN_VERIFIED`. Standalone recovery and persistence receipts leave native DRC at `NOT_RUN`. Patch verification and requested durability follow the [native verification procedure](NATIVE_VERIFICATION.md).

## Limits

Human edits can interleave with a native call. The executor detects observable drift through capture fingerprints and object comparisons. Reconciliation can require the original Altium instance and live addresses to prove a changed board. The pinned close/reopen procedure allocates new addresses. Retain the new capture for subsequent patches. Restore uses content verification and file replacement. Upstream Undo and project-wide rollback are outside this procedure. See the [edit readback rules](NATIVE_EDITS.md) and the [pinned document and file handlers](UPSTREAM_INVENTORY.md).

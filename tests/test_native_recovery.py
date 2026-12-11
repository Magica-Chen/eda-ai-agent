import asyncio
import json
import os
import subprocess
import sys

import pytest

from eda_ai_agent.altium.adapter import AltiumAdapter
from eda_ai_agent.altium.document_files import DocumentFiles, evidence
from eda_ai_agent.altium.journal import JournalIO
from eda_ai_agent.altium.native_executor import MachineBExecutor
from eda_ai_agent.contracts import structure, validate_receipt
from eda_ai_agent.errors import EdaError
from eda_ai_agent.native import capture
from test_native_edits import TRACK, ARC, patch, setup, guard

BOARD = r"C:\project\rev_eda_ai_test.PcbDoc"
RECOVER = dict(break_lease=True, reason="Inspected the terminated executor")


class Crash(BaseException):
    pass


class CrashAfter(JournalIO):
    def __init__(self, phase, stage=None):
        self.phase, self.stage = phase, stage

    def append(self, path, event):
        super().append(path, event)
        if event["phase"] == self.phase and (not self.stage or self.stage == event.get("stage")):
            raise Crash


def records(host):
    file = host.transactions.journal.path
    return [json.loads(line) for line in file.read_bytes().splitlines()]


def refused(code, call, *args, **kwargs):
    with pytest.raises(EdaError) as exc:
        call(*args, **kwargs)
    assert exc.value.code == code, exc.value
    return exc.value.details


def operation(root, *, io=None, path=BOARD, tracks=()):
    peer, adapter, cap = setup(path=path, tracks=tracks)
    host = MachineBExecutor(adapter, root, journal_io=io)
    return peer, adapter, host, patch(cap, tracks=[TRACK]), cap


@pytest.mark.parametrize(
    "phase,classification",
    [
        ("REQUEST", "NOT_APPLIED"),
        ("CHECKPOINT_REQUEST", "NOT_APPLIED"),
        ("PREPARED", "NOT_APPLIED"),
        ("STEP_PREPARED", "NOT_APPLIED"),
        ("SENT", "NOT_APPLIED"),
        ("ACK", "APPLIED"),
        ("OUTCOME", None),
    ],
)
def test_crash_after_each_patch_transition(tmp_path, phase, classification):
    peer, adapter, host, request, base = operation(tmp_path, io=CrashAfter(phase))
    with pytest.raises(Crash):
        host.native_patch(request, base)
    fresh = MachineBExecutor(AltiumAdapter(peer, BOARD), tmp_path)
    op = request["operation_id"]
    if classification is None:
        reply = fresh.native_patch(request, base)
        assert reply["status"] == "ACCEPTED" and reply["receipt"]["replayed"]
    else:
        assert refused("DOCUMENT_IN_DOUBT", fresh.native_save, "second", BOARD)["operation_id"] == op
        refused("STALE_LEASE", fresh.native_reconcile, op)
        reply = fresh.native_reconcile(op, **RECOVER)
        assert reply["classification"] == classification
        assert (
            next(r for r in records(fresh) if r["phase"] == "LEASE_BROKEN")["reason"] == RECOVER["reason"]
        )
    assert len(peer.rows["track"]) == int(classification != "NOT_APPLIED")
    assert sum(w == "rows.create_rows" for w, _, _ in peer.calls) == int(classification != "NOT_APPLIED")
    validate_receipt(reply["receipt"])


def test_consumed_write_without_ack_globally_blocks_then_reconciles(tmp_path):
    peer, adapter, host, request, base = operation(tmp_path)
    op = request["operation_id"]
    peer.fail_next("rows.create_rows", "lost_response")
    result = host.native_patch(request, base)
    assert result["status"] == "IN_DOUBT"
    calls = len(peer.calls)
    assert host.native_patch(request, base)["receipt"]["replayed"]
    assert len(peer.calls) == calls
    refused("IDEMPOTENCY_CONFLICT", host.native_patch, {**request, "max_mutations": 14}, base)
    other = MachineBExecutor(AltiumAdapter(peer, BOARD.upper()), tmp_path)
    assert (
        refused("DOCUMENT_IN_DOUBT", other.native_patch, {**request, "operation_id": "fresh"}, base)[
            "operation_id"
        ]
        == op
    )
    r = host.native_reconcile(op)
    assert r["classification"] == "APPLIED" and r["status"] == "READBACK_VERIFIED"
    structure("native-edit-result.v1", r)
    assert host.native_patch(request, base)["receipt"]["replayed"]
    assert host.native_save("save", BOARD)["status"] == "SAVED"
    assert sum(w == "rows.create_rows" for w, _, _ in peer.calls) == 1


def partial_replacement(root, path=BOARD):
    peer, adapter, host, _, base = operation(root, path=path, tracks=[TRACK])
    # Baseline contains an unsaved track. The only disk copy is still the empty board.
    request = patch(base, deletions=[guard(base, "track")], arcs=[ARC], connect=False)
    peer.fail_next("rows.delete_rows", "lost_response")
    r = host.native_patch(request, base)
    assert r["status"] == "IN_DOUBT", r
    assert not peer.rows["track"] and not peer.rows["arc"]
    return peer, adapter, host, request, base


@pytest.fixture
def operator_command(tmp_path, monkeypatch, capsys):
    from eda_ai_agent import machine_b

    def run(adapter, action, *arguments):
        monkeypatch.setattr(machine_b, "open_adapter", lambda checkout, board: adapter)
        code = machine_b.main([
            "--upstream-checkout", "configured", "--board-path", BOARD, "--state-dir", str(tmp_path),
            "native", action, *arguments, "--ack-board", BOARD,
        ])
        result = json.loads(capsys.readouterr().out)
        assert code == 0, result
        return structure("native-edit-result.v1", result)
    return run


def test_partial_replacement_preserves_unsaved_checkpoint_and_restores(tmp_path, operator_command):
    peer, adapter, host, request, base = partial_replacement(tmp_path)
    op = request["operation_id"]
    r = host.native_reconcile(op)
    assert r["status"] == "IN_DOUBT" and r["classification"] == "PARTIAL" and r["restore_available"]
    assert any(
        obj["before"]["id"] == base["board"]["tracks"][0]["id"] and obj["after"] is None
        for obj in r["diff"]["objects"]
    )
    refused("DOCUMENT_IN_DOUBT", host.native_reopen, "unrelated", BOARD)
    refused("BOARD_ACK_REQUIRED", host.native_restore, op, BOARD.upper())
    copy = next(r for r in records(host) if r["phase"] == "PREPARED")
    assert copy["edited"]["documents"][0]["file_path"] == BOARD
    r = operator_command(adapter, "restore", op)
    assert r["classification"] == "RESTORED" and r["after_fingerprint"] == base["fingerprint"]
    directory = host.transactions.journal.directory
    assert not json.loads((directory / r["backup"]).read_bytes())["rows"]["track"]
    assert json.loads((directory / copy["checkpoint"]).read_bytes())["rows"]["track"]
    assert set(peer.rows["track"]) != {base["board"]["tracks"][0]["native"]["address"]}
    assert host.native_restore(op, BOARD)["receipt"]["replayed"]
    assert host.native_save("save", BOARD)["status"] == "SAVED"
    assert sum(w == "rows.delete_rows" for w, _, _ in peer.calls) == 1


def test_production_restore_guard_and_older_checkpoint(tmp_path):
    peer, adapter, host, request, base = partial_replacement(tmp_path, r"C:\proj\prod.PcbDoc")
    path, op = adapter.board_path, request["operation_id"]
    refused("TEST_BOARD_REQUIRED", host.native_restore, op, path)
    assert host.native_restore(op, path, production_override=True)["classification"] == "RESTORED"
    second = host.native_save("save", path)
    assert second["status"] == "SAVED"
    assert host.native_reopen("reload", path)["status"] == "REOPEN_VERIFIED"
    refused("STALE_CHECKPOINT", host.native_restore, "save", path, production_override=True)


def test_restore_mismatch_and_explicit_operator_resolution(tmp_path, monkeypatch, operator_command):
    peer, adapter, host, request, _ = partial_replacement(tmp_path)
    op = request["operation_id"]
    open_closed = adapter.open_closed

    async def edit_after_open(*a, **kw):
        reply = await open_closed(*a, **kw)
        next(iter(peer.rows["track"].values()))["width"] += 1
        return reply

    monkeypatch.setattr(adapter, "open_closed", edit_after_open)
    r = host.native_restore(op, BOARD)
    assert r["status"] == "IN_DOUBT" and r["error"]["code"] == "RESTORE_MISMATCH"
    assert host.native_reconcile(op)["status"] == "IN_DOUBT"
    refused("DOCUMENT_IN_DOUBT", host.native_save, "second", BOARD)
    refused("REASON_REQUIRED", host.native_resolve, op, BOARD, " ")
    r = operator_command(adapter, "resolve", op, "--reason", "Inspected the differing route and retained it")
    assert r["classification"] == "RESOLVED" and r["status"] == "IN_DOUBT"
    assert next(e for e in records(host) if e["phase"] == "RESOLVE")["reason"] == r["reason"]
    assert host.native_save("second", BOARD)["status"] == "SAVED"


@pytest.mark.parametrize("stage", ["discard_close", "replace", "open", "activate"])
def test_crash_in_restore_never_unblocks_and_can_resume(tmp_path, stage):
    peer, adapter, _, request, base = partial_replacement(tmp_path)
    op = request["operation_id"]
    crash = MachineBExecutor(adapter, tmp_path, journal_io=CrashAfter("SENT", stage))
    with pytest.raises(Crash):
        crash.native_restore(op, BOARD)
    fresh = MachineBExecutor(adapter, tmp_path)
    refused("DOCUMENT_IN_DOUBT", fresh.native_save, "new", BOARD)
    peer.calls.clear()
    result = fresh.native_restore(op, BOARD, **RECOVER)
    assert result["classification"] == "RESTORED" and result["after_fingerprint"] == base["fingerprint"]
    assert sum(w == "application.run_process" for w, _, _ in peer.calls) == 1
    assert sum(w == "application.close_document" for w, _, _ in peer.calls) == int(
        stage in ("discard_close", "activate")
    )


@pytest.mark.parametrize("failure", ["unwritten", "absent", "empty", "live_changed"])
def test_checkpoint_failure_stops_before_patch(tmp_path, monkeypatch, failure):
    peer, adapter, host, request, base = operation(tmp_path)
    save = adapter.save_copy_as

    async def fail(wire):
        result = await save(wire)
        dest = peer.document_files.destinations[wire.lower()]
        if failure == "absent":
            dest.unlink()
        elif failure == "empty":
            dest.write_bytes(b"")
        elif failure == "unwritten":
            result.fields["written"] = False
        else:
            peer.sections["board"]["outline"][0][0] += 100
        return result

    monkeypatch.setattr(adapter, "save_copy_as", fail)
    r = host.native_patch(request, base)
    assert r["status"] == "REJECTED" and r["error"]["code"] == "CHECKPOINT_FAILED"
    assert not any(w == "rows.create_rows" for w, _, _ in peer.calls)


def test_real_os_lock_contention_and_dead_process_lease(tmp_path):
    peer, adapter, host, request, base = operation(tmp_path)
    code = """import ntpath,os,sys
from eda_ai_agent.altium.journal import DocumentJournal
j=DocumentJournal(sys.argv[1],sys.argv[2],resolve=ntpath.normpath)
with j.locked(), j.lease(False,None):
    print('locked',flush=True)
    sys.stdin.readline()
    os._exit(3)
"""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    with subprocess.Popen(
        [sys.executable, "-c", code, str(tmp_path), BOARD],
        env=env,
        text=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as child:
        assert child.stdout.readline().strip() == "locked"
        refused("DOCUMENT_BUSY", host.native_patch, request, base, **RECOVER)
        child.communicate("exit\n", timeout=15)
    assert child.returncode == 3
    details = refused("STALE_LEASE", host.native_patch, request, base)
    assert details["holder"]["holder"]["pid"] == child.pid
    refused("REASON_REQUIRED", host.native_patch, request, base, break_lease=True)
    assert host.native_patch(request, base, **RECOVER)["status"] == "ACCEPTED"


def test_upstream_owner_and_release(tmp_path):
    peer, _, host, request, base = operation(tmp_path)
    peer.owner = "other"
    refused("DOCUMENT_BUSY", host.native_patch, request, base, **RECOVER)
    assert peer.owner == "other" and not any(w == "application.claim_document" for w, _, _ in peer.calls)
    peer.owner = ""
    assert host.native_patch(request, base)["ok"] and not peer.owner


def test_disk_save_reopen_recaptures_new_identities(tmp_path, operator_command):
    peer, adapter, host, request, base = operation(tmp_path)
    initial = peer.document_files.disk(BOARD)
    assert host.native_patch(request, base)["ok"]
    assert peer.document_files.disk(BOARD) == initial
    refused("BOARD_ACK_REQUIRED", host.native_save, "save", BOARD.lower())
    r = operator_command(adapter, "save", "save")
    assert r["status"] == "SAVED" and r["disk"]["sha256"] != initial["sha256"]
    current = asyncio.run(capture(adapter))
    r = operator_command(adapter, "reopen", "reopen")
    assert r["status"] == "REOPEN_VERIFIED" and r["capture"]["fingerprint"] == current["fingerprint"]
    assert r["capture"]["board"]["tracks"][0]["native"] != current["board"]["tracks"][0]["native"]
    assert sum(w == "application.save_document" for w, _, _ in peer.calls) == 1


def test_unchanged_disk_after_save_is_uncertain(tmp_path, monkeypatch):
    peer, _, host, request, base = operation(tmp_path)
    old = peer.document_files.disk(BOARD)
    monkeypatch.setattr(peer.document_files, "disk", lambda _: old)
    r = host.native_save("save", BOARD)
    assert r["status"] == "IN_DOUBT" and r["error"]["code"] == "SAVE_UNCONFIRMED"
    refused("DOCUMENT_IN_DOUBT", host.native_patch, request, base)
    assert host.native_reconcile("save")["status"] == "IN_DOUBT"


def test_physical_replace_keeps_replaced_bytes_and_rejects_tamper(tmp_path):
    board, cp, backup = [
        tmp_path / name for name in ("board.PcbDoc", "checkpoint.PcbDoc", "original.pre-restore")
    ]
    board.write_bytes(b"old disk")
    cp.write_bytes(b"memory checkpoint")
    files = DocumentFiles()
    files.replace(board, cp, backup, evidence(cp)["sha256"])
    assert board.read_bytes() == cp.read_bytes() and backup.read_bytes() == b"old disk"
    with pytest.raises(FileExistsError):
        files.replace(board, cp, backup, evidence(cp)["sha256"])
    refused("CHECKPOINT_INVALID", files.replace, board, cp, tmp_path / "other.pre-restore", "0" * 64)


def test_consumed_final_step_crash_before_reply_reconciles_verified_prefix(tmp_path, monkeypatch):
    peer, adapter, host, _, base = operation(tmp_path, tracks=[TRACK])
    request = patch(base, deletions=[guard(base, "track")], arcs=[ARC], connect=False)
    exchange = peer._exchange

    async def crash_on_create(verb, params):
        reply = await exchange(verb, params)
        if verb.wire == "rows.create_rows":
            raise Crash
        return reply

    monkeypatch.setattr(peer, "_exchange", crash_on_create)
    with pytest.raises(Crash):
        host.native_patch(request, base)
    assert not peer.rows["track"] and peer.rows["arc"]
    assert [e["index"] for e in records(host) if e["phase"] == "ACK"] == [0]
    fresh = MachineBExecutor(adapter, tmp_path)
    r = fresh.native_reconcile(request["operation_id"], **RECOVER)
    assert r["classification"] == "APPLIED" and r["status"] == "READBACK_VERIFIED"
    assert sum(w == "rows.create_rows" for w, _, _ in peer.calls) == 1


def test_mutation_only_follows_file_and_directory_sync(tmp_path, monkeypatch):
    import stat
    from eda_ai_agent.altium import journal

    calls = []
    fsync = os.fsync
    expected = ["file"] if journal.WINDOWS else ["file", "directory"]

    def sync(fd):
        mode = os.fstat(fd).st_mode
        calls.append("directory" if stat.S_ISDIR(mode) else "file")
        fsync(fd)

    class Trace(JournalIO):
        def append(self, path, event):
            calls.clear()
            super().append(path, event)
            assert calls == expected
            calls.append(event["phase"])

    monkeypatch.setattr(os, "fsync", sync)
    peer, _, host, request, base = operation(tmp_path, io=Trace())
    exchange = peer._exchange

    async def dispatch(verb, params):
        if verb.wire == "rows.create_rows":
            assert calls == [*expected, "SENT"]
        return await exchange(verb, params)

    monkeypatch.setattr(peer, "_exchange", dispatch)
    assert host.native_patch(request, base)["status"] == "ACCEPTED"


def test_journal_failure_stops_dispatch_and_keeps_uncertainty(tmp_path):
    class FailSync(JournalIO):
        def append(self, path, event):
            if event["phase"] == "SENT":
                raise OSError("storage unavailable")
            super().append(path, event)

    peer, adapter, host, request, base = operation(tmp_path, io=FailSync())
    with pytest.raises(RuntimeError, match="persist"):
        host.native_patch(request, base)
    assert records(host)[-1]["phase"] == "STEP_PREPARED"
    assert not any(w == "rows.create_rows" for w, _, _ in peer.calls)
    new = MachineBExecutor(adapter, tmp_path)
    refused("DOCUMENT_IN_DOUBT", new.native_save, "another", BOARD)
    assert new.native_reconcile(request["operation_id"], **RECOVER)["classification"] == "NOT_APPLIED"


def test_partial_create_batch_reports_objects_and_remains_blocked(tmp_path):
    peer, _, host, _, base = operation(tmp_path)
    segments = [dict(TRACK, id="first", b=[500000, 300000]), dict(TRACK, id="second", a=[500000, 300000])]
    request = patch(base, tracks=segments)
    peer.fail_next("rows.create_rows", "partial")
    assert host.native_patch(request, base)["status"] == "IN_DOUBT"
    r = host.native_reconcile(request["operation_id"])
    assert r["status"] == "IN_DOUBT" and r["classification"] == "PARTIAL"
    assert len(r["diff"]["matching_targets"]) == 1 and len(r["diff"]["objects"]) == 1
    assert r["restore_available"] and len(peer.rows["track"]) == 1


def test_truncated_journal_fails_closed(tmp_path):
    peer, _, host, request, base = operation(tmp_path)
    host.native_patch(request, base)
    with host.transactions.journal.path.open("ab") as file:
        file.write(b'{"phase":')
    refused("JOURNAL_DAMAGED", host.native_save, "save", BOARD)
    assert not any(w == "application.save_document" for w, _, _ in peer.calls)


@pytest.mark.parametrize(
    "phase", ["LEASE_ACQUIRED", "CLAIM_REQUEST", "RELEASE_REQUEST", "RELEASED", "LEASE_RELEASED"]
)
def test_crash_at_ownership_boundaries_preserves_replay(tmp_path, phase):
    peer, adapter, host, request, base = operation(tmp_path, io=CrashAfter(phase))
    with pytest.raises(Crash):
        host.native_patch(request, base)
    fresh = MachineBExecutor(adapter, tmp_path)
    if phase in ("LEASE_ACQUIRED", "CLAIM_REQUEST"):
        refused("STALE_LEASE", fresh.native_patch, request, base)
        assert fresh.native_patch(request, base, **RECOVER)["ok"]
    else:
        assert fresh.native_patch(request, base)["receipt"]["replayed"]
        if phase != "LEASE_RELEASED":
            refused("STALE_LEASE", fresh.native_save, "next", BOARD)
        assert fresh.native_save("next", BOARD, **RECOVER)["ok"]
    assert sum(w == "rows.create_rows" for w, _, _ in peer.calls) == 1


def test_restore_refuses_corrupted_checkpoint_before_close(tmp_path):
    peer, _, host, request, _ = partial_replacement(tmp_path)
    cp = next(e for e in records(host) if e["phase"] == "PREPARED")["checkpoint"]
    (host.transactions.journal.directory / cp).write_bytes(b"corrupt")
    r = host.native_restore(request["operation_id"], BOARD)
    assert r["status"] == "IN_DOUBT" and r["error"]["code"] == "CHECKPOINT_INVALID"
    assert not any(w == "application.close_document" for w, _, _ in peer.calls)
    refused("DOCUMENT_IN_DOUBT", host.native_save, "new", BOARD)


def test_machine_b_operator_entry_point(tmp_path, monkeypatch, capsys):
    from eda_ai_agent import machine_b

    peer, adapter, _, request, base = operation(tmp_path)
    monkeypatch.setattr(machine_b, "open_adapter", lambda checkout, board: adapter)
    cp_file = tmp_path / "input.json"
    cp_file.write_text(json.dumps(base))
    patch_file = tmp_path / "patch.json"
    patch_file.write_text(json.dumps(request))
    options = [
        "--upstream-checkout",
        "upstream",
        "--board-path",
        BOARD,
        "--state-dir",
        str(tmp_path),
        "native",
    ]
    patch_args = ["patch", "--patch", str(patch_file), "--capture", str(cp_file), "--ack-board"]
    assert machine_b.main(options + patch_args + ["wrong"]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "BOARD_ACK_REQUIRED"
    peer.fail_next("rows.create_rows", "lost_response")
    assert machine_b.main(options + patch_args + [BOARD]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "IN_DOUBT"
    assert machine_b.main(options + ["reconcile", request["operation_id"]]) == 0
    result = structure("native-edit-result.v1", json.loads(capsys.readouterr().out))
    assert result["classification"] == "APPLIED"


def test_unrelated_drift_is_unknown_with_object_diff(tmp_path):
    peer, _, host, request, base = operation(tmp_path, io=CrashAfter("SENT"))
    with pytest.raises(Crash):
        host.native_patch(request, base)
    peer._put("track", dict(x1=0, y1=0, x2=100, y2=100, width=10, net="GND", layer=TRACK["layer"]))
    fresh = MachineBExecutor(AltiumAdapter(peer, BOARD), tmp_path)
    r = fresh.native_reconcile(request["operation_id"], **RECOVER)
    assert r["classification"] == "UNKNOWN" and r["diff"]["matching_targets"] == []
    assert r["diff"]["objects"][0]["after"]["net"] == "GND"
    refused("DOCUMENT_IN_DOUBT", fresh.native_save, "new", BOARD)


def test_dirty_reopen_refusal_leaves_board_available_for_explicit_save(tmp_path):
    peer, _, host, request, base = operation(tmp_path)
    assert host.native_patch(request, base)["ok"]
    r = host.native_reopen("early", BOARD)
    assert r["status"] == "REJECTED" and r["error"]["details"]["upstream_code"] == "MODIFIED"
    assert (
        peer.loaded
        and peer.modified
        and not any(w == "application.save_document" for w, _, _ in peer.calls)
    )
    assert host.native_save("save", BOARD)["status"] == "SAVED"


def test_recovery_rechecks_instance_before_discard(tmp_path):
    peer, _, host, request, _ = partial_replacement(tmp_path)
    peer.fail_next("application.ping", "version_mismatch")
    refused("VERSION_MISMATCH", host.native_restore, request["operation_id"], BOARD)
    assert not any(w == "application.close_document" for w, _, _ in peer.calls)
    refused("DOCUMENT_IN_DOUBT", host.native_save, "new", BOARD)


def test_same_fileage_tick_checkpoint_succeeds_but_save_stays_uncertain(tmp_path):
    peer, _, host, request, base = operation(tmp_path)
    files = peer.document_files
    original = files.disk(BOARD)
    files.file_age_tick = lambda: original["mtime_ns"] // (2 * 10**9)
    assert host.native_patch(request, base)["ok"]
    result = host.native_save("save", BOARD)
    saved = files.disk(BOARD)
    assert saved["mtime_ns"] == original["mtime_ns"] and saved["sha256"] != original["sha256"]
    assert result["status"] == "IN_DOUBT" and result["error"]["details"]["reply"]["saved"] is False
    refused("DOCUMENT_IN_DOUBT", host.native_reopen, "reopen", BOARD)


def test_reconcile_identical_replacement_requires_live_addresses(tmp_path):
    peer, adapter, host, _, base = operation(tmp_path, tracks=[TRACK])
    request = patch(base, deletions=[guard(base, "track")], tracks=[TRACK], connect=False)
    peer.fail_next("rows.create_rows", "lost_response")
    assert host.native_patch(request, base)["status"] == "IN_DOUBT"
    actual = asyncio.run(capture(adapter))
    assert actual["fingerprint"] == base["fingerprint"] and actual["board"] != base["board"]
    r = host.native_reconcile(request["operation_id"])
    assert (r["classification"], r["status"]) == ("APPLIED", "READBACK_VERIFIED")
    assert sum(w == "rows.create_rows" for w, _, _ in peer.calls) == 1


@pytest.mark.parametrize("drift", ["address", "instance"])
def test_reconcile_baseline_requires_original_identity(tmp_path, monkeypatch, drift):
    peer, adapter, host, _, base = operation(tmp_path, tracks=[TRACK], io=CrashAfter("PREPARED"))
    request = patch(base, deletions=[guard(base, "track")], tracks=[TRACK], connect=False)
    with pytest.raises(Crash):
        host.native_patch(request, base)
    if drift == "address":
        address, row = peer.rows["track"].popitem()
        assert peer._put("track", row) != address
    else:
        instance = {**peer.instance_info(), "pid": 2, "candidate_pids": [2]}
        monkeypatch.setattr(peer, "instance_info", lambda: instance)
    assert asyncio.run(capture(adapter))["fingerprint"] == base["fingerprint"]
    fresh = MachineBExecutor(adapter, tmp_path)
    assert fresh.native_reconcile(request["operation_id"], **RECOVER)["status"] == "IN_DOUBT"
    refused("DOCUMENT_IN_DOUBT", fresh.native_save, "another", BOARD)


@pytest.mark.parametrize("loaded,free", [(False, False), (False, True), (True, False), (True, True)])
def test_restore_externally_closed_or_unfocused_board(tmp_path, loaded, free):
    peer, _, host, request, base = partial_replacement(tmp_path)
    peer.loaded, peer.free_document, peer.focus = loaded, free, r"C:\project\other.PcbDoc"
    peer.calls.clear()
    result = host.native_restore(request["operation_id"], BOARD)
    assert result["classification"] == "RESTORED" and result["after_fingerprint"] == base["fingerprint"]
    actions = [(w, p) for w, p, _ in peer.calls]
    assert sum(w == "application.run_process" for w, _ in actions) == 1
    assert sum(w == "application.close_document" for w, _ in actions) == int(loaded)
    if loaded:
        verbs = [wire for wire, _ in actions]
        close = verbs.index("application.close_document")
        assert verbs.index("application.set_active_document") < close
        assert actions[close][1]["file_path"] == BOARD and actions[close][1]["discard"] is True
    sent = [e["stage"] for e in records(host) if e["phase"] == "SENT" and "stage" in e]
    assert sent.count("open") == 1 and sent.index("replace") < sent.index("open")


def test_physical_board_symlink_shares_journal_block_and_os_lock(tmp_path):
    from eda_ai_agent.altium.journal import DocumentJournal

    if os.name == "nt":
        pytest.skip("POSIX symlink contract")
    path = tmp_path / "real.PcbDoc"
    alias = tmp_path / "alias.PcbDoc"
    path.touch()
    alias.symlink_to(path)
    peer, _, host, request, base = operation(tmp_path / "state")
    # Map two synthetic wire paths to the two real names on this filesystem.
    # The adapter sees one canonical Windows path for capture, ack and restore.
    alias_wire = r"C:\project\link_eda_ai_test.PcbDoc"
    files = {BOARD: path, alias_wire: alias}

    def resolve(wire):
        physical = DocumentFiles.canonical_path(files[wire])
        return BOARD if physical == str(path) else alias_wire

    peer.document_files.canonical_path = resolve
    other = MachineBExecutor(AltiumAdapter(peer, alias_wire), tmp_path / "state")
    peer.fail_next("rows.create_rows", "lost_response")
    assert host.native_patch(request, base)["status"] == "IN_DOUBT"
    assert (
        refused("DOCUMENT_IN_DOUBT", other.native_save, "other", BOARD)["operation_id"]
        == request["operation_id"]
    )
    real = DocumentJournal(tmp_path / "physical", path)
    link = DocumentJournal(tmp_path / "physical", alias)
    assert link.document == real.document
    with real.locked(), pytest.raises(EdaError, match="document lock"):
        with link.locked():
            pytest.fail("Alias acquired a second writer lock")


def test_windows_durability_uses_regular_files_and_readback(tmp_path, monkeypatch):
    import stat
    from pathlib import Path
    from eda_ai_agent.altium import journal

    monkeypatch.setattr(journal, "WINDOWS", True)
    opened, flushed = [], []
    original_fsync, original_open, path_open = os.fsync, os.open, Path.open

    def regular_file_only(path, flags, *args, **kwargs):
        assert not os.path.isdir(path), f"attempt to open directory {path}"
        return original_open(path, flags, *args, **kwargs)

    def sync(fd):
        status = os.fstat(fd)
        assert stat.S_ISREG(status.st_mode)
        flushed.append((status.st_dev, status.st_ino))
        original_fsync(fd)

    def opened_path(path, mode="r", *args, **kwargs):
        result = path_open(path, mode, *args, **kwargs)
        opened.append((path, mode))
        return result

    monkeypatch.setattr(os, "open", regular_file_only)
    monkeypatch.setattr(os, "fsync", sync)
    monkeypatch.setattr(Path, "open", opened_path)
    board = tmp_path / "board.PcbDoc"
    board.write_bytes(b"saved board")
    log = journal.DocumentJournal(tmp_path / "state", board)
    lock = log.directory / "writer.lock"
    with log.locked():
        for path in (log.path, lock):
            st = path.stat()
            assert (st.st_dev, st.st_ino) in flushed and (path, "rb") in opened
        flushed.clear()
        for idx in (1, 2):
            log.record("AUDIT", index=idx)
            assert len(flushed) == idx
    with log.locked():
        assert [e["index"] for e in log.events] == [1, 2]
    assert opened.count((log.path, "xb")) == opened.count((lock, "xb")) == 1
    files = DocumentFiles()
    checkpoint, backup = tmp_path / "baseline.PcbDoc", tmp_path / "old.pre-restore"
    checkpoint.write_bytes(b"baseline")
    expected = files.checkpoint(checkpoint)
    flushed.clear()
    files.replace(board, checkpoint, backup, expected["sha256"])
    installed = board.stat()
    assert flushed.count((installed.st_dev, installed.st_ino)) == 2  # staging file, then final name
    assert (board, "r+b") in opened and (board, "rb") in opened
    assert backup.read_bytes() == b"saved board" and board.read_bytes() == b"baseline"


def test_test_board_alias_preserves_production_restore_guard(tmp_path):
    actual = r"C:\project\production.PcbDoc"
    peer, _, _, request, _ = partial_replacement(tmp_path, actual)
    peer.document_files.canonical_path = lambda path: actual
    other = MachineBExecutor(AltiumAdapter(peer, BOARD), tmp_path)
    assert other.board_path == actual
    refused("BOARD_ACK_REQUIRED", other.native_restore, request["operation_id"], BOARD)
    refused("TEST_BOARD_REQUIRED", other.native_restore, request["operation_id"], actual)
    assert not any(w == "application.close_document" for w, _, _ in peer.calls)


def test_physical_journal_refuses_missing_board(tmp_path):
    from eda_ai_agent.altium.journal import DocumentJournal

    root = tmp_path / "state"
    refused("BOARD_PATH_UNAVAILABLE", DocumentJournal, root, tmp_path / "missing.PcbDoc")
    assert not root.exists()

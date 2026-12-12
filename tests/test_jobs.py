import base64
import hashlib
import json
from copy import deepcopy

import pytest

from eda_ai_agent import machine_b
from eda_ai_agent.jobs import seal, validate_job
from eda_ai_agent.job_executor import run_job
from eda_ai_agent.service import Service
from eda_ai_agent.storage import digest
from test_native_recovery import BOARD, Crash, CrashAfter, operation, records, refused
from test_native_normalization import task as native_task
from test_planning import example_plan


def exchange(tmp_path, *, key=None, planned=False, durability="none", io=None):
    peer, adapter, host, patch, cap = operation(tmp_path / "b", io=io)
    svc = Service(tmp_path / "a", hmac_key=key)
    svc.init(cap["board"])
    if planned:
        spec = example_plan(cap["board"])
        svc.plan_create(dict(spec, connections=spec["connections"][:1], order=["a"]))
        patch = svc.propose(native_task(cap["board"]))["candidate"]
    job = svc.bundle_native_export("trial", cap, patch, durability, connection_id="a" if planned else None)[
        "job"
    ]
    return svc, peer, adapter, host, job


def test_bound_plan_exchange_and_exact_replay(tmp_path):
    service, _, _, host, job = exchange(tmp_path, planned=True, durability="save_and_reopen")
    evidence = run_job(host, job, BOARD, include_reports=True)
    e = evidence["payload"]
    assert e["status"] == "COMPLETED", e["steps"][-1]
    assert e["reports"] and all(
        hashlib.sha256(base64.b64decode(r["content_base64"])).hexdigest() == r["sha256"]
        for r in e["reports"]
    )
    assert set(e["reporting"].values()) <= {"UNKNOWN", "BLOCKED"}
    assert e["ping"]["altium_version"] == "contract"
    original = host.transactions.journal.path.read_bytes()
    assert run_job(host, job, BOARD, include_reports=True) == evidence
    assert host.transactions.journal.path.read_bytes() == original
    assert service.plan_status("job")["plan"]["connections"][0]["status"] == "proposed"
    assert service.bundle_evidence_import(evidence)["advanced"]
    c = service.plan_status("job")["plan"]["connections"][0]
    assert c["status"] == "verified" and c["verification"] == e["steps"][3]["receipt"]["checks"]
    assert service.snapshot()["board"] == e["after"]["board"]
    assert not service.bundle_evidence_import(evidence)["advanced"]


def test_signature_and_redaction(tmp_path):
    key = tmp_path / "shared.key"
    key.write_bytes(b"test key bytes\x00\xff")
    key_value = key.read_bytes()
    service, _, _, host, job = exchange(tmp_path, key=key)
    refused("HMAC_MISMATCH", run_job, host, job, BOARD, key=b"wrong")
    unsigned = {k: v for k, v in job.items() if k != "hmac_sha256"}
    refused("HMAC_REQUIRED", run_job, host, unsigned, BOARD, require_hmac=True)
    refused("HMAC_REQUIRED", run_job, host, unsigned, BOARD, key=key_value)
    refused("HMAC_REQUIRED", run_job, host, job, BOARD)
    assert not host.transactions.journal.path.exists()
    safe = run_job(host, job, BOARD, key=key_value, redact=True, include_reports=True)
    clear = run_job(host, job, BOARD, key=key_value)
    s = json.dumps(safe)
    for secret in (
        "raw_geometry",
        "SIGNAL",
        "content_base64",
        "workspace_dir",
        "rev_eda_ai_test",
        "decision_summary",
    ):
        assert secret not in s
    assert digest(["net", "SIGNAL"]) in safe["payload"]["after"]["net_hashes"]
    assert safe["payload"]["after"]["fingerprint"] == clear["payload"]["after"]["fingerprint"]
    assert not service.bundle_evidence_import(safe)["advanced"]
    refused("HMAC_MISMATCH", service.bundle_evidence_import, {**clear, "hmac_sha256": "0" * 64})
    refused(
        "HMAC_REQUIRED",
        service.bundle_evidence_import,
        {k: v for k, v in clear.items() if k != "hmac_sha256"},
    )
    assert service.bundle_evidence_import(clear)["advanced"]


def test_cached_native_outcome_rebuilds_current_excerpt(tmp_path):
    service, _, _, host, job = exchange(tmp_path)
    original = run_job(host, job, BOARD)
    events = records(host)
    cached = next(e["evidence"] for e in events if e["phase"] == "JOB_OUTCOME")
    for event in cached["journal"]:
        event.pop("checkpoint", None)
    path = host.transactions.journal.path
    path.write_text("".join(json.dumps(event) + "\n" for event in events))
    local_journal = path.read_bytes()
    replay = run_job(host, job, BOARD)
    assert replay == original
    assert path.read_bytes() == local_journal
    assert service.bundle_evidence_import(replay)["advanced"]


def test_closed_portable_drc_error_preserves_executor_diagnostics(tmp_path):
    service, peer, _, host, job = exchange(tmp_path)
    peer.fail_next("pcb.run_drc", "lost_response")
    envelope = run_job(host, job, BOARD)
    step = envelope["payload"]["steps"][-1]
    portable = step["verification"]["baseline"]["drc"]["response_error"]
    record = next(e for e in records(host) if e["phase"] == "BASELINE_CHECKS")
    local_error = record["evidence"]["drc"]["response_error"]
    assert "details" in local_error
    assert portable == {k: local_error[k] for k in ("code", "message")}
    assert run_job(host, job, BOARD) == envelope
    assert service.bundle_evidence_import(envelope)["advanced"]


@pytest.mark.parametrize(
    "change,code",
    [
        ("hash", "INTEGRITY_FAILURE"),
        ("version", "VERSION_MISMATCH"),
        ("pin", "VERSION_MISMATCH"),
        ("step", "INVALID_SCHEMA"),
        ("extra", "INVALID_SCHEMA"),
        ("order", "INVALID_JOB"),
        ("expect", "INVALID_JOB"),
        ("backend", "BACKEND_MISMATCH"),
        ("path", "WRONG_BOARD"),
    ],
)
def test_job_refusals_precede_native_dispatch(tmp_path, change, code):
    _, _, _, host, job = exchange(tmp_path)
    p = job["payload"]
    if change == "hash":
        p["job_id"] = "tampered"
    elif change == "version":
        p["created_by"]["version"] = "unknown"
    elif change == "pin":
        p["upstream_pin"] = dict(p["upstream_pin"], commit="0" * 40)
    elif change == "step":
        p["steps"][0]["action"] = "arbitrary"
    elif change == "extra":
        p["steps"][0]["payload"]["script"] = "external input"
    elif change == "order":
        p["steps"][0:2] = reversed(p["steps"][0:2])
    elif change == "expect":
        p["steps"][2]["expect"] = "APPLIED_UNVERIFIED"
    elif change == "backend":
        p["backend"] = "owned_altium"
    elif change == "path":
        p["target"]["path_hint"] = r"C:\elsewhere\rev_eda_ai_test.PcbDoc"
    if change != "hash":
        job["sha256"] = digest(p)
    refused(code, run_job, host, job, BOARD)
    assert not host.transactions.journal.path.exists()


@pytest.mark.parametrize(
    "field,code", [("base_fingerprint", "STALE_SNAPSHOT"), ("constraint_fingerprint", "STALE_CONSTRAINTS")]
)
def test_stale_job_at_live_capture(tmp_path, field, code):
    _, _, _, host, job = exchange(tmp_path)
    p = job["payload"]
    p["target"][field] = "0" * 64
    evidence = run_job(host, seal("job.v1", p), BOARD)["payload"]
    assert evidence["status"] == "STOPPED"
    assert [(s["action"], s["error"]["code"]) for s in evidence["steps"]] == [("capture", code)]
    assert not any(e["phase"] in ("REQUEST", "SENT", "CHECKPOINT_REQUEST") for e in records(host))


def test_wrong_ack_compilation_and_id_conflict(tmp_path):
    _, _, _, host, job = exchange(tmp_path)
    refused("BOARD_ACK_REQUIRED", run_job, host, job, BOARD.upper())
    require_plan = job["payload"]["steps"][1]["payload"]["expected_plan"]
    require_plan["steps"][0]["arguments"]["rows"][0]["width"] += 1
    changed = seal("job.v1", job["payload"])
    outcome = run_job(host, changed, BOARD)["payload"]
    assert outcome["steps"][-1]["error"]["code"] == "PLAN_MISMATCH"
    assert not any(e["phase"] == "REQUEST" for e in records(host))
    other = deepcopy(changed["payload"])
    other["expected_after_sha256"] = "f" * 64
    refused("IDEMPOTENCY_CONFLICT", run_job, host, seal("job.v1", other), BOARD)


def test_job_stops_on_incomplete_native_proof(tmp_path):
    s, peer, _, host, job = exchange(tmp_path, planned=True, durability="save_and_reopen")
    peer.walk_cap = 1
    out = run_job(host, job, BOARD)
    e = out["payload"]
    assert e["status"] == "STOPPED" and [(r["action"], r["status"]) for r in e["steps"]][-1] == (
        "apply_patch",
        "READBACK_VERIFIED",
    )
    assert [r["action"] for r in records(host) if r["phase"] == "REQUEST"] == ["patch"]
    assert e["reporting"]["save_reload"] == "NOT_RUN"
    assert s.bundle_evidence_import(out)["advanced"]
    assert s.plan_status("job")["plan"]["connections"][0]["status"] == "applied"


def test_job_refuses_uncertain_or_interrupted_execution(tmp_path):
    _, peer, _, host, job = exchange(tmp_path)
    peer.fail_next("rows.create_rows", "lost_response")
    out = run_job(host, job, BOARD)
    assert out["payload"]["status"] == "IN_DOUBT"
    previous = records(host)
    refused("DOCUMENT_IN_DOUBT", run_job, host, job, BOARD)
    assert records(host) == previous

    _, _, _, host, job = exchange(tmp_path / "crash", io=CrashAfter("JOB_STEP"))
    with pytest.raises(Crash):
        run_job(host, job, BOARD)
    refused("JOB_IN_DOUBT", run_job, host, job, BOARD)
    assert not any(r["phase"] == "REQUEST" for r in records(host))


@pytest.mark.parametrize(
    "change,code",
    [
        ("unknown", "JOB_MISMATCH"),
        ("binding", "JOB_MISMATCH"),
        ("hash", "INTEGRITY_FAILURE"),
        ("receipt", "INVALID_EVIDENCE"),
        ("check", "INVALID_EVIDENCE"),
        ("capture", "CAPTURE_INCONSISTENT"),
        ("backend", "BACKEND_MISMATCH"),
        ("reports", "INTEGRITY_FAILURE"),
        ("order", "INVALID_EVIDENCE"),
    ],
)
def test_evidence_refusals_leave_workspace_unchanged(tmp_path, change, code):
    s, _, _, host, job = exchange(tmp_path)
    evidence = run_job(host, job, BOARD, include_reports=True)
    e = evidence["payload"]
    if change == "unknown":
        e["job_id"] = "another"
    elif change == "binding":
        e["job_sha256"] = "0" * 64
    elif change == "hash":
        evidence["sha256"] = "0" * 64
    elif change == "receipt":
        e["steps"][2]["receipt"]["payload_fingerprint"] = "1" * 64
    elif change == "check":
        report = e["steps"][3]["receipt"]["checks"]
        report["checks"][2]["status"] = report["status"] = "FAIL"
    elif change == "capture":
        e["after"]["board"]["revision"] += 1
    elif change == "backend":
        e["backend"] = "owned_altium"
    elif change == "reports":
        e["reports"][0]["content_base64"] = "YQ=="
    elif change == "order":
        e["steps"].pop(3)
    if change != "hash":
        evidence["sha256"] = digest(e)
    before = s.file.read_bytes()
    refused(code, s.bundle_evidence_import, evidence)
    assert before == s.file.read_bytes()


def test_machine_b_job_cli_windows_binding(tmp_path, monkeypatch, capsys):
    _, _, adapter, host, job = exchange(tmp_path)
    calls = []

    def local_adapter(board):
        calls.append(board)
        return adapter

    monkeypatch.setattr(machine_b, "open_adapter", local_adapter)
    filename = tmp_path / "job.json"
    filename.write_text(json.dumps(job))
    args = ["job", "run", "--job", str(filename), "--state-dir", str(tmp_path / "b"), "--ack-board", BOARD]
    assert machine_b.main([*args, "--redact"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "COMPLETED"
    assert json.loads(filename.with_suffix(".evidence.json").read_text())["payload"]["redacted"]
    assert calls == [BOARD]


def test_fixture_exchange_and_legacy_wrapper(tmp_path, board, task):
    from eda_ai_agent.exchange import run_fixture

    a = Service(tmp_path / "a")
    a.init(board)
    patch = a.propose(task)["candidate"]
    bundle = a.export_bundle(patch)
    job = bundle["payload"]["job"]
    assert validate_job(job)["backend"] == "fixture"
    b = Service(tmp_path / "b")
    evidence = run_fixture(b, job)
    assert evidence["payload"]["status"] == "COMPLETED" and b.run_bundle(bundle)["replayed"]
    assert a.bundle_evidence_import(evidence)["advanced"]
    assert a.snapshot() == b.snapshot()
    legacy = deepcopy(bundle)
    del legacy["payload"]["job"]
    legacy["sha256"] = digest(legacy["payload"])
    assert Service(tmp_path / "legacy").run_bundle(legacy)["ok"]


def test_pre_owned_bridge_fixture_job_replays_with_its_original_pin(tmp_path, board, task):
    from eda_ai_agent.exchange import run_fixture
    from eda_ai_agent.job_import import verify_evidence

    issuer = Service(tmp_path / "issuer")
    issuer.init(board)
    job = issuer.export_bundle(issuer.propose(task)["candidate"])["payload"]["job"]
    payload = deepcopy(job["payload"])
    payload["upstream_pin"]["script_version"] = "2026.12.10.1"
    job = seal("job.v1", payload, b"fixture-key")
    evidence = run_fixture(Service(tmp_path / "receiver"), job, key=b"fixture-key")
    assert evidence["payload"]["upstream_pin"] == payload["upstream_pin"]
    assert verify_evidence(job, evidence["payload"]) == "verified"


def test_arc_after_digest_accepts_equivalent_native_angle_spelling(tmp_path):
    from test_native_edits import ARC, patch

    _, _, host, _, cap = operation(tmp_path / "b")
    curved = patch(cap, arcs=[dict(ARC, start_angle=-0.0, end_angle=180.0)])
    a = Service(tmp_path / "a")
    job = a.bundle_native_export("arc", cap, curved)["job"]
    result = run_job(host, job, BOARD)
    assert result["payload"]["status"] == "COMPLETED"
    assert a.bundle_evidence_import(result)["advanced"]


def test_fixture_precondition_failure_is_durable(tmp_path, board, task):
    from eda_ai_agent.exchange import run_fixture

    a = Service(tmp_path / "a")
    a.init(board)
    patch = a.propose(task)["candidate"]
    job = a.export_bundle(patch)["payload"]["job"]
    b = Service(tmp_path / "b")
    changed = dict(board, revision=5)
    b.init(changed)
    stopped = run_fixture(b, job)
    assert stopped["payload"]["steps"][-1]["error"]["code"] == "STALE_SNAPSHOT"
    assert stopped["payload"]["status"] == "STOPPED" and b.snapshot()["board"] == changed
    assert run_fixture(b, job) == stopped
    assert not a.bundle_evidence_import(stopped)["advanced"]


def test_live_pin_failure_precedes_writes(tmp_path):
    _, peer, _, host, job = exchange(tmp_path)
    peer.fail_next("application.ping", "version_mismatch")
    outcome = run_job(host, job, BOARD)["payload"]
    assert outcome["status"] == "STOPPED"
    assert outcome["steps"][-1]["error"]["code"] == "VERSION_MISMATCH"
    assert not any(e["phase"] == "REQUEST" for e in records(host))


def test_a_export_refuses_ineligible_native_edit(tmp_path):
    svc, _, _, _, _ = exchange(tmp_path)
    _, _, _, patch, cap = operation(tmp_path / "other")
    patch["add_tracks"] = [dict(patch["add_tracks"][0], locked=True)]
    refused("OUT_OF_SCOPE", svc.bundle_native_export, "invalid", cap, patch)
    assert len(list((svc.root / "exported-jobs").iterdir())) == 1


@pytest.mark.parametrize(
    "action,code,check,outcome",
    [
        ("patch", "READBACK_MISMATCH", "native_readback", "FAIL"),
        ("verify", "STALE_SNAPSHOT", "native_readback", "FAIL"),
        ("patch", "CAPTURE_INCOMPLETE", "native_readback", "UNKNOWN"),
        ("reopen", "REOPEN_MISMATCH", "save_reload", "FAIL"),
    ],
)
def test_job_postcheck_overrules_native_success(tmp_path, monkeypatch, action, code, check, outcome):
    from eda_ai_agent.errors import EdaError
    from eda_ai_agent.job_evidence import reporting

    svc, peer, _, host, job = exchange(tmp_path, durability="save_and_reopen")
    tx = host.transactions
    original = tx._run_locked

    async def run(native_action, *args, **kwargs):
        result = await original(native_action, *args, **kwargs)
        if native_action == action:
            assert result["ok"]

            if action == "reopen":
                peer.walk_cap = 1
                return result
            observe = tx.observe

            async def observation():
                if code == "CAPTURE_INCOMPLETE":
                    raise EdaError(code, "Missing post-write capture")
                cap = await observe()
                if code == "STALE_SNAPSHOT":
                    cap["fingerprint"] = "f" * 64
                else:
                    cap["board"]["tracks"] = []
                return cap

            monkeypatch.setattr(tx, "observe", observation)
        return result

    monkeypatch.setattr(tx, "_run_locked", run)
    evidence = run_job(host, job, BOARD)
    steps = evidence["payload"]["steps"]
    failed = steps[-1]
    assert failed["status"] == "REJECTED" and failed["error"]["code"] == code
    assert failed["receipt"]["ok"] is False and failed["receipt"]["status"] == "REJECTED"
    assert reporting("owned_altium", steps)[check] == outcome
    assert not svc.bundle_evidence_import(evidence)["advanced"]


@pytest.mark.parametrize("status", ["REJECTED", "IN_DOUBT"])
def test_rejected_step_cannot_promote_pass(status):
    from eda_ai_agent.contracts import check_report
    from eda_ai_agent.job_evidence import reporting

    receipt = {"checks": check_report({"native_readback": "PASS"}, "native")}
    assert (
        reporting("owned_altium", [{"status": status, "receipt": receipt}])["native_readback"] != "PASS"
    )


def test_exported_inspection_survives_ambient_workspace(tmp_path):
    svc, _, _, host, job = exchange(tmp_path, planned=True)
    board = svc.snapshot()["board"]
    ambient = Service(tmp_path / "b")
    ambient.init(board)
    spec = example_plan(board)
    ambient.plan_create(dict(spec, id="other", connections=spec["connections"][:1], order=["a"]))
    e = run_job(host, job, BOARD)
    assert e["payload"]["status"] == "COMPLETED", e["payload"]["steps"][-1]
    assert svc.bundle_evidence_import(e)["advanced"]


def test_job_and_evidence_hmac_domain(tmp_path):
    import hmac
    from eda_ai_agent.jobs import unseal
    from eda_ai_agent.storage import canonical

    _, _, _, host, job = exchange(tmp_path)
    evidence = run_job(host, job, BOARD)
    for envelope in (job, evidence):
        name = envelope["schema"].removeprefix("eda-ai-agent.")
        signed = seal(name, envelope["payload"], b"shared")
        expected = hmac.digest(b"shared", canonical([signed["schema"], signed["payload"]]), "sha256").hex()
        assert signed["hmac_sha256"] == expected
        for domain in (None, evidence["schema"] if name == "job.v1" else job["schema"]):
            data = signed["payload"] if domain is None else [domain, signed["payload"]]
            signed["hmac_sha256"] = hmac.digest(b"shared", canonical(data), "sha256").hex()
            refused("HMAC_MISMATCH", unseal, name, signed, b"shared")


@pytest.fixture(scope="module")
def durable_exchange(tmp_path_factory):
    return exchange(tmp_path_factory.mktemp("durable-exchange"), planned=True, durability="save_and_reopen")


@pytest.fixture(scope="module")
def durable_evidence(durable_exchange):
    _, peer, _, host, job = durable_exchange
    peer.drc_runs.extend(dict(warnings=i) for i in range(4))
    return run_job(host, job, BOARD, include_reports=True)


@pytest.mark.parametrize(
    "change",
    [
        "reopen_observations",
        "reopen_fingerprint",
        "reopen_receipt",
        "reopen_pairs",
        "reopen_raw",
        "refused_walk",
        "absolute_archive",
        "baseline_archive",
        "post_archive",
        "disk",
        "ack",
        "readback_digest",
        "protected_digest",
        "raw_walk",
        "batch_response",
        "html_counts",
        "row_override",
        "save_checks",
        "absolute_missing",
        "baseline_missing",
        "rule_coverage",
        "delta",
        "observed_board",
    ],
)
def test_import_rechecks_proof_before_advancing(tmp_path, durable_exchange, durable_evidence, change):
    from shutil import copytree
    from eda_ai_agent.job_evidence import reporting
    from eda_ai_agent.errors import EdaError

    svc = Service(copytree(durable_exchange[0].root, tmp_path / "a"))
    envelope = deepcopy(durable_evidence)
    e = envelope["payload"]
    apply, verify, drc, save, reopen = e["steps"][2:7]
    proof = reopen["verification"]["reopen"]
    if change in ("reopen_observations", "reopen_fingerprint"):
        proof["fingerprint"] = "0" * 64
    if change == "reopen_observations":
        proof["connectivity"].update(status="FAIL", shorts=[{"nets": ["SIGNAL", "GND"]}])
        proof["pairs"]["missing"] = [["U1.1", "U2.1"]]
    elif change == "refused_walk":
        proof["connectivity"]["walks"][0]["response"]["success"] = False
    elif change == "reopen_receipt":
        reopen["receipt"]["after_fingerprint"] = "0" * 64
    elif change == "reopen_pairs":
        proof["pairs"]["missing"] = proof["pairs"]["required"]
    elif change in ("reopen_raw", "raw_walk"):
        conn = (
            proof["connectivity"]
            if change == "reopen_raw"
            else verify["verification"]["post"]["connectivity"]
        )
        conn["walks"][0]["response"]["capped"] = True
    elif change in ("absolute_archive", "baseline_archive", "post_archive"):
        run = (
            drc["verification"]
            if change == "absolute_archive"
            else apply["verification"][change.split("_")[0]]
        )
        run["drc"].pop("archive")
    elif change in ("absolute_missing", "baseline_missing"):
        runs = (
            [drc["verification"]]
            if change == "absolute_missing"
            else [r["verification"]["baseline"] for r in (apply, verify)]
        )
        for run in runs:
            run["drc"].pop("archive", None)
        assert len(e["reports"]) == 4
        e["reports"] = [r for r in e["reports"] if r["sha256"] != runs[0]["drc"]["sha256"]]
    elif change == "rule_coverage":
        verify["verification"]["post"]["drc"]["checked_rules"].pop()
    elif change == "delta":
        verify["verification"]["violation_delta"]["new_on_touched_net"] = [0]
    elif change == "observed_board":
        drc["verification"]["observed_board_digest"] = "0" * 64
    elif change == "disk":
        save["verification"]["disk"]["size"] += 1
    elif change == "ack":
        e["journal"].remove(next(x for x in e["journal"] if x["phase"] == "ACK"))
    elif change == "readback_digest":
        next(x for x in e["journal"] if x["phase"] == "READBACK_VERIFIED")["board_digest"] = "0" * 64
    elif change == "protected_digest":
        verify["verification"]["protected_geometry"].update(before_digest="x", after_digest="x")
    elif change == "batch_response":
        drc["verification"]["drc"]["response"]["drc_confirmed"] = False
    elif change == "html_counts":
        drc["verification"]["drc"]["counts"]["warnings"] += 1
    elif change == "row_override":
        verify["checks"] = deepcopy(reopen["checks"])
    elif change == "save_checks":
        save["checks"] = deepcopy(reopen["checks"])
    for row in e["steps"]:
        if row.get("verification"):
            outcome = next(
                x
                for x in e["journal"]
                if x.get("operation_id") == row["receipt"]["operation_id"] and x["phase"] == "OUTCOME"
            )
            if "verification_sha256" in outcome:
                outcome["verification_sha256"] = digest(row["verification"])
            outcome["receipt_sha256"] = digest(row["receipt"])
    baseline = next(ev for ev in e["journal"] if ev["phase"] == "BASELINE_CHECKS")
    baseline["observation_sha256"] = digest(apply["verification"]["baseline"])
    for event, row in zip((x for x in e["journal"] if x["phase"] == "JOB_STEP"), e["steps"]):
        event["step_sha256"] = digest(row)
    e["reporting"] = reporting(e["backend"], e["steps"])
    envelope["sha256"] = digest(e)
    before = svc.file.read_bytes()
    with pytest.raises(EdaError):
        svc.bundle_evidence_import(envelope)
    assert svc.file.read_bytes() == before


def test_duplicate_key_in_native_journal_is_rejected(tmp_path):
    _, _, _, host, _ = exchange(tmp_path)
    journal = host.transactions.journal
    event = json.dumps(dict(sequence=1, phase="A", document=journal.document)).replace(
        '"A"', '"B","phase":"A"'
    )
    journal.path.write_text(event + "\n")

    def read():
        with journal.locked():
            pass

    refused("JOURNAL_DAMAGED", read)


def test_multi_step_import_across_reopened_address_change(tmp_path):
    from eda_ai_agent.altium.native_executor import MachineBExecutor
    from test_native_edits import setup, patch, TRACK, VIA

    _, adapter, cap = setup(path=BOARD, vias=True)
    host = MachineBExecutor(adapter, tmp_path / "b")
    a = Service(tmp_path / "a")
    edit = patch(cap, tracks=[TRACK], vias=[VIA])
    job = a.bundle_native_export("track-via", cap, edit, durability="save_and_reopen")["job"]
    evidence = run_job(host, job, BOARD)
    e = evidence["payload"]
    assert e["status"] == "COMPLETED", e["steps"][-1]
    verified = [ev for ev in e["journal"] if ev["phase"] == "STEP_VERIFIED"]
    assert [ev["index"] for ev in verified] == [0, 1]
    assert verified[-1]["board_digest"] != digest(e["after"]["board"])
    assert a.bundle_evidence_import(evidence)["advanced"]


def test_readback_only_import_replays_native_ack(tmp_path):
    svc, peer, _, host, job = exchange(tmp_path, planned=True)
    peer.walk_cap = 1
    envelope = run_job(host, job, BOARD)
    e = envelope["payload"]
    assert e["steps"][-1]["status"] == "READBACK_VERIFIED"
    ack = next(ev for ev in e["journal"] if ev["phase"] == "ACK")
    ack["reply"]["created"] = 0
    envelope["sha256"] = digest(e)
    refused("INVALID_EVIDENCE", svc.bundle_evidence_import, envelope)
    assert svc.plan_status("job")["plan"]["connections"][0]["status"] == "proposed"


def test_incomplete_apply_then_lost_postcheck_has_terminal_receipt(tmp_path, monkeypatch):
    from eda_ai_agent.errors import EdaError

    svc, peer, _, host, job = exchange(tmp_path, planned=True)
    peer.walk_cap = 1
    tx = host.transactions
    original = tx._run_locked

    async def unavailable():
        raise EdaError("CAPTURE_INCOMPLETE", "Lost post-step capture")

    async def run(*args, **kwargs):
        result = await original(*args, **kwargs)
        assert result["status"] == "READBACK_VERIFIED"
        monkeypatch.setattr(tx, "observe", unavailable)
        return result

    monkeypatch.setattr(tx, "_run_locked", run)
    evidence = run_job(host, job, BOARD)
    row = evidence["payload"]["steps"][-1]
    assert row["receipt"]["status"] == row["status"] == "REJECTED"
    assert evidence["payload"]["reporting"]["native_readback"] == "UNKNOWN"
    assert not svc.bundle_evidence_import(evidence)["advanced"]


@pytest.mark.parametrize("change", ["ok", "revision", "journal"])
def test_fixture_import_binds_apply_receipt_and_replays_checks(tmp_path, board, task, change):
    from eda_ai_agent.exchange import run_fixture

    svc = Service(tmp_path / "a")
    svc.init(board)
    patch = svc.propose(task)["candidate"]
    job = svc.export_bundle(patch)["payload"]["job"]
    evidence = run_fixture(Service(tmp_path / "b"), job)
    e = evidence["payload"]
    receipt = e["steps"][2]["receipt"]
    if change == "journal":
        e["journal"].clear()
    else:
        if change == "ok":
            receipt["ok"] = False
        else:
            receipt["checks"]["checks"][0]["source_revision"] = "wrong-revision"
        e["journal"][0]["receipt_sha256"] = digest(receipt)
    evidence["sha256"] = digest(e)
    before = svc.file.read_bytes()
    refused("INVALID_EVIDENCE", svc.bundle_evidence_import, evidence)
    assert svc.file.read_bytes() == before


def rehash_observations(envelope):
    e = envelope["payload"]
    ledger = e["journal"]
    for cap in (e["before"], e["after"]):
        cap["raw_capture_digest"] = digest(cap["raw_geometry"])
    for row in e["steps"]:
        r = row.get("receipt", {})
        for event in ledger:
            if event.get("operation_id") != r.get("operation_id"):
                continue
            if event["phase"] == "OUTCOME":
                event["receipt_sha256"] = digest(r)
                if "verification_sha256" in event:
                    event["verification_sha256"] = digest(row["verification"])
            if event["phase"] == "BASELINE_CHECKS":
                event["observation_sha256"] = digest(row["verification"]["baseline"])
    for event, row in zip((x for x in ledger if x["phase"] == "JOB_STEP"), e["steps"]):
        event["step_sha256"] = digest(row)
    envelope["sha256"] = digest(e)


@pytest.mark.parametrize(
    "change",
    [
        "apply_drc_error",
        "verify_drc_error",
        "drc_error",
        "save_failed",
        "save_wrong_board",
        "save_stripped",
        "save_order",
        "foreign",
        "drc_after",
        "save_after",
        "apply_replayed",
        "drc_verification_error",
        "save_verification_status",
    ],
)
def test_import_round_two_regressions(tmp_path, durable_exchange, durable_evidence, change):
    from shutil import copytree
    from eda_ai_agent.errors import EdaError

    svc = Service(copytree(durable_exchange[0].root, tmp_path / "a"))
    envelope = deepcopy(durable_evidence)
    e = envelope["payload"]
    apply, verify, drc, save = e["steps"][2:6]
    ack = next(ev for ev in e["journal"] if ev["phase"] == "ACK" and ev.get("stage") == "save")
    if change.endswith("drc_error"):
        run = {
            "apply_drc_error": apply["verification"]["post"],
            "verify_drc_error": verify["verification"]["post"],
            "drc_error": drc["verification"],
        }[change]
        run["drc"]["response"].update(success=False, error={"code": "DRC_ABORTED"})
    elif change == "save_failed":
        ack["reply"].update(success=False, error="disk error")
    elif change == "save_wrong_board":
        ack["reply"]["file_path"] = r"C:\evil\other.PcbDoc"
    elif change == "save_stripped":
        ack["reply"] = {"saved": True}
    elif change == "save_order":
        i = e["journal"].index(ack)
        sent = e["journal"][i - 1]
        sent["sequence"], ack["sequence"] = ack["sequence"], sent["sequence"]
        e["journal"][i - 1 : i + 1] = [ack, sent]
    elif change == "foreign":
        e["journal"].append(dict(sequence=9999, operation_id="foreign-op", phase="SENT"))
    elif change.endswith("_after"):
        (save if change == "save_after" else drc)["receipt"]["after_fingerprint"] = "0" * 64
    elif change == "apply_replayed":
        apply["receipt"]["replayed"] = True
    elif change == "drc_verification_error":
        drc["verification"]["error"] = {"code": "BOOM"}
    else:
        save["verification"]["status"] = "FAIL"
    rehash_observations(envelope)
    original = svc.file.read_bytes()
    with pytest.raises(EdaError):
        svc.bundle_evidence_import(envelope)
    assert svc.file.read_bytes() == original


@pytest.mark.parametrize("change", ["foreign", "error"])
def test_fixture_round_two_regressions(tmp_path, board, task, change):
    from eda_ai_agent.exchange import run_fixture
    from eda_ai_agent.errors import EdaError

    svc = Service(tmp_path / "a")
    svc.init(board)
    job = svc.export_bundle(svc.propose(task)["candidate"])["payload"]["job"]
    envelope = run_fixture(Service(tmp_path / "b"), job)
    e = envelope["payload"]
    if change == "foreign":
        e["journal"].append(dict(sequence=9999, operation_id="foreign-op", phase="SENT"))
    else:
        e["steps"][2]["error"] = {"code": "BOOM"}
    envelope["sha256"] = digest(e)
    original = svc.file.read_bytes()
    with pytest.raises(EdaError):
        svc.bundle_evidence_import(envelope)
    assert svc.file.read_bytes() == original


def evidence_leaves(value, path=()):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from evidence_leaves(child, (*path, key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from evidence_leaves(child, (*path, index))
    else:
        yield path, value


def test_every_durable_evidence_leaf_preserves_verified_transition(
    tmp_path, durable_exchange, durable_evidence
):
    from shutil import copytree
    from eda_ai_agent.errors import EdaError

    svc = Service(copytree(durable_exchange[0].root, tmp_path / "a"))
    original = svc.file.read_bytes()
    assert svc.bundle_evidence_import(durable_evidence)["advanced"]
    expected = svc.file.read_bytes()
    svc.file.write_bytes(original)
    wire = json.dumps(durable_evidence)
    for path, old in evidence_leaves(durable_evidence):
        # Decode independently so equal observations in different steps do not
        # share Python objects. Change one actual wire leaf per trial.
        envelope = json.loads(wire)
        parent = envelope
        for key in path[:-1]:
            parent = parent[key]
        if isinstance(old, bool):
            changed = not old
        elif isinstance(old, (int, float)):
            changed = old + 1
        elif isinstance(old, str):
            # Retain the type and length of hashes, IDs and most other strings.
            changed = ("1" if old.startswith("0") else "0") + old[1:]
        else:
            changed = 1
        parent[path[-1]] = changed
        rehash_observations(envelope)
        # A hash that is itself the selected leaf must remain mutated.
        parent[path[-1]] = changed
        if path != ("sha256",):
            envelope["sha256"] = digest(envelope["payload"])
        try:
            result = svc.bundle_evidence_import(envelope)
        except EdaError:
            assert svc.file.read_bytes() == original, path
        else:
            assert result["advanced"] and svc.file.read_bytes() == expected, path
            svc.file.write_bytes(original)


@pytest.mark.parametrize("name", ["evidence.v1", "qualification.v1"])
def test_evidence_schema_closes_every_object(name):
    from eda_ai_agent.contracts import resolve_ref, schema

    visited = set()

    def check(node):
        if isinstance(node, list):
            for item in node:
                check(item)
        elif isinstance(node, dict):
            if node.get("type") == "object":
                assert node.get("additionalProperties") is False, node
            if "$ref" in node and node["$ref"] not in visited:
                visited.add(node["$ref"])
                check(resolve_ref(node["$ref"]))
            for field in node.values():
                check(field)

    check(schema(name))


@pytest.mark.parametrize(
    "path",
    [
        ("before", "board", "native_setup"),
        ("after", "raw_geometry", "sections", "pads", 0, "pads", 0),
        ("steps", 3, "verification", "post", "connectivity", "walks", 0, "response", "objects", 0),
        ("steps", 4, "receipt"),
        ("steps", 5, "verification"),
        ("journal", 0),
    ],
)
def test_closed_evidence_refuses_before_semantic_replay(
    monkeypatch, durable_evidence, durable_exchange, path
):
    from eda_ai_agent import exchange as exchange_module

    envelope = deepcopy(durable_evidence)
    node = envelope["payload"]
    for key in path:
        node = node[key]
    node["unknown_field"] = True
    rehash_observations(envelope)
    monkeypatch.setattr(exchange_module, "verify_evidence", lambda *args: pytest.fail("Reached replay"))
    refused("INVALID_SCHEMA", durable_exchange[0].bundle_evidence_import, envelope)


@pytest.mark.parametrize(
    "scenario", ["simple", "four_layer", "complex", "realistic", "paged", "duplicates"]
)
def test_portable_schema_accepts_supported_native_capture_shapes(scenario):
    import asyncio
    from eda_ai_agent.altium.adapter import AltiumAdapter
    from eda_ai_agent.altium.fake import FakeAltiumTransport
    from eda_ai_agent.contracts import _check, resolve_ref
    from eda_ai_agent.job_import import replay_capture
    from eda_ai_agent.native import capture

    cap = asyncio.run(capture(AltiumAdapter(FakeAltiumTransport(BOARD, scenario=scenario), BOARD)))
    _check(cap, resolve_ref("evidence-types.v1.json#/$defs/normalized-capture"), "capture")
    assert replay_capture(cap["raw_geometry"]) == cap


def test_portable_capture_supports_unavailable_signal_layer_count(durable_evidence):
    from eda_ai_agent.contracts import _check, resolve_ref
    from eda_ai_agent.job_import import replay_capture

    raw = deepcopy(durable_evidence["payload"]["before"]["raw_geometry"])
    # PCB.pas:8790-8794 emits null when LayerStack.SignalLayerCount is unavailable.
    raw["layer_info"]["signal_layer_count"] = None
    cap = replay_capture(raw)
    _check(cap, resolve_ref("evidence-types.v1.json#/$defs/normalized-capture"), "capture")


def test_published_evidence_validates_with_draft_2020_12(durable_evidence):
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource
    from eda_ai_agent.contracts import schema

    documents = [schema(name) for name in ("evidence.v1", "evidence-types.v1", "common")]
    registry = Registry().with_resources((d["$id"], Resource.from_contents(d)) for d in documents)
    for document in documents:
        Draft202012Validator.check_schema(document)
    validator = Draft202012Validator(documents[0], registry=registry)
    validator.validate(durable_evidence)
    changed = deepcopy(durable_evidence)
    changed["payload"]["steps"][5]["verification"]["status"] = "PASS"
    assert not validator.is_valid(changed)


def test_each_capture_reply_is_validated_as_a_live_response(durable_evidence):
    from eda_ai_agent.altium.adapter import CAPTURE_PROBES
    from eda_ai_agent.job_import import replay_capture

    raw = deepcopy(durable_evidence["payload"]["after"]["raw_geometry"])
    replies = [raw["session"]["ping"], raw["stamp_before"], raw["stamp_after"]]
    replies.extend(raw[k] for k in CAPTURE_PROBES)
    replies.extend(raw["rule_properties"].values())
    for pages in (*raw["rows"].values(), *raw["sections"].values()):
        replies.extend(pages)
    for reply in replies:
        reply["success"] = False
        refused("NATIVE_COMMAND_FAILED", replay_capture, raw)
        del reply["success"]

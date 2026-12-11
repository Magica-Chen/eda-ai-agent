import asyncio
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

import pytest

from eda_ai_agent import cli, machine_b
from eda_ai_agent.altium.faults import FaultPlan, InjectedCrash
from eda_ai_agent.altium.native_executor import MachineBExecutor
from eda_ai_agent.altium.qualification_fixtures import fixture_adapter, fixture_patch
from eda_ai_agent.capabilities import COMMANDS
from eda_ai_agent.contracts import structure
from eda_ai_agent.errors import EdaError
from eda_ai_agent.exchange import run_fixture
from eda_ai_agent.job_executor import run_job
from eda_ai_agent.native import capture
from eda_ai_agent.qualification import CASES, DEFERRED, qualify, replay
from eda_ai_agent.service import Service
from eda_ai_agent.storage import digest, exclusive, read_json
from test_planning import example_plan, grant

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import benchmark  # noqa: E402
import test_matrix  # noqa: E402

BOARD = benchmark.BOARD
REGISTRY = {c.name: c for c in COMMANDS if c.state in ("partial", "implemented")}


@pytest.fixture(scope="module")
def campaign(tmp_path_factory):
    return qualify(list(CASES), BOARD, BOARD, tmp_path_factory.mktemp("campaign"), fake=True)


def test_qualification_cli_and_portable_replay(tmp_path, capsys):
    board = r"C:\EDA-tests\tiny_eda_ai_test.PcbDoc"
    evidence = tmp_path / "qualified.json"
    key = tmp_path / "key"
    key.write_bytes(b"test qualify")
    ids = ",".join(CASES)
    assert (
        machine_b.main(
            [
                "qualify",
                "--cases",
                ids,
                "--board",
                board,
                "--ack-board",
                board,
                "--state-dir",
                str(tmp_path / "b"),
                "--contract-fake",
                "--hmac-key",
                str(key),
                "--evidence-out",
                str(evidence),
            ]
        )
        == 0
    )
    output = json.loads(capsys.readouterr().out)
    assert output["backend"] == "contract_fake" and output["release_acceptance"] == "BLOCKED"
    saved = read_json(evidence)
    assert output["evidence_sha256"] == saved["sha256"]
    assert saved["payload"]["report"]["cases"] == output["cases"]
    assert next(c for c in output["cases"] if c["case"] == "B03")["status"] == "SIMULATED_PASS"
    assert (
        cli.main(
            [
                "--workspace",
                str(tmp_path / "a"),
                "bundle",
                "evidence_replay",
                "--evidence",
                str(evidence),
                "--hmac-key",
                str(key),
                "--require-hmac",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["report"]["cases"] == output["cases"]
    assert not (tmp_path / "a").exists()


@pytest.mark.parametrize("case", CASES)
def test_case_observations(campaign, case):
    payload = campaign["payload"]
    row = next(c for c in payload["report"]["cases"] if c["case"] == case)
    data = next(c["data"] for c in payload["observations"] if c["case"] == case)
    if case in DEFERRED:
        assert row["status"] == "DEFERRED" and not data
    else:
        assert data and row["status"] == "SIMULATED_PASS", (row, data.get("code"))
    assert row["visual_inspection"] == "NOT_RUN" and row["instruction"]
    checks = {c["name"]: c["status"] for c in row["checks"]["checks"]}
    assert "PASS" not in checks.values()
    if case == "B10":
        assert checks["native_readback"] == "UNKNOWN" and data["classification"] == "APPLIED"
    if case == "B12":
        assert checks["save_reload"] == "UNKNOWN"
    if case == "B13":
        assert checks["native_drc"] in ("NOT_RUN", "FAIL")
    if case in ("B06", "B09", "B14"):
        assert data["code"] in ("PROTECTED_OBJECT", "STALE_SNAPSHOT", "UNSUPPORTED_CONSTRAINT")


@pytest.mark.parametrize(
    "change",
    ["release", "outcome", "receipt", "save", "recovery", "refusal", "frontend", "deleted", "foreign"],
)
def test_tampered_qualification_refused(campaign, change, tmp_path):
    e = deepcopy(campaign)
    p = e["payload"]
    rows = {r["case"]: r["data"] for r in p["observations"]}
    if change == "release":
        p["report"]["release_acceptance"] = "INCOMPLETE"
    elif change == "outcome":
        next(c for c in p["report"]["cases"][12]["checks"]["checks"] if c["name"] == "native_drc")[
            "status"
        ] = "PASS"
    elif change in ("receipt", "save"):
        job = rows["B12"]["evidence"]
        if change == "save":
            next(
                ev for ev in job["payload"]["journal"] if ev.get("stage") == "save" and ev["phase"] == "ACK"
            )["reply"]["file_path"] = r"C:\other.PcbDoc"
        else:
            job["payload"]["steps"][2]["receipt"]["after_fingerprint"] = "0" * 64
        job["sha256"] = digest(job["payload"])
    elif change == "recovery":
        rows["B10"]["journal"].pop(5)
    elif change == "refusal":
        rows["B01"]["events"][-1]["raw"]["file_path"] = BOARD
    elif change == "frontend":
        rows["B19"]["replies"]["cli"][1]["fingerprint"] = "0" * 64
    elif change == "deleted":
        p["observations"].pop(0)
    else:
        rows["B02"]["raw"]["session"]["board_path"] = r"C:\other.PcbDoc"
    e["sha256"] = digest(p)
    with pytest.raises(EdaError):
        Service(tmp_path).bundle_evidence_replay(e)


def test_incomplete_replay_input(tmp_path, capsys):
    path = tmp_path / "truncated.json"
    path.write_text('{"schema":')
    assert (
        cli.main(["--workspace", str(tmp_path / "a"), "bundle", "evidence_replay", "--evidence", str(path)])
        == 2
    )
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "INVALID_FILE"
    assert not (tmp_path / "a").exists()


def test_deferred_and_operator_setup_are_noninteractive(monkeypatch, tmp_path):
    import eda_ai_agent.native as native

    peer, adapter = fixture_adapter("B03", BOARD)
    monkeypatch.setattr(native, "open_adapter", lambda *args: adapter)
    monkeypatch.setattr("builtins.input", lambda *args: pytest.fail("unexpected operator prompt"))
    assert all(
        c["status"] == "DEFERRED"
        for c in qualify(list(DEFERRED), BOARD, BOARD, tmp_path)["payload"]["report"]["cases"]
    )
    ids = ["B01", "B10", "B11", "B13"]
    report = qualify(ids, BOARD, BOARD, tmp_path, checkout="configured")["payload"]["report"]
    assert all(c["status"] == "NOT_RUN" and "--operator-step" in c["instruction"] for c in report["cases"])
    assert not peer.calls
    with pytest.raises(EdaError, match="Acknowledge"):
        qualify(["B03"], BOARD, r"C:\other.PcbDoc", tmp_path, fake=True)


def test_fake_qualification_requires_a_windows_absolute_board(tmp_path):
    board = "/EDA-tests/tiny_eda_ai_test.PcbDoc"
    with pytest.raises(EdaError) as refused:
        qualify(["B03"], board, board, tmp_path, fake=True)
    assert refused.value.code in {"BOARD_ACK_REQUIRED", "INVALID_NATIVE_PARAMS"}


@pytest.mark.parametrize("case", benchmark.SUITE["cases"], ids=lambda c: c["id"])
@pytest.mark.parametrize("algorithm", ["astar", "dijkstra"])
def test_adversarial_fixture(tmp_path, case, algorithm):
    r = benchmark.run_case(case, algorithm, tmp_path)
    assert (r["outcome"], r["code"]) == (case["expected"]["outcome"], case["expected"].get("code"))
    if case["id"] == "competing-nets":
        assert r["connections_completed"] == 1 and r["existing_connectivity"] == "PASS"
        assert r["target_connectivity"] == "FAIL"
    if "observed_tracks" in case["expected"]:
        assert r["observed_track_count"] == case["expected"]["observed_tracks"]
    if r["outcome"] == "solved":
        assert r["wire_length"] > 0 and r["target_connectivity"] == "PASS"
    assert len(r["determinism_hash"]) == 64


def test_benchmark_summary_and_determinism(tmp_path):
    r = benchmark.benchmark()
    row = next(c for c in benchmark.SUITE["cases"] if c["id"] == "ordinary-signal")
    assert (
        benchmark.run_case(row, "astar", tmp_path)["determinism_hash"] == r["rows"][0]["determinism_hash"]
    )
    assert all(counts["unsupported"] == 1 and counts["in-doubt"] for counts in r["counts"].values())
    assert r["budgets"] == benchmark.SUITE["budgets"]
    assert "protected_geometry | supported_constraints | target_connectivity" in benchmark.markdown(r)


@pytest.mark.parametrize("command", COMMANDS, ids=lambda c: c.name)
def test_command_refusal(command, tmp_path):
    result = Service(tmp_path).execute(command, {"undeclared_argument": True})
    structure("error.v1", result)
    if command.effect == "native_write":
        expected = "NATIVE_EXECUTOR_REQUIRED"
    elif command.state in ("implemented", "partial"):
        expected = "INVALID_SCHEMA"
    else:
        expected = "UNSUPPORTED"
    assert result["error"]["code"] == expected
    assert not (tmp_path / "state.json").exists()


BUSY = [
    name
    for name, c in REGISTRY.items()
    if test_matrix.selectors(c)[2].endswith(f"workspace_writer_contention[{name}]")
]


@pytest.mark.parametrize("name", BUSY)
def test_workspace_writer_contention(name, tmp_path, board, task):
    svc = Service(tmp_path / "a")
    svc.init(board)
    patch = svc.propose(task)["candidate"]
    args = {
        "init": dict(board=board),
        "decision": dict(summary="Route the signal."),
        "plan.create": dict(plan=example_plan(board)),
        "plan.reserve": dict(
            plan_id="job",
            reservation=dict(
                id="lane",
                owner="a",
                layers=["Top"],
                polygon=[[100, 100], [300, 100], [300, 300], [100, 300]],
            ),
        ),
        "plan.release": dict(plan_id="job", reservation_id="lane"),
        "plan.authorize": dict(plan_id="job", authorization=grant(board)),
        "plan.record": dict(plan_id="job", connection_id="a", skip_reason="fixture"),
        "checkpoint.create": {},
        "checkpoint.restore": dict(
            checkpoint_id=svc.checkpoint()["checkpoint_id"], expected_fingerprint=digest(board)
        ),
        "route.repair_propose": dict(plan_id="job", connection_id="a", authorization_id="local", task=task),
        "route.apply": dict(patch=patch),
        "bundle.export": dict(patch=patch),
    }
    if name == "bundle.native_export":
        _, adapter = fixture_adapter("B03", BOARD)
        cap = asyncio.run(capture(adapter))
        args[name] = dict(job_id="busy", capture=cap, patch=fixture_patch("B03", cap))
    original = svc.file.read_bytes()
    with exclusive(svc.root):
        r = svc.execute(REGISTRY[name], args[name])
    assert r["error"]["code"] == "BUSY_OR_RECOVERY_REQUIRED", r
    assert svc.file.read_bytes() == original


def test_fixture_replay_lock(tmp_path, service, task):
    bundle = service.export_bundle(service.propose(task)["candidate"])
    with exclusive(service.root), pytest.raises(EdaError, match="locked"):
        service.run_bundle(bundle)


def test_evidence_import_lock(tmp_path, service, task):
    job = service.export_bundle(service.propose(task)["candidate"])["payload"]["job"]
    evidence = run_fixture(Service(tmp_path / "b"), job)
    with exclusive(service.root), pytest.raises(EdaError, match="locked"):
        service.bundle_evidence_import(evidence)
    original = service.file.read_bytes()
    assert service.bundle_evidence_replay(evidence)["report"]["proof"] == "verified"
    assert service.file.read_bytes() == original


@pytest.mark.parametrize("action", ["resolve", "reconcile"])
def test_recovery_writer_contention(tmp_path, action):
    _, adapter = fixture_adapter("B03", BOARD)
    host = MachineBExecutor(adapter, tmp_path)
    with host.transactions.journal.locked(), pytest.raises(EdaError, match="executor"):
        if action == "resolve":
            host.native_resolve("pending", BOARD, "inspected")
        else:
            host.native_reconcile("pending")


# Every distinct durable boundary of an eight-step A15 job, including A06 ownership.
PHASES = """JOB_REQUEST JOB_STEP JOB_OUTCOME LEASE_ACQUIRED CLAIM_REQUEST REQUEST CHECKPOINT_REQUEST PREPARED
BASELINE_CHECKS STEP_PREPARED SENT ACK STEP_VERIFIED READBACK_VERIFIED CHECK_REPORT NATIVE_CHECKED ACCEPTED
OUTCOME RELEASE_REQUEST RELEASED LEASE_RELEASED""".split()


@pytest.mark.parametrize("phase", PHASES)
def test_journal_transition_crash(tmp_path, phase):
    peer, adapter = fixture_adapter("B03", BOARD)
    cap = asyncio.run(capture(adapter))
    patch = fixture_patch("B03", cap)
    job = Service(tmp_path / "a").bundle_native_export("crash", cap, patch, "save_and_reopen")["job"]
    faults = FaultPlan(crash_after=phase)
    faults.attach(peer)
    host = MachineBExecutor(adapter, tmp_path / "b", journal_io=faults)
    with pytest.raises(InjectedCrash, match=phase):
        run_job(host, job, BOARD)
    before = host.transactions.journal.path.read_bytes()
    assert json.loads(before.splitlines()[-1])["phase"] == phase
    writes = sum(verb == "rows.create_rows" for verb, *_ in peer.calls)
    if phase == "JOB_OUTCOME":
        assert run_job(host, job, BOARD)["payload"]["status"] == "COMPLETED"
    else:
        with pytest.raises(EdaError) as stopped:
            run_job(host, job, BOARD)
        assert stopped.value.code in {"JOB_IN_DOUBT", "DOCUMENT_IN_DOUBT"}
    assert writes == sum(verb == "rows.create_rows" for verb, *_ in peer.calls)
    assert before == host.transactions.journal.path.read_bytes()


def test_registry_coverage_document():
    assert (ROOT / "docs/TEST_MATRIX.md").read_text() == test_matrix.render()
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    selectors = result.stdout.splitlines()
    for features, cells in test_matrix.matrix().values():
        for cell in cells:
            assert (
                cell.startswith("N/A — ")
                and len(cell) > 25
                or any(s == cell or s.startswith(cell + "[") for s in selectors)
            ), cell


def test_crash_in_repeated_journal_phases(tmp_path):
    """Interrupt each occurrence, including close, open and activate SENT records."""

    def run_at(root, sequence=None):
        peer, adapter = fixture_adapter("B03", BOARD)
        cap = asyncio.run(capture(adapter))
        plan = FaultPlan(crash_after=sequence)
        plan.attach(peer)
        host = MachineBExecutor(adapter, root / "b", journal_io=plan)
        job = Service(root / "a").bundle_native_export(
            "repeat", cap, fixture_patch("B03", cap), "save_and_reopen"
        )["job"]
        if sequence is None:
            run_job(host, job, BOARD)
        else:
            with pytest.raises(InjectedCrash):
                run_job(host, job, BOARD)
            count = len(peer.rows["track"])
            try:
                r = run_job(host, job, BOARD)
                assert r["payload"]["status"] == "COMPLETED"
            except EdaError as exc:
                assert exc.code in {"JOB_IN_DOUBT", "DOCUMENT_IN_DOUBT"}
            assert len(peer.rows["track"]) == count
        return [json.loads(line) for line in host.transactions.journal.path.read_bytes().splitlines()]

    reference = run_at(tmp_path / "control")
    assert set(PHASES) == {e["phase"] for e in reference}
    seen = set()
    for event in reference:
        if event["phase"] in seen:
            seq = event["sequence"]
            actual = run_at(tmp_path / str(seq), seq)[-1]
            assert (actual["sequence"], actual["phase"]) == (seq, event["phase"])
        seen.add(event["phase"])


def test_operator_cases_use_bound_adapter_and_external_job(monkeypatch, tmp_path):
    from eda_ai_agent import native

    peer, adapter = fixture_adapter("B20", BOARD)
    monkeypatch.setattr(native, "open_adapter", lambda *args: adapter)
    cap = asyncio.run(capture(adapter))
    a = Service(tmp_path / "machine-a")
    job = a.bundle_native_export("from-a", cap, fixture_patch("B20", cap), durability="save_and_reopen")[
        "job"
    ]
    inputs = tmp_path / "input"
    inputs.mkdir()
    (inputs / "B20.job.json").write_text(json.dumps(job))
    envelope = qualify(
        ["B20"], BOARD, BOARD, tmp_path / "machine-b", checkout="configured", case_dir=inputs
    )
    result = replay(envelope)
    assert result["cases"][0]["status"] == "SIMULATED_PASS" and result["release_acceptance"] == "BLOCKED"
    exchange = envelope["payload"]["observations"][0]["data"]
    assert any(s["action"] == "reopen" for s in exchange["evidence"]["payload"]["steps"])
    assert (
        next(c for c in result["cases"][0]["checks"]["checks"] if c["name"] == "save_reload")["status"]
        == "UNKNOWN"
    )
    assert exchange["job"] == job
    assert a.bundle_evidence_replay(exchange["evidence"])["report"]["proof"] == "verified"
    assert not a.file.exists()

    # With a functioning DRC, the negative case must fail. A new run below
    # exercises a lost native DRC response with independently archived HTML.
    def drc_case():
        e = qualify(["B13"], BOARD, BOARD, tmp_path / "machine-b", checkout="configured", armed=["B13"])
        return replay(e)["cases"][0]

    assert drc_case()["status"] == "FAIL"
    peer.fail_next("pcb.run_drc", "lost_response")
    failed = drc_case()
    assert failed["status"] == "SIMULATED_PASS"
    assert next(c for c in failed["checks"]["checks"] if c["name"] == "native_drc")["status"] == "NOT_RUN"
    peer.fail_next("application.ping", "version_mismatch")
    mismatch = qualify(["B01"], BOARD, BOARD, tmp_path / "machine-b", checkout="configured", armed=["B01"])
    assert replay(mismatch)["cases"][0]["status"] == "SIMULATED_PASS"


def test_qualification_default_output_and_collision(tmp_path, capsys, monkeypatch):
    args = [
        "qualify",
        "--cases",
        "B15",
        "--board",
        BOARD,
        "--ack-board",
        BOARD,
        "--state-dir",
        str(tmp_path),
        "--contract-fake",
    ]
    assert machine_b.main(args) == 0
    issued = json.loads(capsys.readouterr().out)
    assert read_json(issued["evidence_file"])["sha256"] == issued["evidence_sha256"]
    dest = tmp_path / "race"
    publish = machine_b.atomic_json

    def race(path, value, **kw):
        path.write_bytes(b"earlier evidence")
        return publish(path, value, **kw)

    monkeypatch.setattr(machine_b, "atomic_json", race)
    assert machine_b.main([*args, "--evidence-out", str(dest)]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "INVALID_FILE"
    assert dest.read_bytes() == b"earlier evidence"


def test_fixture_command_lifecycle(tmp_path, board, task):
    svc = Service(tmp_path)
    assert svc.upgrade(read_json(ROOT / "examples/board.v1.json"))["document"] == board
    assert svc.init(board)["fingerprint"] == svc.snapshot()["fingerprint"] == digest(board)
    patch = svc.propose(task)["candidate"]
    assert svc.preview(patch)["applied"] is False
    patch["base_fingerprint"] = "0" * 64
    with pytest.raises(EdaError) as refused:
        svc.preview(patch)
    assert refused.value.code == "STALE_SNAPSHOT"


def test_registered_search_algorithms(service, task):
    candidates = [service.propose(task, algorithm=a)["candidate"] for a in ("astar", "dijkstra")]
    assert all(c["add_tracks"] for c in candidates)
    assert candidates[0]["evidence"]["search_cost"] == candidates[1]["evidence"]["search_cost"]


@pytest.mark.parametrize("name", ["native.capture", "native.session"])
def test_native_probe_fault(tmp_path, monkeypatch, name):
    peer, adapter = fixture_adapter("B03", BOARD)
    svc = Service(tmp_path, upstream_checkout="configured", board_path=BOARD)
    monkeypatch.setattr(svc, "_native_adapter", lambda: adapter)
    if name == "native.capture":
        peer.fail_next("pcb.get_layout_model", "lost_response")
        code = "IN_DOUBT"
    else:
        peer.fail_next("application.ping", "version_mismatch")
        code = "VERSION_MISMATCH"
    assert svc.execute(REGISTRY[name], {})["error"]["code"] == code


def test_missing_replay_export(service, task, tmp_path):
    job = service.bundle_export(service.propose(task)["candidate"])["bundle"]["payload"]["job"]
    evidence = run_fixture(Service(tmp_path / "b"), job)
    with pytest.raises(EdaError) as caught:
        Service(tmp_path / "unknown").bundle_evidence_replay(evidence)
    assert caught.value.code == "JOB_MISMATCH"


@pytest.mark.parametrize("legacy", [False, True])
def test_planned_fixture_replays_after_import(tmp_path, service, task, board, legacy):
    from shutil import copytree

    spec = example_plan(board)
    service.plan_create(dict(spec, connections=spec["connections"][:1], order=["a"]))
    patch = service.propose(task)["candidate"]
    job = service.bundle_export(patch)["bundle"]["payload"]["job"]
    if legacy:
        from eda_ai_agent.exchange import exported_path
        from eda_ai_agent.jobs import seal
        from eda_ai_agent.storage import atomic_json

        payload = dict(job["payload"])
        del payload["plans"]
        job = seal("job.v1", payload)
        atomic_json(exported_path(service, job["payload"]["job_id"]), job)
    worker = Service(copytree(service.root, tmp_path / "worker"))
    evidence = run_fixture(worker, job)
    before = service.bundle_evidence_replay(evidence)
    assert before["report"]["proof"] == "verified"
    assert service.bundle_evidence_import(evidence)["advanced"]
    assert service.plan_status("job")["plan"]["connections"][0]["status"] == "verified"
    original = service.file.read_bytes()
    assert service.bundle_evidence_replay(evidence) == before
    assert service.file.read_bytes() == original


def test_stopped_checks_replay_in_job_and_qualification(tmp_path):
    from test_native_verification import marker
    from eda_ai_agent.qualification import report

    peer, adapter = fixture_adapter("B03", BOARD)
    cap = asyncio.run(capture(adapter))
    svc = Service(tmp_path / "a")
    job = svc.bundle_native_export("failed-drc", cap, fixture_patch("B03", cap))["job"]
    peer.drc_runs.extend([{"violations": [marker()]}] * 4)
    evidence = run_job(MachineBExecutor(adapter, tmp_path / "b"), job, BOARD, include_reports=True)
    e = evidence["payload"]
    assert e["status"] == "STOPPED" and e["steps"][-1]["action"] == "drc"
    assert e["reporting"]["native_drc"] == "FAIL"
    stopped = svc.bundle_evidence_replay(evidence)["report"]
    assert stopped["proof"] is None and stopped["reporting"]["native_drc"] == "FAIL"
    assert "PASS" not in stopped["reporting"].values()
    p = dict(
        cases=["B03"],
        board=BOARD,
        backend="contract_fake",
        observations=[dict(case="B03", data=dict(job=job, evidence=evidence))],
    )
    p["report"] = report(p, None)
    row = replay(dict(schema="eda-ai-agent.qualification.v1", payload=p, sha256=digest(p)))["cases"][0]
    assert row["status"] == "FAIL"
    assert next(c["status"] for c in row["checks"]["checks"] if c["name"] == "native_drc") == "FAIL"


def single_case(campaign, case):
    p = campaign["payload"]
    return deepcopy(
        dict(
            backend=p["backend"],
            board=p["board"],
            cases=[case],
            observations=[next(r for r in p["observations"] if r["case"] == case)],
            report=dict(p["report"], cases=[next(r for r in p["report"]["cases"] if r["case"] == case)]),
        )
    )


def rehash_case(p):
    obs = p["observations"][0]
    revision = digest([obs["case"], p["board"], obs["data"]])
    for c in p["report"]["cases"][0]["checks"]["checks"]:
        c["source_revision"] = revision
    return dict(schema="eda-ai-agent.qualification.v1", payload=p, sha256=digest(p))


@pytest.mark.parametrize(
    "backend,expected,wrong",
    [("contract_fake", "SIMULATED_PASS", "PASS"), ("pinned_upstream", "PASS", "SIMULATED_PASS")],
)
def test_replay_binds_success_label_to_backend(backend, expected, wrong):
    from eda_ai_agent.jobs import seal
    from eda_ai_agent.qualification import report

    # B01 succeeds when the adapter detects the mismatched version in this test transcript.
    ping = dict(
        pong=True, altium_version="test", script_version="mismatch", protocol_version=0,
        workspace_dir=r"C:\EDA-tests", backend=backend,
    )
    event = dict(verb="application.ping", params={}, raw=ping)
    observation = dict(case="B01", data=dict(code="VERSION_MISMATCH", events=[event]))
    p = dict(backend=backend, board=BOARD, cases=["B01"], observations=[observation])
    p["report"] = report(p, None)
    assert replay(seal("qualification.v1", p))["cases"][0]["status"] == expected
    p["report"]["cases"][0]["status"] = wrong
    with pytest.raises(EdaError, match="Reported case results differ"):
        replay(seal("qualification.v1", p))


@pytest.mark.parametrize(
    "case,path",
    [
        ("B01", ("events", 0, "raw")),
        ("B01", ("events", 1, "params")),
        ("B11", ("events", -1, "failure", "details")),
        ("B14", ("patch", "task")),
        ("B19", ("replies", "cli", 1)),
        ("B19", ("replies", "mcp", 2, "error", "details")),
        ("B12", ("job", "payload", "steps", 1, "payload", "expected_plan", "steps", 0, "arguments")),
    ],
)
def test_qualification_rejects_extra_keys_before_deriving(campaign, case, path, monkeypatch):
    from eda_ai_agent import qualification

    p = single_case(campaign, case)
    node = p["observations"][0]["data"]
    for k in path:
        node = node[k]
    node["unrecognized"] = "injected"
    monkeypatch.setattr(qualification, "derive", lambda *a: pytest.fail("derived malformed observation"))
    with pytest.raises(EdaError) as refused:
        replay(rehash_case(p))
    assert refused.value.code == "INVALID_SCHEMA"


def test_recovery_checkpoint_is_bound_to_prepared(campaign):
    p = single_case(campaign, "B10")
    data = p["observations"][0]["data"]
    assert data["journal"][2]["checkpoint"] == data["first"]["checkpoint_id"]
    for name in ("first", "retry", "recovered"):
        data[name]["checkpoint_id"] = "invented-checkpoint"
    for event, name in zip((e for e in data["journal"] if e["phase"] == "OUTCOME"), ("first", "recovered")):
        event["receipt_sha256"] = digest(data[name])
    with pytest.raises(EdaError, match="differ"):
        replay(rehash_case(p))


def test_clean_batch_cannot_be_replayed_as_unavailable(tmp_path, monkeypatch):
    from eda_ai_agent import native
    from eda_ai_agent.altium.drc import rule_coverage
    from eda_ai_agent.altium.verification import absolute_checks, report
    from eda_ai_agent.job_import import replay_capture

    _, adapter = fixture_adapter("B13", BOARD)
    monkeypatch.setattr(native, "open_adapter", lambda *args: adapter)
    original = qualify(["B13"], BOARD, BOARD, tmp_path, checkout="configured", armed=["B13"])
    p = original["payload"]
    row = p["report"]["cases"][0]
    assert row["status"] == "FAIL"
    d = p["observations"][0]["data"]
    drc = d["observation"]["drc"]
    assert drc["complete"] and drc["response"]["drc_confirmed"] and drc["before"] != drc["after"]
    del drc["archive"], drc["sha256"]
    d["content"], drc["complete"] = None, False
    cap = replay_capture(d["raw"])
    drc["coverage"] = rule_coverage(cap, drc)
    d["receipt"].update(ok=False, status="REJECTED", checks=report(cap, drc, **absolute_checks(drc)))
    row["status"] = "SIMULATED_PASS"
    for check in row["checks"]["checks"]:
        if check["name"] == "native_drc":
            check["status"] = "NOT_RUN"
        if check["name"] == "required_rule_coverage":
            check["status"] = absolute_checks(drc)["required_rule_coverage"]
    from eda_ai_agent.contracts import check_report

    row["checks"] = check_report({c["name"]: c["status"] for c in row["checks"]["checks"]}, "updated")
    with pytest.raises(EdaError, match="differ"):
        replay(rehash_case(p))


def test_probe_replay_uses_live_abi_parser(monkeypatch):
    from eda_ai_agent.altium import adapter as adapter_module
    from eda_ai_agent.qualification_probes import identity_probe

    peer, adapter = fixture_adapter("B01", BOARD)
    events = []
    assert identity_probe("contract_fake", BOARD, events, peer) == "OK"
    parsed = []
    original = adapter_module.parse_reply

    def parse(key, params, raw, path):
        parsed.append((key, params, raw, path))
        return original(key, params, raw, path)

    monkeypatch.setattr(adapter_module, "parse_reply", parse)
    assert identity_probe("contract_fake", BOARD, events) == "OK"
    assert parsed == [(e["verb"], e["params"], e["raw"], BOARD) for e in events]


@pytest.mark.parametrize("case", CASES)
def test_mutated_qualification_leaves_preserve_derived_statuses(campaign, case):
    import random
    from eda_ai_agent.qualification import JOBS
    from test_jobs import evidence_leaves, rehash_observations

    def statuses(report):
        return (
            report["backend"],
            report["release_acceptance"],
            [
                (
                    row["case"],
                    row["status"],
                    row["visual_inspection"],
                    row["checks"]["status"],
                    [(c["name"], c["status"]) for c in row["checks"]["checks"]],
                )
                for row in report["cases"]
            ],
        )

    original = rehash_case(single_case(campaign, case))
    expected = statuses(replay(original))
    leaves = list(evidence_leaves(original))
    if case in JOBS:
        # A15 traverses every durable evidence leaf. Exercise the enclosing
        # qualification bindings and independently sample each embedded job and proof.
        nested = ("payload", "observations", 0, "data")
        outer = [leaf for leaf in leaves if leaf[0][:4] != nested]
        rng = random.Random(case)
        for field in ("job", "evidence"):
            group = [leaf for leaf in leaves if leaf[0][:5] == (*nested, field)]
            outer.extend(rng.sample(group, min(len(group), 48)))
        leaves = outer
    wire = json.dumps(original)
    for path, old in leaves:
        envelope = json.loads(wire)
        parent = envelope
        for key in path[:-1]:
            parent = parent[key]
        if type(old) is bool:
            changed = not old
        elif isinstance(old, (int, float)):
            changed = old + 1
        elif isinstance(old, str):
            changed = ("1" if old.startswith("0") else "0") + old[1:]
        else:
            changed = 1
        parent[path[-1]] = changed
        p = envelope["payload"]
        data = p["observations"][0]["data"]
        if case in JOBS:
            data["job"]["sha256"] = digest(data["job"]["payload"])
            e = data["evidence"]
            e["payload"]["job_sha256"] = data["job"]["sha256"]
            e["payload"]["journal"][0]["job_sha256"] = data["job"]["sha256"]
            rehash_observations(e)
        if case == "B10":
            for event, name in zip(
                (e for e in data["journal"] if e["phase"] == "OUTCOME"), ("first", "recovered")
            ):
                event["receipt_sha256"] = digest(data[name])
        rehash_case(p)
        parent[path[-1]] = changed
        if path != ("sha256",):
            envelope["sha256"] = digest(p)
        try:
            result = replay(envelope)
        except EdaError:
            continue
        assert statuses(result) == expected, path


@pytest.mark.parametrize(("scenario", "proof"), [
    ("completed", "verified"), ("lost-drc", "applied"), ("violations", None),
])
def test_b20_cli_replays_and_imports_signed_evidence(tmp_path, monkeypatch, capsys, scenario, proof):
    from eda_ai_agent import native
    from eda_ai_agent.storage import atomic_json
    from test_native_verification import marker

    peer, adapter = fixture_adapter("B20", BOARD)
    monkeypatch.setattr(native, "open_adapter", lambda *args: adapter)
    workspace = tmp_path / "issuer"
    key = tmp_path / "operator.key"
    key.write_bytes(b"local B20 test")
    signed = ["--hmac-key", str(key), "--require-hmac"]

    def issuer(command, args, expected_exit=0):
        code = cli.main(["--workspace", str(workspace), "bundle", command, *args, *signed])
        result = json.loads(capsys.readouterr().out)
        assert code == expected_exit, result
        schema = "error.v1" if expected_exit else REGISTRY["bundle." + command].output_id
        return structure(schema, result)

    cap = asyncio.run(capture(adapter))
    atomic_json(tmp_path / "baseline.json", cap)
    atomic_json(tmp_path / "patch.json", fixture_patch("B20", cap))
    issuer("native_export", [
        "--job-id", "b20-roundtrip", "--capture", str(tmp_path / "baseline.json"),
        "--patch", str(tmp_path / "patch.json"), "--out", str(tmp_path / "B20.job.json"),
        "--durability", "save_and_reopen",
    ])
    stopped = scenario != "completed"
    if scenario == "violations":
        peer.drc_runs.extend([{"violations": [marker()]}] * 4)
    elif scenario == "lost-drc":
        peer.fail_next("pcb.run_drc", "lost_response")
    qualification = tmp_path / "campaign.json"
    code = machine_b.main([
        "qualify", "--board", BOARD, "--ack-board", BOARD, "--cases", "B20", "--case-dir", str(tmp_path),
        "--upstream-checkout", "configured", "--state-dir", str(tmp_path / "executor"),
        "--hmac-key", str(key), "--evidence-out", str(qualification),
    ])
    run = json.loads(capsys.readouterr().out)
    assert code == (2 if stopped else 0), run
    assert run["cases"][0]["status"] == ("FAIL" if stopped else "SIMULATED_PASS")
    campaign_args = ["--evidence", str(qualification)]
    assert issuer("evidence_replay", campaign_args)["report"]["cases"] == run["cases"]
    assert issuer("evidence_import", campaign_args, 2)["error"]["code"] == "INVALID_SCHEMA"

    job_evidence = read_json(qualification)["payload"]["observations"][0]["data"]["evidence"]
    evidence_path = tmp_path / "job-evidence.json"
    atomic_json(evidence_path, job_evidence)
    evidence_args = ["--evidence", str(evidence_path)]
    report = issuer("evidence_replay", evidence_args)["report"]
    assert report["status"] == ("STOPPED" if stopped else "COMPLETED")
    assert report["proof"] == proof
    assert not (workspace / "state.json").exists()
    imported = issuer("evidence_import", evidence_args)
    assert imported["status"] == report["status"] and imported["advanced"] is (proof is not None)
    assert (workspace / "state.json").exists() == (proof is not None)

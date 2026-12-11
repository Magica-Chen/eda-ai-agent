"""Disposable-board qualification procedures. Replay is independent of the editor and local journal."""

import asyncio
import base64
import hashlib
import ntpath
from pathlib import Path
from tempfile import mkdtemp
from uuid import uuid4

from .altium.abi import same_path
from .altium.adapter import AltiumAdapter
from .altium.native_edits import check_session, compile_patch
from .altium.native_executor import MachineBExecutor, patch_objects, verify_delta
from .altium.native_readback import verify_step
from .altium.verification import CHECKS, absolute_checks, report as native_report
from .contracts import check_report, structure
from .errors import EdaError, require
from .job_evidence import portable_verification
from .job_executor import run_job
from .job_import import recompile_export, replay_capture, replay_evidence, verify_run
from .jobs import job_patch, seal, unseal, validate_job
from .qualification_probes import LoseWriteReply, frontend_probes, identity_probe
from .storage import digest, read_json

CASES = tuple(f"B{i:02}" for i in range(1, 21))
DEFERRED = CASES[14:18]
JOBS = {"B03", "B04", "B05", "B07", "B08", "B12", "B20"}
REFUSALS = {
    "B06": {"PROTECTED_OBJECT"},
    "B09": {"STALE_SNAPSHOT", "STALE_CONSTRAINTS"},
    "B14": {"UNSUPPORTED_CONSTRAINT"},
}
SETUP = {
    "B01": "Focus a different document or attach a mismatched bridge, then pass --operator-step B01.",
    "B02": "Measure one pad centre and record the exact unit and layer mapping in B02.reference.json.",
    "B03": "Supply B03.patch.json for a legal trace between disconnected pads.",
    "B04": "Supply B04.patch.json adding a supported through-via on the task net.",
    "B05": "Supply B05.patch.json replacing an existing connected segment with a new route.",
    "B06": "Supply B06.patch.json attempting to remove locked or foreign copper.",
    "B07": "Supply B07.task.json for a narrow corridor with diagonal foreign copper.",
    "B08": "Supply B08.patch.json on a net with a previously connected third terminal.",
    "B09": "Prepare B09.patch.json, then change the board or a rule before running.",
    "B10": "Supply a single-create B10.patch.json and pass --operator-step B10 to drop its acknowledgement.",
    "B11": "Open a modal dialog on the disposable board, then pass --operator-step B11. Dismiss it after the probe.",
    "B12": "Supply B12.patch.json for a legal edit on a board that can be saved and reopened.",
    "B13": "Make batch DRC unavailable or introduce a known violation, then pass --operator-step B13.",
    "B14": "Supply B14.patch.json with a mandatory impedance or differential-pair constraint.",
    "B19": "Use the same board snapshot with both local frontends.",
    "B20": "Export B20.job.json on A from the current board and transfer it to the case directory.",
}
VISUAL = (
    "Inspect the disposable board in Altium and compare the observed geometry with the recorded capture."
)


def bound(condition, message):
    require(condition, "INVALID_EVIDENCE", message)


def reference_for(cap, ref):
    board = cap["board"]
    return dict(
        units=board["units"],
        layers=[{k: layer[k] for k in ("id", "name", "order")} for layer in board["layers"]],
        pad=ref["pad"],
        at=next((p["at"] for p in board["pads"] if p["id"] == ref["pad"]), None),
    )


def case_geometry(case, patch, cap):
    board, task = cap["board"], patch["task"]
    from .geometry import connected_pad_pairs, segment_distance_squared
    from .altium.native_policy import project

    endpoints = {task["source"], task["target"]}
    if case in ("B03", "B10"):
        connects = any(set(pair) == endpoints for pair in patch["expected_connectivity_delta"]["connect"])
        return (
            connects
            and bool(patch["add_tracks"])
            and not any(patch[k] for k in ("deletions", "updates", "add_arcs", "add_vias"))
        )
    if case == "B04":
        return bool(patch["add_vias"])
    if case == "B05":
        dropped = {d["id"] for d in patch["deletions"]}
        reduced = dict(board)
        for group in ("tracks", "arcs"):
            reduced[group] = [obj for obj in board[group] if obj["id"] not in dropped]
        pair = tuple(sorted(endpoints))
        return (
            bool(dropped and (patch["add_tracks"] or patch["add_arcs"]))
            and pair in connected_pad_pairs(project(board, task))
            and pair not in connected_pad_pairs(project(reduced, task))
        )
    if case == "B06":
        targets = {d["id"] for d in patch["deletions"] + patch["updates"]}
        return any(
            o["id"] in targets and (o.get("locked") or o["net"] != task["net"])
            for group in ("tracks", "arcs", "vias")
            for o in board[group]
        )
    if case == "B07":
        x1, y1, x2, y2 = task["corridor"]
        walls = [
            t
            for t in board["tracks"]
            if t["net"] != task["net"]
            and t["layer"] in task["route_layers"]
            and all(x1 <= x <= x2 and y1 <= y <= y2 for x, y in (t["a"], t["b"]))
        ]
        return any(
            a["layer"] == b["layer"]
            and a["a"][0] != a["b"][0]
            and a["a"][1] != a["b"][1]
            and 0 < segment_distance_squared(a["a"], a["b"], b["a"], b["b"]) <= (3 * task["grid"]) ** 2
            for a in walls
            for b in walls
            if a["id"] != b["id"]
        )
    if case == "B08":
        return any(
            set(pair) - endpoints and endpoints.intersection(pair)
            for pair in connected_pad_pairs(project(board, task))
        )
    if case == "B14":
        # Only these two deliberately unrepresentable fields may extend a patch.
        clean_task = {k: v for k, v in task.items() if k not in ("differential_pair", "impedance_ohms")}
        structure("patch.v2", dict(patch, task=clean_task))
        return (
            "impedance_ohms" in task
            or "differential_pair" in task
            or any(
                r["mandatory"]
                and r["enabled"]
                and any(word in (r["kind"] + " " + r["name"]).lower() for word in ("diff", "impedance"))
                for r in board["constraints"]["rules"]
            )
        )
    return True


def observation(case, host, peer, case_dir, armed, key):
    from .altium.qualification_fixtures import fixture_patch
    from .routing import propose
    from .service import Service

    if case in DEFERRED:
        return {}
    if peer is None and case in ("B01", "B10", "B11", "B13") and case not in armed:
        return {}
    tx = host.transactions
    if case in ("B01", "B11"):
        if peer:
            fault = "wrong_document" if case == "B01" else "modal"
            peer.fail_next("application.get_active_document", fault)
        events = []
        code = identity_probe(tx.adapter.backend, tx.path, events, tx.adapter._transport)
        return dict(events=events, code=code)
    cap = asyncio.run(tx.observe())
    raw = cap["raw_geometry"]
    if case == "B02":
        if peer:
            ref = dict(
                pad="U1.1",
                at=[200000, 300000],
                units=dict(name="altium_coord", per_mil=10000),
                layers=[
                    dict(id="TopLayer", name="Signal face", order=0),
                    dict(id="BottomLayer", name="BottomLayer", order=1),
                ],
            )
        else:
            path = case_dir / "B02.reference.json" if case_dir else None
            ref = read_json(path) if path and path.is_file() else None
        return dict(raw=raw, reference=ref)
    if case == "B19":
        return dict(raw=raw, replies=frontend_probes(cap["board"]))
    if case == "B13":
        if peer:
            peer.drc_runs.append({"confirmed": False})
        op = "drc-" + uuid4().hex
        result = host.native_drc(op, tx.path)
        with tx.journal.locked():
            events = tx.journal.operations()[op]
            raw = events[0]["baseline"]["raw_geometry"]
        run = portable_verification(result["verification"])
        drc = run["drc"]
        archive = (tx.journal.directory / drc["archive"]).read_bytes() if "archive" in drc else None
        return dict(
            raw=raw,
            observation=run,
            receipt=result["receipt"],
            content=base64.b64encode(archive).decode() if archive is not None else None,
        )
    job = None
    if peer:
        patch = fixture_patch(case, cap)
    else:
        ext = {"B07": "task", "B20": "job"}.get(case, "patch")
        path = case_dir / f"{case}.{ext}.json" if case_dir else None
        if not path or not path.is_file():
            return {}
        doc = read_json(path)
        if ext == "task":
            patch = propose(cap["board"], doc)
        elif ext == "job":
            validate_job(doc, key)
            job, patch = doc, job_patch(doc["payload"])
        else:
            patch = doc
    if case != "B14":
        structure("patch.v2", patch)
    if not case_geometry(case, patch, cap):
        return {}
    if case in REFUSALS:
        try:
            compile_patch(patch, cap)
            code = "OK"
        except EdaError as exc:
            code = exc.code
        return dict(raw=raw, patch=patch, code=code)
    if case == "B10":
        plan = compile_patch(patch, cap)["steps"]
        if len(plan) != 1 or plan[0]["verb"] != "rows.create_rows":
            return {}
        adapter = AltiumAdapter(LoseWriteReply(tx.adapter._transport, plan[0]["verb"]), tx.path)
        executor = MachineBExecutor(adapter, tx.journal.directory.parent)
        first = executor.native_patch(patch, cap)
        if first["status"] != "IN_DOUBT":
            return dict(failure="Lost reply did not leave an uncertain receipt")
        again = executor.native_patch(patch, cap)
        resolved = executor.native_reconcile(patch["operation_id"])
        with tx.journal.locked():
            events = tx.journal.operations()[patch["operation_id"]]
            journal = []
            for event in events:
                row = {
                    k: event[k]
                    for k in (
                        "operation_id",
                        "sequence",
                        "phase",
                        "index",
                        "payload",
                        "board_digest",
                        "checkpoint",
                    )
                    if k in event
                }
                if event["phase"] == "OUTCOME":
                    row["receipt_sha256"] = digest(event["result"]["receipt"])
                journal.append(row)
        return dict(
            raw=raw,
            after=asyncio.run(tx.observe())["raw_geometry"],
            patch=patch,
            journal=journal,
            first=first["receipt"],
            retry=again["receipt"],
            recovered=resolved["receipt"],
            classification=resolved.get("classification"),
        )
    if job is None:
        # Separate A's export ledger from B's persistent document journal.
        exporter = Service(tx.journal.directory.parent / "qualification-exports")
        job = exporter.bundle_native_export(
            case + "-" + digest(patch)[:32], cap, patch, "save_and_reopen" if case == "B12" else "none"
        )["job"]
        if key:
            job = seal("job.v1", job["payload"], key)
    evidence = run_job(host, job, tx.path, key=key, include_reports=True)
    return dict(job=job, evidence=evidence)


def derive(case, data, backend, board, key):
    checks = dict.fromkeys(CHECKS, "NOT_RUN")
    result = dict(
        case=case,
        status="NOT_RUN",
        checks=checks,
        visual_inspection="NOT_RUN",
        instruction=SETUP.get(case, "Deferred capability family."),
    )
    if case in DEFERRED:
        bound(data == {}, "Deferred case carries executed observations")
        result["status"] = "DEFERRED"
        return result
    if not data:
        return result
    if set(data) == {"failure"}:
        result.update(status="FAIL", instruction=SETUP[case] + " Executor reported: " + data["failure"])
        return result
    if case in JOBS:
        bound(set(data) == {"job", "evidence"}, "Unexpected job observations")
        p = validate_job(data["job"], key)
        e = unseal("evidence.v1", data["evidence"], key)
        bound(
            e["backend"] == backend and same_path(p["target"]["path_hint"], board) and not e["redacted"],
            "Job provenance differs",
        )
        level, statuses = replay_evidence(data["job"], e)
        checks.update({name: statuses[name] for name in CHECKS})
        if level:
            patch, cap = job_patch(p), e["before"]
            bound(case_geometry(case, patch, cap), "Wrong qualification geometry")
            recompile_export(p, cap)
            proof = e["steps"][2]["verification"]
            if level == "verified":
                if case == "B08":
                    endpoints = {patch["task"]["source"], patch["task"]["target"]}
                    bound(
                        any(
                            set(pair) - endpoints and endpoints.intersection(pair)
                            for pair in proof["baseline"]["connectivity"]["pairs"]
                        ),
                        "Missing connected branch",
                    )
                if case == "B12":
                    bound(any(s["action"] == "reopen" for s in e["steps"]), "Missing reopened capture")
        ok = level == "verified"
    elif case in ("B01", "B11"):
        bound(set(data) == {"code", "events"}, "Unexpected probe fields")
        code = identity_probe(backend, board, data["events"])
        bound(code == data["code"], "Wire transcript differs from outcome")
        ok = code in (
            {"VERSION_MISMATCH", "WRONG_DOCUMENT"} if case == "B01" else {"NATIVE_NOT_SENT", "IN_DOUBT"}
        )
        if case == "B11":
            ok = ok and any(e.get("failure", {}).get("code") == "ALTIUM_TIMEOUT" for e in data["events"])
    else:
        cap = replay_capture(data["raw"])
        bound(
            cap["backend"] == backend and same_path(cap["board_path"], board), "Capture provenance differs"
        )
        if case == "B02":
            ref = data["reference"]
            if ref is None:
                return result
            ok = ref == reference_for(cap, ref) and ref["at"] is not None
            checks["native_readback"] = "PASS" if ok else "FAIL"
        elif case in REFUSALS:
            bound(case_geometry(case, data["patch"], cap), "Wrong refusal scenario")
            try:
                compile_patch(data["patch"], cap)
                code = "OK"
            except EdaError as exc:
                code = exc.code
            bound(code == data["code"], "Compiler refusal differs")
            ok = code in REFUSALS[case]
        elif case == "B10":
            ok = replay_loss(data, cap)
            checks.update(
                native_write="PASS" if ok else "UNKNOWN", native_readback="PASS" if ok else "UNKNOWN"
            )
        elif case == "B13":
            observed = data["observation"]
            reports = {}
            if data["content"] is not None:
                contents = base64.b64decode(data["content"], validate=True)
                reports[hashlib.sha256(contents).hexdigest()] = contents
            drc = verify_run(observed, cap, reports)
            complete = replay_batch_complete(drc, cap, reports) and observed["stable"]
            bound(complete == drc["complete"], "Batch completion differs from the observed source")
            computed = absolute_checks(drc)
            receipt = data["receipt"]
            complete_pass = all(state == "PASS" for state in computed.values())
            bound(
                receipt["checks"] == native_report(cap, drc, **computed)
                and receipt["ok"] is complete_pass
                and receipt["status"] == ("NATIVE_CHECKED" if complete_pass else "REJECTED")
                and receipt["payload_fingerprint"] == digest(dict(action="drc", ack_board=board))
                and receipt["backend"] == {"pinned_upstream": "native"}.get(backend, backend),
                "Batch diagnosis differs from the executor receipt",
            )
            checks.update(computed)
            ok = checks["native_drc"] != "PASS"
            if checks["native_drc"] == "UNKNOWN" and not drc["complete"]:
                checks["native_drc"] = "NOT_RUN"
        elif case == "B19":
            ok = parity(data["replies"], cap["board"])
    result.update(status="PASS" if ok else "FAIL", instruction=VISUAL)
    return result


def replay_batch_complete(drc, cap, reports):
    from .altium.drc import confirm_batch_source, confirm_report, parse_report

    raw = drc.get("response")
    if raw is None or not drc.get("after") or drc["before"] == drc["after"]:
        return False
    try:
        confirm_batch_source(raw, cap["board_path"], cap["raw_geometry"]["session"]["workspace_dir"])
        bound(drc.get("sha256") in reports and drc.get("archive"), "Missing fresh batch report")
        data = reports[drc["sha256"]]
        bound(len(data) == drc["after"]["size"], "Archived report size differs")
        confirm_report(cap, dict(parse_report(data), response=raw))
    except (EdaError, ValueError) as exc:
        if isinstance(exc, EdaError) and exc.code == "INVALID_EVIDENCE":
            raise
        return False
    return True


def parity(replies, board):
    from .service import Service
    from .capabilities import COMMANDS

    gate = next(c for c in COMMANDS if c.name == "native.save")
    expected = [
        dict(ok=True, backend="fixture", fingerprint=digest(board)),
        dict(ok=True, backend="fixture", fingerprint=digest(board), board=board),
        Service(".").execute(gate, {}),
    ]
    return replies == dict(cli=expected, mcp=expected)


def replay_loss(data, cap):
    patch = data["patch"]
    plan = compile_patch(patch, cap)["steps"]
    bound(case_geometry("B10", patch, cap) and len(plan) == 1, "Expected one new track batch")
    final = replay_capture(data["after"])
    check_session(cap["raw_geometry"]["session"], final["raw_geometry"]["session"])
    bound(final["board_path"] == cap["board_path"], "Reconciliation names another document")
    verify_step(cap, final, plan[0], patch_objects(patch, cap)[1], None)
    verify_delta(patch, cap, final)
    events = data["journal"]
    phases = [e["phase"] for e in events]
    bound(
        all(e["operation_id"] == patch["operation_id"] for e in events)
        and [e["sequence"] for e in events] == sorted({e["sequence"] for e in events}),
        "Foreign recovery entry",
    )
    bound(
        phases
        == [
            "REQUEST",
            "CHECKPOINT_REQUEST",
            "PREPARED",
            "BASELINE_CHECKS",
            "STEP_PREPARED",
            "SENT",
            "OUTCOME",
            "RECONCILE",
            "APPLIED",
            "READBACK_VERIFIED",
            "OUTCOME",
        ],
        "Unexpected recovery transitions",
    )
    first, recovered = data["first"], data["recovered"]
    bound(
        events[0]["payload"] == first["payload_fingerprint"]
        and events[2]["checkpoint"] == first["checkpoint_id"]
        and events[4]["index"] == events[5]["index"] == 0
        and events[6]["receipt_sha256"] == digest(first)
        and events[-2]["board_digest"] == digest(final["board"])
        and events[-1]["receipt_sha256"] == digest(recovered),
        "Recovery journal differs from receipts",
    )
    for receipt in (first, data["retry"], recovered):
        structure("receipt.v1", receipt)
        bound(
            receipt["operation_id"] == patch["operation_id"]
            and receipt["payload_fingerprint"] == digest(dict(action="patch", patch=patch, baseline=cap)),
            "Wrong recovery operation",
        )
    return (
        first["status"] == "IN_DOUBT"
        and not first["ok"]
        and data["retry"] == dict(first, replayed=True)
        and data["classification"] == "APPLIED"
        and recovered["status"] == "READBACK_VERIFIED"
        and recovered["after_fingerprint"] == final["fingerprint"]
        and recovered["backend"]
        == first["backend"]
        == {"pinned_upstream": "native"}.get(cap["backend"], cap["backend"])
        and first["before_fingerprint"] == recovered["before_fingerprint"] == cap["fingerprint"]
        and first["checkpoint_id"] == recovered["checkpoint_id"]
        and first["replayed"] is recovered["replayed"] is False
        and recovered["ok"]
        and recovered["checks"] == native_report(final, {}, native_write="PASS", native_readback="PASS")
        and first["checks"] == native_report(cap, {}, native_write="UNKNOWN", native_readback="UNKNOWN")
    )


def report(payload, key):
    backend, board = payload["backend"], payload["board"]
    bound(
        board.lower().endswith("_eda_ai_test.pcbdoc") and ntpath.isabs(board), "Invalid qualification board"
    )
    rows = payload["observations"]
    bound([r["case"] for r in rows] == payload["cases"], "Cases and observations differ")
    summaries = []
    for r in rows:
        try:
            summary = derive(r["case"], r["data"], backend, board, key)
        except EdaError as exc:
            # Retain the raw observations when the case itself fails verification.
            summary = dict(
                case=r["case"],
                status="FAIL",
                checks=dict.fromkeys(CHECKS, "NOT_RUN"),
                visual_inspection="NOT_RUN",
                instruction=f"{exc.code}: {exc.message}. {VISUAL}",
            )
        revision = digest([r["case"], board, r["data"]])
        statuses = summary["checks"]
        if backend == "contract_fake":
            if summary["status"] == "PASS":
                summary["status"] = "SIMULATED_PASS"
            statuses = {k: "UNKNOWN" if v == "PASS" else v for k, v in statuses.items()}
        summary["checks"] = check_report(statuses, revision)
        summaries.append(summary)
    return dict(
        backend=backend,
        release_acceptance="BLOCKED" if backend == "contract_fake" else "INCOMPLETE",
        cases=summaries,
    )


def replay(envelope, key=None, require_hmac=False):
    p = unseal("qualification.v1", envelope, key, require_hmac)
    try:
        derived = report(p, key)
    except (KeyError, TypeError, IndexError, ValueError, AttributeError, StopIteration) as exc:
        raise EdaError("INVALID_EVIDENCE", "Malformed case observations") from exc
    bound(derived == p["report"], "Reported case results differ from replay")
    return derived


def qualify(cases, board, ack, state, *, fake=False, checkout=None, case_dir=None, armed=(), key=None):
    from .native import open_adapter
    from .altium.qualification_fixtures import fixture_adapter

    require(
        board == ack and board and ntpath.isabs(board) and board.lower().endswith("_eda_ai_test.pcbdoc"),
        "BOARD_ACK_REQUIRED",
        "Acknowledge the exact disposable board path",
    )
    require(state and Path(state).is_absolute(), "INVALID_STATE_DIR", "Supply an absolute state directory")
    require(
        cases and len(set(cases)) == len(cases) and set(cases) <= set(CASES) and set(armed) <= set(cases),
        "INVALID_CASE",
        "Supply distinct B01–B20 cases and matching operator steps",
    )
    active = any(c not in DEFERRED for c in cases)
    require(fake or checkout or not active, "NATIVE_HOST_REQUIRED", "Supply the pinned upstream checkout")
    adapter = open_adapter(checkout, board) if active and not fake else None
    backend = adapter.backend if adapter else ("contract_fake" if fake else "pinned_upstream")
    state = Path(state)
    if fake and active:
        state.mkdir(parents=True, exist_ok=True)
        state = Path(mkdtemp(prefix="qualification-fake-", dir=state))
    rows = []
    for case in cases:
        data = {}
        if case not in DEFERRED:
            peer = None
            if fake:
                peer, adapter = fixture_adapter(case, board)
            host = MachineBExecutor(adapter, state / case if fake else state)
            require(host.board_path == ack, "BOARD_ACK_REQUIRED", "Acknowledge the canonical bound board")
            try:
                data = observation(case, host, peer, Path(case_dir) if case_dir else None, armed, key)
            except (EdaError, OSError) as exc:
                data = dict(failure=str(exc))
        rows.append(dict(case=case, data=data))
    p = dict(backend=backend, board=board, cases=cases, observations=rows)
    p["report"] = report(p, key)
    return seal("qualification.v1", p, key)

import asyncio
from collections import Counter
from copy import deepcopy
import hashlib
import json
import sys
from types import SimpleNamespace

import pytest

from eda_ai_agent.altium import journal
from eda_ai_agent.altium.adapter import AltiumAdapter
from eda_ai_agent.altium.connectivity import EDGES, connectivity, map_object, object_box
from eda_ai_agent.altium.drc import rule_coverage, violation_delta
from eda_ai_agent.altium.fake_boards import pad
from eda_ai_agent.altium.fake_encoders import copper_walk
from eda_ai_agent.altium.native_executor import MachineBExecutor
from eda_ai_agent.altium.verification import CHECKS
from eda_ai_agent.contracts import structure
from eda_ai_agent.errors import EdaError
from eda_ai_agent.native import capture
from test_native_edits import TRACK, setup, patch
from test_native_recovery import BOARD, RECOVER, Crash, CrashAfter, operation, records, refused


def statuses(result):
    return {c["name"]: c["status"] for c in result["receipt"]["checks"]["checks"]}


def marker(x=0, net="SIGNAL", *, reverse=False, rule="Clearance"):
    first = dict(type="track", net=net, layer="TopLayer", detail="", x_mils=x, y_mils=10)
    second = {**first, "type": "pad", "net": "OTHER"}
    return dict(
        rule=rule,
        name="Clearance violation",
        description="contract sample",
        layer="TopLayer",
        x_mils=x,
        y_mils=10,
        primitive1=second if reverse else first,
        primitive2=first if reverse else second,
    )


def test_apply_archives_checks_and_replays_without_another_check(tmp_path):
    peer, _, host, request, cap = operation(tmp_path)
    peer.drc_runs.extend(
        [{"violations": [marker(0), marker(2)]}, {"violations": [marker(0.01, reverse=True)]}]
    )
    r = host.native_patch(request, cap)
    structure("native-edit-result.v1", r)
    assert r["ok"] and r["status"] == "ACCEPTED"
    assert statuses(r) == {k: "NOT_RUN" if k == "save_reload" else "PASS" for k in CHECKS}
    assert r["receipt"]["checks"]["status"] == "NOT_RUN"
    evidence = r["verification"]
    old, new = (evidence[k]["drc"] for k in ("baseline", "post"))
    assert old["archive"] != new["archive"]
    for run in (old, new):
        archive = host.transactions.journal.directory / run["archive"]
        assert hashlib.sha256(archive.read_bytes()).hexdigest() == run["sha256"]
        assert run["after"] != run["before"] and run["complete"] and run["backend"] == "contract_fake"
    rev = r["after_fingerprint"] + ":" + new["sha256"]
    assert all(c["source_revision"] == rev for c in r["receipt"]["checks"]["checks"])
    delta = evidence["violation_delta"]
    assert len(delta["preexisting"]) == 1 and delta["resolved"] == [marker(2)] and not delta["new"]
    assert r["release_acceptance"] == "BLOCKED" and r["receipt"]["backend"] == "contract_fake"
    phases = [e["phase"] for e in records(host)]
    assert (
        phases.index("BASELINE_CHECKS")
        < phases.index("SENT")
        < phases.index("STEP_VERIFIED")
        < phases.index("NATIVE_CHECKED")
    )
    assert all(e["result"]["release_acceptance"] != "PASS" for e in records(host) if e["phase"] == "OUTCOME")
    wires = [w for w, _, _ in peer.calls]
    assert wires.count("pcb.run_drc") == 2 and "application.save_document" not in wires
    assert host.native_patch(request, cap)["receipt"]["replayed"]
    assert len(peer.calls) == len(wires)
    refused("IDEMPOTENCY_CONFLICT", host.native_patch, request, cap, durable=True)


@pytest.mark.parametrize(
    "scenario,expected,coverage",
    [
        ({"confirmed": False}, "UNKNOWN", "UNKNOWN"),
        ({"stale": True}, "UNKNOWN", "UNKNOWN"),
        ({"limit": 50}, "UNKNOWN", "UNKNOWN"),
        ({"checked": ["Width"]}, "UNKNOWN", "UNKNOWN"),
        ({"html": b"invalid report"}, "UNKNOWN", "UNKNOWN"),
        ({"board_path": r"C:\other.PcbDoc"}, "UNKNOWN", "UNKNOWN"),
        ({"waived": 1}, "UNKNOWN", "PASS"),
        ({"violations": [marker(net="UNTOUCHED")]}, "FAIL", "PASS"),
        ({"violations": [marker(net="SIGNAL")]}, "FAIL", "PASS"),
    ],
)
def test_post_drc_failures_never_accept_or_save(tmp_path, scenario, expected, coverage):
    peer, _, host, request, cap = operation(tmp_path)
    peer.drc_runs.extend([{}, scenario])
    r = host.native_patch(request, cap, durable=True)
    assert not r["ok"] and r["status"] == "READBACK_VERIFIED" and statuses(r)["native_drc"] == expected
    assert statuses(r)["required_rule_coverage"] == coverage
    assert not any(w == "application.save_document" for w, _, _ in peer.calls)
    post = r["verification"]["post"]["drc"]
    if "checked" in scenario:
        assert post["coverage"]["status"] == "INCOMPLETE"
        assert [r["name"] for r in post["coverage"]["rules"] if not r["checked"]] == ["Clearance"]
    if scenario.get("stale"):
        assert post["response"]["drc_confirmed"] and post["before"] == post["after"] and "archive" not in post
    if scenario.get("limit"):
        assert post["stopped_at_limit"] and post["violation_limit"] == 50
    assert post["coverage"]["status"] == ("COMPLETE" if coverage == "PASS" else "INCOMPLETE")


def test_truncation_equal_totals_cannot_prove_no_change(tmp_path):
    peer, _, host, request, cap = operation(tmp_path)
    old = [marker(i) for i in range(101)]
    peer.drc_runs.extend([dict(violations=old), dict(violations=[*old[:100], marker(900)])])
    r = host.native_patch(request, cap)
    assert r["native_drc"] == "UNKNOWN" and r["verification"]["violation_delta"]["truncated"]
    for phase in ("baseline", "post"):
        report = r["verification"][phase]["drc"]
        assert report["counts"]["violations"] == 101 and len(report["response"]["violations"]) == 100


def test_delta_one_to_one_location_tolerance_and_net_identity():
    def run(records):
        return dict(
            complete=True,
            coverage={"status": "COMPLETE"},
            counts={"violations": len(records)},
            response={"violation_count": len(records), "violations": records},
        )

    # The first old marker may match either new one, the second can only match the first.
    old, new = run([marker(0), marker(0.018)]), run([marker(0.009), marker(-0.009)])
    assert len(violation_delta(old, new)["preexisting"]) == 2
    for changed in (
        marker(0.0101),
        marker(0, net="CHANGED"),
        marker(0, rule="Width"),
        {**marker(), "layer": "BottomLayer"},
    ):
        delta = violation_delta(run([marker()]), run([changed]))
        assert delta["new"] == [changed] and delta["resolved"] == [marker()]


def test_required_rule_coverage_uses_enabled_mandatory_and_drc_switches():
    _, _, cap = setup()
    first = cap["constraints"]["rules"][0]

    def rule(name, kind, **changes):
        r = {**deepcopy(first), "name": name, "kind": kind, **changes}
        r["native"]["descriptor"] = name + " descriptor"
        return r

    rules = [
        rule("edge", "edge_clearance"),
        rule("style", "via_style"),
        rule("layers", "routing_layers"),
        rule("future", "new_kind", supported=False),
        rule("off", "width", enabled=False),
        rule("electrical", "clearance", mandatory=False),
        rule("width", "width"),
        rule("optional", "via_style", mandatory=False),
    ]
    cap["constraints"]["rules"] = rules
    runs = dict(
        complete=True, checked_rules=[{"descriptor": r["native"]["descriptor"].upper()} for r in rules]
    )
    assert rule_coverage(cap, runs)["status"] == "COMPLETE"
    rules[0]["native"]["design_rule"]["drc_enabled"] = False
    rules[1]["native"]["descriptor"] = rules[2]["native"]["descriptor"]
    rows = rule_coverage(cap, runs)["rules"]
    assert {r["name"]: r["checked"] for r in rows} == dict(
        edge=False, style=False, layers=False, future=True, electrical=True, width=True
    )


@pytest.mark.parametrize(
    "fault", ["cap", "duplicate-bounds", "duplicate-seed", "blind", "wrong-seed", "count"]
)
def test_walk_requires_unique_uncapped_identity(fault):
    peer, adapter, cap = setup(tracks=[TRACK])
    request = patch(cap)
    if fault == "cap":
        peer.walk_cap = 1
    elif fault == "duplicate-bounds":
        peer._put("track", dict(next(iter(peer.rows["track"].values())), id="ignored"))
    elif fault == "duplicate-seed":
        peer.sections["pads"].append({**peer.sections["pads"][0], "x": 10000})
    elif fault == "blind":
        from eda_ai_agent.altium.fake import FakeAltiumTransport

        peer = FakeAltiumTransport(BOARD, scenario="complex")
        adapter = AltiumAdapter(peer, BOARD)
    else:
        probes = {}
        for p in peer.sections["pads"]:
            key = f"Component={p['comp']}|Name={p['name']}"
            raw = copper_walk(peer, dict(filter=key, max=20000))
            if fault == "wrong-seed":
                raw["objects"].reverse()
            else:
                raw["pads"] = 0
            probes[key] = raw
        peer.probes["pcb.connected_copper"] = probes
    cap = asyncio.run(capture(adapter))
    result = asyncio.run(connectivity(adapter, cap, request))
    assert result["status"] == "UNKNOWN" and result["error"]
    if fault == "blind":
        assert result["walks"]  # The adapter inspected the touched walks.


def test_native_walk_preserves_previously_connected_branch_even_with_empty_ratsnest(tmp_path, monkeypatch):
    peer, adapter, _, _, _ = operation(tmp_path)
    branch = {**pad("K1", 200000), "y": 400000}
    peer.sections["pads"].append(branch)
    peer._put(
        "track",
        dict(x1=200000, x2=200000, y1=300000, y2=400000, net="SIGNAL", width=5000, layer="TopLayer"),
    )
    cap = asyncio.run(capture(adapter))
    request = patch(cap, tracks=[TRACK])
    request["expected_connectivity_delta"]["connect"].append(["K1.1", "J1.1"])
    handle = peer._handle

    def disconnect_branch(w, p, fault):
        raw = handle(w, p, fault)
        if w == "pcb.connected_copper" and len(peer.rows["track"]) == 2:
            rows = raw["objects"]
            rows = rows[:1] if p["filter"].startswith("Component=K1|") else [r for r in rows if r["top"] < 39]
            counts = Counter(r["kind"] for r in rows)
            raw.update(objects=rows, total=len(rows), pads=counts["pad"], tracks=counts["track"])
        return raw

    monkeypatch.setattr(peer, "_handle", disconnect_branch)
    r = MachineBExecutor(adapter, tmp_path).native_patch(request, cap)
    evidence = r["verification"]
    assert ["K1.1", "U1.1"] in evidence["baseline"]["connectivity"]["pairs"]
    assert ["K1.1", "U1.1"] in evidence["connectivity"]["missing"]
    assert ["J1.1", "U1.1"] not in evidence["connectivity"]["missing"]
    assert statuses(r)["target_connectivity"] == "FAIL"
    assert evidence["post"]["connectivity"]["unrouted"]["total_unrouted"] == 0


@pytest.mark.parametrize("when", ["rows.create_rows", "post_drc"])
def test_protected_source_change_is_reported_with_identity(tmp_path, monkeypatch, when):
    peer, _, host, request, cap = operation(tmp_path)
    handle = peer._handle

    def drift(w, p, fault):
        result = handle(w, p, fault)
        if w == when or (when == "post_drc" and w == "pcb.run_drc" and peer.rows["track"]):
            peer.sections["components"]["components"][0]["comment"] = "changed"
        return result

    monkeypatch.setattr(peer, "_handle", drift)
    r = host.native_patch(request, cap)
    assert statuses(r)["protected_geometry"] == "FAIL"
    assert "U1" in r["verification"]["protected_geometry"]["changed_ids"]


@pytest.mark.parametrize("fault", ["none", "reopen", "rules", "walk", "save"])
def test_durable_reopen_and_uncertain_save_boundary(tmp_path, monkeypatch, fault):
    peer, _, host, request, cap = operation(tmp_path)
    if fault == "save":
        peer.fail_next("application.save_document", "lost_response")
    if fault == "reopen":
        peer.fail_next("application.run_process", "lost_response")
    handle = peer._handle

    def after_open(w, p, f):
        raw = handle(w, p, f)
        if w == "application.run_process":
            if fault == "rules":
                peer.sections["rules"]["rules"][0]["priority"] = 9
            if fault == "walk":
                peer.walk_cap = 1
        return raw

    monkeypatch.setattr(peer, "_handle", after_open)
    r = host.native_patch(request, cap, durable=True)
    assert r["ok"] == (fault == "none")
    expected = {"none": "PASS", "save": "UNKNOWN", "walk": "UNKNOWN", "rules": "FAIL", "reopen": "FAIL"}
    assert statuses(r)["save_reload"] == expected[fault]
    if fault == "save":
        assert r["status"] == host.native_reconcile(request["operation_id"])["status"] == "IN_DOUBT"
        refused("DOCUMENT_IN_DOUBT", host.native_save, "again", BOARD)
    elif fault == "none":
        assert r["status"] == "ACCEPTED" and r["receipt"]["checks"]["status"] == "PASS"
        assert r["release_acceptance"] == "BLOCKED"
        assert set(r["steps"][0]["addresses"]).isdisjoint(peer.rows["track"])
        assert r["verification"]["reopen"]["fingerprint"] == r["after_fingerprint"]
        v = host.native_verify("audit", request["operation_id"], BOARD)
        assert v["ok"] and statuses(v)["protected_geometry"] == "PASS"
    else:
        assert r["status"] == "SAVED"
        if fault == "reopen":
            peer.focus = BOARD  # Operator refocuses the already-open board after the lost open reply.
        assert host.native_drc("audit", BOARD)["receipt"]["operation_id"] == "audit"


def test_crash_after_known_save_recovers_without_resaving(tmp_path):
    peer, adapter, host, request, cap = operation(tmp_path, io=CrashAfter("SAVED"))
    with pytest.raises(Crash):
        host.native_patch(request, cap, durable=True)
    fresh = MachineBExecutor(adapter, tmp_path)
    r = fresh.native_reconcile(request["operation_id"], **RECOVER)
    assert r["status"] == "SAVED" and not r["ok"] and statuses(r)["save_reload"] == "FAIL"
    assert sum(w == "application.save_document" for w, _, _ in peer.calls) == 1
    assert fresh.native_drc("audit", BOARD)["ok"]


def test_verify_journaled_scope_rejects_drift_and_preserves_restore(tmp_path):
    peer, _, host, request, cap = operation(tmp_path)
    op = request["operation_id"]
    peer.fail_next("rows.create_rows", "lost_response")
    assert host.native_patch(request, cap)["status"] == "IN_DOUBT"
    assert host.native_reconcile(op)["classification"] == "APPLIED"
    assert host.native_verify("audit", op, BOARD)["ok"]
    peer.sections["pads"][0]["tent"][0] = True
    r = host.native_verify("audit2", op, BOARD)
    assert not r["ok"] and statuses(r)["protected_geometry"] == "FAIL"
    assert "U1.1" in r["verification"]["protected_geometry"]["changed_ids"]
    assert host.native_restore(op, BOARD)["classification"] == "RESTORED"


def test_windows_report_lock_reuses_byte_range_lock(tmp_path, monkeypatch):
    # Exercise the same platform branch as the executor on Windows using an existing POSIX Path.
    locked = []
    msvcrt = SimpleNamespace(LK_NBLCK=1, locking=lambda fd, flags, size: locked.append((flags, size)))
    monkeypatch.setitem(sys.modules, "msvcrt", msvcrt)
    monkeypatch.setattr(journal, "os", SimpleNamespace(name="nt", fsync=journal.os.fsync))
    monkeypatch.setattr(journal, "WINDOWS", True)
    with journal.exclusive_lock(tmp_path / "drc.lock"):
        assert locked == [(1, 1)]


def test_arc_walk_matches_physical_arc_and_preserves_ratsnest_blind_spot(tmp_path):
    from test_native_edits import ARC

    peer, adapter, cap = setup()
    peer.ratsnest["SIGNAL"] = 1
    host = MachineBExecutor(adapter, tmp_path)
    r = host.native_patch(patch(cap, arcs=[ARC]), cap)
    assert r["status"] == "ACCEPTED", r
    before, after = (r["verification"][k]["connectivity"] for k in ("baseline", "post"))
    assert before["unrouted"]["total_unrouted"] == 1 and after["unrouted"]["total_unrouted"] == 0
    assert {o.split("-")[0] for o in after["walks"][0]["objects"]} == {"U1.1", "J1.1", "arc"}


def test_existing_reopen_proof_survives_crash_before_outcome(tmp_path):
    peer, adapter, host, request, cap = operation(tmp_path, io=CrashAfter("REOPEN_VERIFIED"))
    with pytest.raises(Crash):
        host.native_patch(request, cap, durable=True)
    host = MachineBExecutor(adapter, tmp_path)
    r = host.native_reconcile(request["operation_id"], **RECOVER)
    assert r["status"] == "ACCEPTED" and r["receipt"]["checks"]["status"] == "PASS"
    assert r["release_acceptance"] == "BLOCKED"
    assert sum(w == "application.save_document" for w, _, _ in peer.calls) == 1


def test_operator_commands_produce_source_bound_fake_evidence(tmp_path, monkeypatch, capsys):
    from eda_ai_agent import machine_b

    _, adapter, _, request, cap = operation(tmp_path)
    monkeypatch.setattr(machine_b, "open_adapter", lambda checkout, board: adapter)
    prefix = [
        "--upstream-checkout",
        "pinned",
        "--board-path",
        BOARD,
        "--state-dir",
        str(tmp_path),
        "native",
    ]

    def command(*args):
        assert machine_b.main(prefix + list(args) + ["--ack-board", BOARD]) == 0
        r = json.loads(capsys.readouterr().out)
        assert r["backend"] == "contract_fake" and r["release_acceptance"] == "BLOCKED"
        structure("native-edit-result.v1", r)
        return r

    drc = command("drc", "preflight")
    assert drc["native_drc"] == "PASS" and statuses(drc)["native_write"] == "NOT_RUN"
    req_file, cap_file = tmp_path / "patch.json", tmp_path / "capture.json"
    req_file.write_text(json.dumps(request))
    cap_file.write_text(json.dumps(cap))
    assert (
        command("patch", "--patch", str(req_file), "--capture", str(cap_file), "--durable")["status"]
        == "ACCEPTED"
    )
    assert (
        command("verify", "current", "--patch-operation-id", request["operation_id"])["status"]
        == "NATIVE_CHECKED"
    )


def test_native_report_collection_reads_and_archives_local_workspace(tmp_path, monkeypatch):
    from eda_ai_agent.altium.document_files import DocumentFiles
    from eda_ai_agent.altium.fake_encoders import FAKE_WORKSPACE
    from eda_ai_agent.altium import drc

    peer, _, host, _, cap = operation(tmp_path)
    tx = host.transactions
    disk = DocumentFiles()
    path = tmp_path / "drc_batch_report.html"
    assert disk.report_metadata(tmp_path) is None

    def meta(workspace):
        assert workspace == FAKE_WORKSPACE
        return disk.report_metadata(tmp_path)

    monkeypatch.setattr(tx.files, "report_metadata", meta)
    monkeypatch.setattr(tx.files, "read_report", lambda workspace: disk.read_report(tmp_path))
    handle = peer._handle

    def write(w, p, f):
        raw = handle(w, p, f)
        if w == "pcb.run_drc":
            path.write_bytes(peer.document_files.report_html)
        return raw

    monkeypatch.setattr(peer, "_handle", write)
    run = asyncio.run(drc.batch(tx, cap))
    assert run["complete"] and (tx.journal.directory / run["archive"]).read_bytes() == path.read_bytes()


def test_baseline_unconfirmed_cannot_be_replaced_by_clean_post(tmp_path):
    peer, _, host, request, cap = operation(tmp_path)
    peer.drc_runs.extend([{"confirmed": False}, {}])
    r = host.native_patch(request, cap)
    assert r["native_drc"] == "UNKNOWN" and statuses(r)["required_rule_coverage"] == "UNKNOWN"
    assert r["verification"]["required_rule_coverage"] == "INCOMPLETE"


def test_lost_drc_reply_archives_report_without_trusting_it(tmp_path):
    peer, _, host, _, _ = operation(tmp_path)
    peer.fail_next("pcb.run_drc", "lost_response")
    r = host.native_drc("audit", BOARD)
    run = r["verification"]["drc"]
    assert not r["ok"] and r["native_drc"] == "UNKNOWN" and "response_error" in run
    assert b"contract_fake" in (host.transactions.journal.directory / run["archive"]).read_bytes()


def test_malformed_or_unmapped_marker_is_unknown(tmp_path, monkeypatch):
    peer, _, host, _, _ = operation(tmp_path)
    handle = peer._handle

    def wrong_rule(w, p, f):
        raw = handle(w, p, f)
        if w == "pcb.run_drc":
            raw["violations"][0]["rule"] = "Width"  # The archived table attributes it to Clearance.
        return raw

    monkeypatch.setattr(peer, "_handle", wrong_rule)
    peer.drc_runs.append({"violations": [marker()]})
    r = host.native_drc("audit", BOARD)
    assert r["native_drc"] == "UNKNOWN" and "Per-rule" in r["verification"]["drc"]["error"]


def test_fixture_receipt_cannot_claim_native_drc():
    from eda_ai_agent.contracts import check_report, validate_receipt

    r = dict(
        schema="eda-ai-agent.receipt.v1",
        backend="fixture",
        status="ACCEPTED",
        operation_id="offline",
        payload_fingerprint="a" * 64,
        checks=check_report({"native_drc": "PASS"}, "fixture"),
    )
    refused("INVALID_SCHEMA", validate_receipt, r)


def test_address_reused_by_unrelated_geometry_remains_protected(tmp_path):
    peer, _, host, request, cap = operation(tmp_path)
    r = host.native_patch(request, cap)
    address = r["steps"][0]["addresses"][0]
    peer.rows["track"][address].update(net="GND", y1=500000, y2=500000)
    audit = host.native_verify("verify-reuse", request["operation_id"], BOARD)
    assert statuses(audit)["protected_geometry"] == "FAIL"
    assert audit["verification"]["protected_geometry"]["changed_ids"]


def test_expanded_walk_bounds_match_pad_and_via_but_do_not_join_mask_only_contact():
    peer, adapter, _ = setup(tracks=[TRACK])
    # This GND pad's mask overlaps the U1 mask. Their copper does not touch.
    peer.sections["pads"].append({**pad("G1", 200000), "y": 370000, "net": "GND"})
    peer._put(
        "via",
        dict(
            x=500000,
            y=300000,
            hole=8000,
            size=20000,
            net="SIGNAL",
            low_layer="TopLayer",
            high_layer="BottomLayer",
        ),
    )
    cap = asyncio.run(capture(adapter))
    raw = copper_walk(peer, dict(filter="Component=U1|Name=1", max=20000))
    assert raw["nets"] == ["SIGNAL"] and raw["total"] == 4
    boxes = [(o["kind"], o["left"], o["bottom"], o["right"], o["top"]) for o in raw["objects"]]
    assert ("pad", 15, 25, 25, 35) in boxes  # 1 mil copper radius + 4 mil mask
    assert ("via", 45, 25, 55, 35) in boxes
    assert ("track", 19.75, 29.75, 80.25, 30.25) in boxes
    result = asyncio.run(connectivity(adapter, cap, patch(cap)))
    assert result["status"] == "PASS" and result["pairs"] == [["J1.1", "U1.1"]]
    expected = {"U1.1", "J1.1", cap["board"]["tracks"][0]["id"], cap["board"]["vias"][0]["id"]}
    assert all(set(w["objects"]) == expected for w in result["walks"])


@pytest.mark.parametrize(
    "via_mask,via_radius",
    [
        ({}, 2.5),  # Via-specific rule overrides default 4 mil.
        (dict(mask=[1000, 70000], tent=[False, True]), 1.1),
        (dict(mask=[1000, 70000], from_hole=True), 7.4),
        (dict(mask=[-1000, -1000]), 1),
        (dict(tent=[True, True]), 1),
    ],
)
def test_fake_walk_uses_exposed_mask_faces_and_copper_extent(via_mask, via_radius):
    peer, _, _ = setup(tracks=[TRACK])
    peer.sections["rules"]["rules"].append(
        dict(
            priority=1,
            enabled=True,
            scope1="IsVia",
            descriptor="Solder Mask Expansion (Expansion =1.5mil) (IsVia)",
        )
    )
    peer.sections["pads"][0]["mask"] = [2000, 80000]  # U1 is top-side SMD.
    peer._put(
        "via",
        dict(
            x=500000,
            y=300000,
            hole=8000,
            size=20000,
            net="SIGNAL",
            low_layer="TopLayer",
            high_layer="BottomLayer",
            **via_mask,
        ),
    )
    rows = copper_walk(peer, dict(filter="Component=U1|Name=1", max=20000))["objects"]
    assert rows[0]["left"] == pytest.approx(18.8)
    via = next(r for r in rows if r["kind"] == "via")
    assert [via[k] for k in ("left", "bottom", "right", "top")] == pytest.approx(
        [50 - via_radius, 30 - via_radius, 50 + via_radius, 30 + via_radius]
    )


@pytest.mark.parametrize("fault", ["shift", "unequal", "contraction", "ambiguous", "expanded_track"])
def test_mask_matching_refuses_unproven_geometry(fault, monkeypatch):
    peer, adapter, _ = setup(tracks=[TRACK])
    if fault == "ambiguous":
        # Same centre, different electrical size: the walk gives no mask rule or pad name.
        other = pad("K1", 200000)
        for face in ("top", "mid", "bot"):
            other[face] = ["round", 140000, 140000]
        other["copper"] = [["TopLayer", "round", 140000, 140000, 0, 0, 0]]
        peer.sections["pads"].append(other)
    cap = asyncio.run(capture(adapter))
    handle = peer._handle

    def corrupt(w, p, f):
        raw = handle(w, p, f)
        if w == "pcb.connected_copper":
            row = raw["objects"][0]
            if fault == "shift":
                row["left"] += 0.0002
                row["right"] += 0.0002
            if fault == "unequal":
                row["bottom"] -= 0.1
                row["top"] += 0.1
            if fault == "contraction":
                for edge in ("left", "bottom"):
                    row[edge] += 4.1
                for edge in ("right", "top"):
                    row[edge] -= 4.1
            if fault == "expanded_track":
                next(o for o in raw["objects"] if o["kind"] == "track")["right"] += 0.1
        return raw

    monkeypatch.setattr(peer, "_handle", corrupt)
    assert asyncio.run(connectivity(adapter, cap, patch(cap)))["status"] == "UNKNOWN"


@pytest.mark.parametrize(
    "enabled,extra", [(set(), False), (set(), True), ({"Width"}, False), ({"Clearance"}, False)]
)
def test_missing_enabled_electrical_rules_block_native_drc(tmp_path, enabled, extra):
    peer, _, host, _, _ = operation(tmp_path)
    rules = peer.sections["rules"]["rules"]
    for r in rules:
        r["enabled"] = r["name"] in enabled
    if extra:
        rules.append(
            {**rules[0], "name": "Other", "kind": 9, "descriptor": "Routing Via Style", "enabled": True}
        )
    result = host.native_drc("coverage", BOARD)
    run = result["verification"]["drc"]
    assert (
        not result["ok"] and result["native_drc"] == statuses(result)["required_rule_coverage"] == "UNKNOWN"
    )
    assert run["coverage"]["missing_enabled_kinds"] == sorted(
        {"clearance", "width"} - {s.lower() for s in enabled}
    )
    assert run["coverage"]["status"] == "INCOMPLETE"
    if not enabled and not extra:
        assert not run["complete"] and "no checked rules" in run["error"]


def test_violation_while_required_rule_is_unchecked_fails_absolute_drc(tmp_path):
    peer, _, host, _, _ = operation(tmp_path)
    peer.drc_runs.append(dict(checked=["Clearance"], violations=[marker()]))
    result = host.native_drc("incomplete", BOARD)
    assert not result["ok"] and result["native_drc"] == result["receipt"]["checks"]["status"] == "FAIL"
    assert statuses(result)["required_rule_coverage"] == "UNKNOWN"


@pytest.mark.parametrize(
    "before,after,expected,visible",
    [
        ((0, 0), (105, 0), "FAIL", 100),
        ((101, 0), (102, 0), "FAIL", 0),
        ((101, 0), (100, 1), "FAIL", 0),
        ((101, 0), (90, 5), "FAIL", 0),
        ((101, 0), (95, 0), "UNKNOWN", 0),
    ],
)
def test_truncated_drc_counts_prove_regressions(tmp_path, before, after, expected, visible):
    peer, _, host, request, cap = operation(tmp_path)
    for clearance, width in (before, after):
        peer.drc_runs.append(
            dict(
                violations=[marker(i) for i in range(clearance)]
                + [marker(i, rule="Width") for i in range(width)]
            )
        )
    result = host.native_patch(request, cap, durable=True)
    delta = result["verification"]["violation_delta"]
    assert not result["ok"] and delta["truncated"] and result["native_drc"] == delta["status"] == expected
    assert delta["total_change"] == sum(after) - sum(before)
    assert len(delta["new"]) == len(delta["new_on_touched_net"]) == visible
    if after[1] > before[1]:
        assert list(delta["rule_count_increases"].values()) == [after[1] - before[1]]
    assert not any(w == "application.save_document" for w, _, _ in peer.calls)


@pytest.mark.parametrize("issue", ["cap", "unresolved"])
@pytest.mark.parametrize("foreign,expected", [("GND", "FAIL"), ("", "UNKNOWN")])
def test_partial_walk_preserves_positive_short_evidence(issue, foreign, expected):
    peer, adapter, _ = setup(tracks=[TRACK])
    # J1 sees only itself and the track before the cap. U1 reaches the extra pad.
    peer.sections["pads"].append(
        {**pad("G1", 200000), "net": foreign, "rotation": 37 if issue == "unresolved" else 0}
    )
    if issue == "cap":
        peer.walk_cap = 2
    if issue == "unresolved":
        # Preserve the observed wire prefix, then supply a capture whose custom
        # contour is unavailable. A rotated round pad now has a proven box.
        observations={}
        for name in ("J1","U1"):
            seed=f"Component={name}|Name=1"
            observations[seed]=copper_walk(peer,dict(filter=seed,max=20000))
        peer.probes["pcb.connected_copper"]=observations
        peer.sections["pads"][-1]["copper"][0][1]="custom"
    cap = asyncio.run(capture(adapter))
    r = asyncio.run(connectivity(adapter, cap, patch(cap)))
    assert r["status"] == expected
    assert any(
        w.get("error") and (("cap" if issue == "cap" else "Unresolved") in w["error"]) for w in r["walks"]
    )
    if foreign:
        assert any(s["seed"] == "U1.1" and s["nets"] == ["GND", "SIGNAL"] for s in r["shorts"])
    else:
        assert not r["shorts"]


def test_legacy_report_encoding_preserves_rule_descriptor_and_archives_bytes(tmp_path, monkeypatch):
    peer, _, host, _, _ = operation(tmp_path)
    peer.sections["rules"]["rules"][0]["descriptor"] += " ±1µm at 20°"
    handle = peer._handle

    def encode(w, p, f):
        raw = handle(w, p, f)
        if w == "pcb.run_drc":
            files = peer.document_files
            files.report_html = files.report_html.decode("utf-8").encode("cp1252")
        return raw

    monkeypatch.setattr(peer, "_handle", encode)
    r = host.native_drc("legacy", BOARD)
    run = r["verification"]["drc"]
    assert r["ok"] and r["native_drc"] == "PASS"
    assert any("±1µm at 20°" in row["descriptor"] for row in run["checked_rules"])
    assert (
        host.transactions.journal.directory / run["archive"]
    ).read_bytes() == peer.document_files.report_html


@pytest.mark.parametrize(
    "change,expected",
    [({}, "PASS"), ({"description": "Different board violation"}, "FAIL"), ({"x_mils": 0.011}, "FAIL")],
)
def test_board_level_markers_match_rule_description_and_location(tmp_path, change, expected):
    peer, _, host, request, cap = operation(tmp_path)
    nil = dict(type="", net="", layer="", detail="", x_mils=0, y_mils=0)
    old = {
        **marker(),
        "layer": "",
        "primitive1": nil,
        "primitive2": nil,
        "description": "Board-level violation",
    }
    new = {**old, "x_mils": 0.009, **change}
    peer.drc_runs.extend([dict(violations=[old]), dict(violations=[new])])
    r = host.native_patch(request, cap)
    delta = r["verification"]["violation_delta"]
    assert r["native_drc"] == expected
    assert delta["preexisting"] == ([dict(before=old, after=new)] if expected == "PASS" else [])
    assert delta["new"] == ([new] if expected == "FAIL" else [])


def test_fresh_html_cannot_confirm_a_non_batch_reply(tmp_path, monkeypatch):
    _, _, host, _, cap = operation(tmp_path)
    tx = host.transactions
    original = tx.adapter.run_drc

    async def non_batch():
        reply = await original()
        return SimpleNamespace(fields={**reply.fields, "mode": "interactive"})

    monkeypatch.setattr(tx.adapter, "run_drc", non_batch)
    r = host.native_drc("mode", BOARD)
    assert not r["ok"] and r["native_drc"] == "UNKNOWN"
    assert "Unconfirmed batch source" in r["verification"]["drc"]["error"]


@pytest.mark.parametrize("sx,sy,delta,accepted", [
    (393701, 196850, (0, 0, 0, 0), True),    # odd by even, observed expansions differ by one
    (393701, 196851, (0, 0, 0, 0), True),    # opposite half-to-even rounding gives two
    (393701, 196850, (1, 0, -1, 0), False),  # same centre but expansions differ by three
])
def test_mask_match_tcoord_rect_rounding(sx, sy, delta, accepted):
    # PCB.pas:14721,14842-14847 exports each integral edge of R, in mils.
    # The normalized pad retains its copper diameter in integer native coordinates.
    center = [200000, 300000]
    box = object_box("pad", dict(at=center, rotation=0, stack=[
        dict(shape="rect", size_x=sx, size_y=sy, offset=[0, 0])
    ]))
    mask = 40000
    edges = [round(edge + sign*mask) + adjustment
             for edge, sign, adjustment in zip(box, (-1, -1, 1, 1), delta)]
    row = dict(kind="pad", net="SIGNAL", layer="TopLayer", **dict(zip(EDGES, (v/10000 for v in edges))))
    idx = ({(("pad", "SIGNAL", "toplayer"), center[0]): [("J1.1", box)]}, set())
    if accepted:
        assert map_object(row, idx) == "J1.1"
    else:
        with pytest.raises(EdaError, match="uniform mask expansion"):
            map_object(row, idx)

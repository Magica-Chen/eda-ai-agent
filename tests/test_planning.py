import json

import pytest
from eda_ai_agent.contracts import structure
from eda_ai_agent.errors import EdaError
from eda_ai_agent.service import Service, inspect_patch
from eda_ai_agent.storage import digest


def example_plan(board):
    return dict(
        id="job",
        board_id=board["board_id"],
        base_fingerprint=digest(board),
        units=board["units"],
        order=["a", "b"],
        connections=[
            dict(id="a", net="SIGNAL", source="U1.1", target="J1.1"),
            dict(id="b", net="OTHER", source="N1", target="N2"),
        ],
        budgets=dict(max_total_attempts=12, max_attempts_per_connection=6, max_repair_depth=3),
    )


def crossing(board):
    board["keepouts"] = []
    for name, y in (("N1", 1000), ("N2", 7000)):
        board["pads"].append(dict(board["pads"][0], id=name, net="OTHER", at=[6000, y]))
    board["tracks"] = [
        dict(id="cross", net="OTHER", layer="Top", a=[6000, 1000], b=[6000, 7000], width=250, locked=False)
    ]
    return board


def grant(board, owner="a", **changes):
    return dict(
        dict(
            id="local",
            connection_id=owner,
            region=[500, 500, 11500, 7500],
            layers=["Top", "Bottom"],
            object_ids=["cross"],
            nets=[],
            reservation_ids=[],
            max_deletions=2,
            max_mutations=32,
            expires_on_fingerprint_change=digest(board),
            operator_approval="Operator approved local crossing repair",
        ),
        **changes,
    )


def repair_task(task):
    return dict(
        task,
        grid=500,
        route_layers=["Top", "Bottom"],
        max_vias=2,
        via_spans=[["Top", "Bottom"]],
        via_diameter=400,
        via_drill=150,
    )


def must_fail(code, call, *args, **kwargs):
    with pytest.raises(EdaError) as err:
        call(*args, **kwargs)
    assert err.value.code == code, err.value.as_dict()
    return err.value.details


def failed_job(tmp_path, board, task):
    s = Service(tmp_path)
    s.init(crossing(board))
    spec = example_plan(board)
    s.plan_create(spec)
    must_fail("NO_PATH_IN_SEARCH_GRAPH", s.propose, dict(task, corridor=[500, 3400, 11500, 4600]))
    return s


def test_bounded_repair_restores_neighbour_and_cycles_stop(tmp_path, board, task):
    s = failed_job(tmp_path, board, task)
    before_repair = s.checkpoint()["checkpoint_id"]
    s.plan_authorize("job", grant(board))
    t = repair_task(task)
    patch = s.repair_propose("job", "a", "local", t)["candidate"]
    assert [g["id"] for g in patch["deletions"]] == ["cross"]
    assert [leg["source"] for leg in patch["repair"]["legs"]] == ["U1.1", "N1"]
    assert patch["expected_connectivity_delta"] == dict(connect=[["J1.1", "U1.1"]], disconnect=[])
    assert s.snapshot()["board"] == board
    s.preview(patch)
    must_fail("OUT_OF_SCOPE", inspect_patch, board, patch)
    receipt = s.apply(patch)
    p = s.plan_record("job", "a", operation_id=receipt["operation_id"])["plan"]
    assert p["connections"][0]["status"] == "verified" and p["ripped_by"] == [["a", "b"]]
    live = s.snapshot()["board"]
    # B's failed attempt and grant cannot authorize an oscillation back to A.
    bt = dict(t, net="OTHER", source="N1", target="N2")
    must_fail("SEARCH_BUDGET_EXHAUSTED", s.propose, bt, max_expansions=1)
    target_id = patch["repair"]["legs"][0]["object_ids"][0]
    s.plan_authorize("job", grant(live, "b", id="reverse", object_ids=[target_id]))
    details = must_fail("REPAIR_CYCLE", s.repair_propose, "job", "b", "reverse", bt)
    assert details["connection_ids"] == ["a", "b"]
    assert {c["status"] for c in s.plan_status("job")["plan"]["connections"]} == {"blocked"}
    after_cycle = s.checkpoint()["checkpoint_id"]
    s.restore(before_repair, s.snapshot()["fingerprint"])
    assert s.plan_next("job")["connection"]
    s.restore(after_cycle, s.snapshot()["fingerprint"])
    assert must_fail("REPAIR_CYCLE", s.plan_next, "job")["connection_ids"] == ["a", "b"]


def test_repair_scope_and_durable_attempts(tmp_path, board, task):
    s = failed_job(tmp_path, board, task)
    s.plan_authorize("job", grant(board, object_ids=[], nets=["SIGNAL"]))
    t = repair_task(task)
    details = must_fail("OUT_OF_SCOPE", s.repair_propose, "job", "a", "local", t, ["cross"])
    assert details["needed_ids"] == ["cross"]
    s = Service(tmp_path)
    must_fail("REPEATED_ATTEMPT", s.repair_propose, "job", "a", "local", t, ["cross"])
    s.plan_authorize("job", grant(board, id="small", region=[500, 2000, 11500, 6000]))
    details = must_fail(
        "OUT_OF_SCOPE",
        s.repair_propose,
        "job",
        "a",
        "small",
        dict(t, corridor=[500, 2000, 11500, 6000]),
        ["cross"],
    )
    assert details["needed_ids"] == ["cross"]
    assert s.snapshot()["board"] == board


def test_reservations_at_search_preview_apply_and_expiry(tmp_path, board, task):
    crossing(board)["tracks"] = []
    s = Service(tmp_path)
    s.init(board)
    s.plan_create(example_plan(board))
    t = dict(task, grid=500, corridor=[500, 3000, 11500, 5000])
    old = s.propose(t)["candidate"]
    wall = dict(
        id="lane", owner="b", layers=["Top"], polygon=[[5500, 3000], [6500, 3000], [6500, 5000], [5500, 5000]]
    )
    s.plan_reserve("job", wall)
    for fn in (s.preview, s.apply):
        assert must_fail("RESERVATION_CONFLICT", fn, old)["reservation_ids"] == ["lane"]
    must_fail("RESERVATION_CONFLICT", s.propose, t)
    # Same wall belongs to B and expires on a verified receipt.
    b = s.propose(dict(task, net="OTHER", source="N1", target="N2"))["candidate"]
    s.apply(b)
    assert s.plan_next("job")["reservations"]
    s.plan_record("job", "b", operation_id=b["operation_id"])
    assert not s.plan_next("job")["reservations"]


def test_budget_prim_persistence_and_untrusted_status(tmp_path, board, task):
    crossing(board)
    board["pads"].append(dict(board["pads"][0], id="third", at=[3500, 1500]))
    s = Service(tmp_path)
    s.init(board)
    spec = example_plan(board)
    spec["connections"].append(dict(id="c", net="SIGNAL", source="J1.1", target="third"))
    spec["order"] = ["b", "a", "c"]
    spec["budgets"]["max_total_attempts"] = 1
    p = s.plan_create(spec)["plan"]
    assert p == Service(tmp_path).plan_status("job")["plan"] == s.plan_create(spec)["plan"]
    structure("plan.v1", p)
    assert p["topology_suggestions"][0]["label"] == "non-electrical Prim suggestion"
    assert len(p["topology_suggestions"][0]["edges"]) == 2 and s.plan_next("job")["connection"]["id"] == "b"
    bad = dict(task, corridor=[500, 3400, 11500, 4600])
    must_fail("NO_PATH_IN_SEARCH_GRAPH", s.propose, bad)
    must_fail("REPEATED_ATTEMPT", s.propose, bad)
    assert must_fail("PLAN_STALLED", s.propose, dict(bad, grid=500))["failures"]
    must_fail("NOT_FOUND", s.plan_record, "job", "a", operation_id="claimed-success")


def test_native_plan_requires_journaled_a10_evidence(tmp_path):
    import asyncio
    from eda_ai_agent.native import capture
    from test_native_recovery import operation
    from test_native_normalization import task as native_task

    peer, adapter, host, _, cap = operation(tmp_path)
    board = cap["board"]
    s = Service(tmp_path)
    s.init(board)
    spec = example_plan(board)
    spec.update(connections=spec["connections"][:1], order=["a"])
    s.plan_create(spec)
    patch = s.propose(native_task(board))["candidate"]
    op = patch["operation_id"]
    must_fail("NATIVE_CHECKS_REQUIRED", s.plan_record, "job", "a", operation_id=op, capture=cap)
    result = host.native_patch(patch, cap)
    assert result["status"] == "ACCEPTED", result
    fresh = asyncio.run(capture(adapter))
    must_fail("NATIVE_CHECKS_REQUIRED", s.plan_record, "job", "a", operation_id=op, capture=cap)
    assert (
        s.plan_record("job", "a", operation_id=op, capture=fresh)["plan"]["connections"][0]["status"]
        == "verified"
    )
    assert s.snapshot()["board"] == fresh["board"]


def test_authorized_reservation_exception_is_local_and_expires(tmp_path, board, task):
    crossing(board)["tracks"] = []
    s = Service(tmp_path)
    s.init(board)
    s.plan_create(example_plan(board))
    wall = dict(id="lane", owner="b", layers=["Top"], rect=[5500, 3000, 6500, 5000])
    s.plan_reserve("job", wall)
    t = dict(task, grid=500, corridor=[500, 3000, 11500, 5000])
    must_fail("RESERVATION_CONFLICT", s.propose, t)
    # A grant can permit the reserved overlap without granting any rip-up.
    g = grant(board, region=t["corridor"], object_ids=[], reservation_ids=["lane"], max_deletions=0)
    s.plan_authorize("job", g)
    must_fail("OUT_OF_SCOPE", s.propose, task, plan_id="job", connection_id="a", authorization_id="local")
    p = s.propose(t, plan_id="job", connection_id="a", authorization_id="local")["candidate"]
    cp = s.checkpoint()
    s.apply(p)
    s.restore(cp["checkpoint_id"], s.snapshot()["fingerprint"])
    must_fail("OUT_OF_SCOPE", s.propose, t, plan_id="job", connection_id="a", authorization_id="local")
    s.plan_release("job", "lane")
    must_fail("IDEMPOTENCY_CONFLICT", s.plan_reserve, "job", wall)


def test_net_grant_removes_only_evidenced_neighbour(tmp_path, board, task):
    crossing(board)
    spare = dict(board["tracks"][0], id="spare", a=[6000, 7300], b=[6200, 7300])
    board["tracks"].append(spare)
    s = Service(tmp_path)
    s.init(board)
    s.plan_create(example_plan(board))
    must_fail("NO_PATH_IN_SEARCH_GRAPH", s.propose, dict(task, corridor=[500, 3400, 11500, 4600]))
    s.plan_authorize("job", grant(board, object_ids=[], nets=["OTHER"]))
    p = s.repair_propose("job", "a", "local", repair_task(task))["candidate"]
    assert [d["id"] for d in p["deletions"]] == ["cross"]
    bundle = s.export_bundle(p)
    receipt = s.run_bundle(bundle)
    assert receipt["ok"] and s.run_bundle(bundle)["replayed"]
    assert spare in s.snapshot()["board"]["tracks"]


def test_depth_budget_preserves_board(tmp_path, board, task):
    crossing(board)
    s = Service(tmp_path)
    s.init(board)
    plan = example_plan(board)
    plan["budgets"]["max_repair_depth"] = 0
    s.plan_create(plan)
    s.plan_authorize("job", grant(board))
    must_fail("NO_PATH_IN_SEARCH_GRAPH", s.propose, dict(task, corridor=[500, 3400, 11500, 4600]))
    assert must_fail("PLAN_STALLED", s.repair_propose, "job", "a", "local", repair_task(task))["failures"]
    assert s.snapshot()["board"] == board


def test_repair_neighbour_cannot_use_targets_reservation(tmp_path, board, task):
    s = failed_job(tmp_path, board, task)
    s.plan_reserve(
        "job", dict(id="north-pad", owner="a", layers=["Top", "Bottom"], rect=[5500, 6500, 6500, 7500])
    )
    s.plan_authorize("job", grant(board))
    details = must_fail("RESERVATION_CONFLICT", s.repair_propose, "job", "a", "local", repair_task(task))
    assert details["reservation_ids"] == ["north-pad"]
    s.plan_authorize("job", grant(board, id="exception", reservation_ids=["north-pad"]))
    patch = s.repair_propose("job", "a", "exception", repair_task(task))["candidate"]
    s.preview(patch)


def test_native_plan_rechecks_new_reservation_before_write(tmp_path):
    from test_native_recovery import operation
    from test_native_normalization import task as native_task

    _, _, host, _, cap = operation(tmp_path)
    board = cap["board"]
    s = Service(tmp_path)
    s.init(board)
    plan = example_plan(board)
    plan.update(connections=plan["connections"][:1], order=["a"])
    s.plan_create(plan)
    patch = s.propose(native_task(board))["candidate"]
    other = {**plan, "id": "other"}
    s.plan_create(other)
    s.plan_reserve(
        "other", dict(id="blocked", owner="a", layers=["TopLayer"], rect=[400000, 200000, 500000, 400000])
    )
    must_fail("RESERVATION_CONFLICT", s.native_compile, patch, cap)
    result = host.native_patch(patch, cap)
    assert result["status"] == "REJECTED"
    assert result["error"]["code"] == "RESERVATION_CONFLICT"
    assert all(e["phase"] != "SENT" for e in host.transactions.journal.events)


def test_native_readback_waits_for_verified_walk(tmp_path):
    import asyncio
    from eda_ai_agent.native import capture
    from test_native_recovery import operation
    from test_native_normalization import task as native_task

    peer, adapter, host, _, cap = operation(tmp_path)
    s = Service(tmp_path)
    board = cap["board"]
    s.init(board)
    spec = example_plan(board)
    spec.update(connections=spec["connections"][:1], order=["a"])
    s.plan_create(spec)
    p = s.propose(native_task(board))["candidate"]
    op = p["operation_id"]
    peer.walk_cap = 1
    result = host.native_patch(p, cap)
    assert result["status"] == "READBACK_VERIFIED"
    live = asyncio.run(capture(adapter))
    c = s.plan_record("job", "a", operation_id=op, capture=live)["plan"]["connections"][0]
    assert c["status"] == "applied" and c["last_failure"]["code"] == "NATIVE_CHECKS_REQUIRED"
    peer.walk_cap = 20000
    check = host.native_verify("recheck", op, host.board_path)
    assert check["status"] == "NATIVE_CHECKED"
    c = s.plan_record("job", "a", operation_id=op, capture=live, verification_id="recheck")["plan"][
        "connections"
    ][0]
    assert c["status"] == "verified" and c["verification"] == check["receipt"]["checks"]
    replay = Service(tmp_path).plan_record("job", "a", operation_id=op, capture=live)
    assert replay["plan"]["connections"][0] == c
    must_fail("NATIVE_CHECKS_REQUIRED", s.plan_record, "job", "a", operation_id=op, capture=cap)


def test_interrupted_search_preserves_attempt_charge(tmp_path, board, task, monkeypatch):
    s = Service(tmp_path)
    crossing(board)
    s.init(board)
    s.plan_create(example_plan(board))

    def stop(*args, **kwargs):
        raise InterruptedError("terminated before search returned")

    monkeypatch.setattr("eda_ai_agent.plan_service.propose", stop)
    with pytest.raises(InterruptedError):
        s.propose(task)
    other = Service(tmp_path)
    c = other.plan_status("job")["plan"]["connections"][0]
    assert c["status"] == "failed" and c["last_failure"]["code"] == "ATTEMPT_INTERRUPTED"
    must_fail("REPEATED_ATTEMPT", other.propose, task)
    other.plan_record("job", "a", attempt_key=c["attempts"][0])
    assert other.plan_next("job")["connection"]["id"] == "b"


def test_normalized_board_can_stage_scoped_repair(tmp_path):
    from test_native_edits import setup, TRACK
    from test_native_normalization import task as native_task

    _, _, cap = setup(tracks=[TRACK])
    board = cap["board"]
    s = Service(tmp_path)
    s.init(board)
    spec = example_plan(board)
    spec.update(connections=spec["connections"][:1], order=["a"])
    s.plan_create(spec)
    t = native_task(board)
    must_fail("SEARCH_BUDGET_EXHAUSTED", s.propose, t, max_expansions=1)
    ident = board["tracks"][0]["id"]
    s.plan_authorize("job", grant(board, region=t["corridor"], layers=t["route_layers"], object_ids=[ident]))
    p = s.repair_propose("job", "a", "local", t)["candidate"]
    assert s.preview(p)["checks"]["checks"][0]["status"] == "PASS"
    assert p["deletions"][0]["id"] == ident and p["units"] == board["units"]
    must_fail("NATIVE_EXECUTOR_REQUIRED", s.apply, p)


def test_attempt_identity_uses_effective_task_and_reservations(tmp_path, board, task):
    s = Service(tmp_path)
    s.init(crossing(board))
    s.plan_create(example_plan(board))
    walls = [dict(id=i, owner="b", layers=["Top", "Bottom"], rect=[500, 500, 750, 750]) for i in ("r1", "r2")]
    for wall in walls:
        s.plan_reserve("job", wall)
    t = dict(task, route_layers=["Top", "Bottom"], corridor=[500, 3400, 11500, 4600])
    key = must_fail("NO_PATH_IN_SEARCH_GRAPH", s.propose, t)["attempt_key"]
    for fields in (
        dict(task_id="renamed"),
        dict(decision_summary="Reworded decision"),
        dict(route_layers=["Bottom", "Top"]),
        dict(bend_cost=200, via_cost=12000, max_mutations=288),
        dict(via_diameter=400, via_drill=150, via_cost=9000),
        dict(pad_entries={"source": [1000, 4000], "target": [11000, 4000]}),
        dict(constraint_sources=[], protected_nets=[], excluded_rules=[]),
    ):
        assert must_fail("REPEATED_ATTEMPT", s.propose, dict(t, **fields))["attempt_key"] == key
    other = Service(tmp_path / "different-order")
    other.init(board)
    other.plan_create(example_plan(board))
    for wall in reversed(walls):
        other.plan_reserve("job", dict(wall, layers=["Bottom", "Top"]))
    assert must_fail("NO_PATH_IN_SEARCH_GRAPH", other.propose, t)["attempt_key"] == key
    must_fail("NO_PATH_IN_SEARCH_GRAPH", s.propose, dict(t, grid=500))
    assert len(s.plan_status("job")["plan"]["connections"][0]["attempts"]) == 2


@pytest.mark.parametrize("deletions_permitted", [True, False])
def test_equivalent_repair_grants_and_deletion_sets(tmp_path, board, task, deletions_permitted):
    s = failed_job(tmp_path, board, task)
    t = repair_task(task)
    g = grant(board, object_ids=[], nets=["OTHER"]) if deletions_permitted else grant(board, max_deletions=0)
    for auth in (g, dict(g, id="reissued", operator_approval="Renewed approval", layers=["Bottom", "Top"])):
        s.plan_authorize("job", auth)
    if deletions_permitted:
        patch = s.repair_propose("job", "a", "local", t)["candidate"]
        assert [d["id"] for d in patch["deletions"]] == ["cross"]
    else:
        assert must_fail("OUT_OF_SCOPE", s.repair_propose, "job", "a", "local", t)["needed_ids"] == ["cross"]
    for auth, ids in (("local", ["cross"]), ("reissued", None), ("reissued", ["cross"])):
        must_fail("REPEATED_ATTEMPT", s.repair_propose, "job", "a", auth, t, ids)
    assert len(s.plan_status("job")["plan"]["connections"][0]["attempts"]) == 2


def test_partial_reservation_grant_preserves_clearance(tmp_path, board, task, monkeypatch):
    from eda_ai_agent import planning

    crossing(board)["tracks"] = []
    for pad in board["pads"][:2]:
        pad["at"][1] = 3800
    s = Service(tmp_path)
    s.init(board)
    s.plan_create(example_plan(board))
    t = dict(task, width=200, grid=200, corridor=[500, 3700, 11500, 3900])
    s.plan_reserve("job", dict(id="lane", owner="b", layers=["Top"], rect=[5000, 1000, 6000, 7000]))
    g = grant(board, region=[500, 3000, 11500, 3900], object_ids=[], reservation_ids=["lane"])
    s.plan_authorize("job", g)
    args = dict(plan_id="job", connection_id="a", authorization_id="local")
    # Stage the candidate previously issued under the whole-reservation exemption.
    with monkeypatch.context() as legacy:
        legacy.setattr(planning, "obstacles", lambda *args: [])
        straight = s.propose(t, **args)["candidate"]
    assert all(p["a"][1] == p["b"][1] == 3800 for p in straight["add_tracks"])
    for call in (s.preview, s.apply):
        assert must_fail("RESERVATION_CONFLICT", call, straight)["reservation_ids"] == ["lane"]
    assert must_fail("RESERVATION_CONFLICT", s.propose, t, **args)["reservation_ids"] == ["lane"]
    # A grid row at exact clearance is legal.
    detour = s.propose(dict(t, corridor=g["region"]), **args)["candidate"]
    s.preview(detour)
    s.apply(detour)


def test_rollback_removes_undone_rip_before_reverse_repair(tmp_path, board, task):
    s = failed_job(tmp_path, board, task)
    t = repair_task(task)
    cp0 = s.checkpoint()["checkpoint_id"]
    s.plan_authorize("job", grant(board))
    first = s.repair_propose("job", "a", "local", t)["candidate"]
    s.apply(first)
    cp1 = s.checkpoint()["checkpoint_id"]
    initial_owners = s._state()["plan_owners"]
    attempts = s.plan_status("job")["plan"]["connections"][0]["attempts"]
    s.restore(cp0, s.snapshot()["fingerprint"])
    plan = s.plan_status("job")["plan"]
    assert plan["ripped_by"] == [] and not s._state().get("plan_owners", {}).get("job")
    assert plan["connections"][0]["attempts"] == attempts
    a = s.propose(dict(t, corridor=[500, 3400, 11500, 4600]))["candidate"]
    assert not a["deletions"]
    bottom = next(obj for obj in a["add_tracks"] if obj["layer"] == "Bottom")
    s.apply(a)
    bt = dict(t, source="N1", target="N2", net="OTHER")
    must_fail("SEARCH_BUDGET_EXHAUSTED", s.propose, bt, max_expansions=1)
    g = grant(s.snapshot()["board"], "b", id="reverse", object_ids=["cross", bottom["id"]])
    s.plan_authorize("job", g)
    reverse = s.repair_propose("job", "b", "reverse", bt)["candidate"]
    s.apply(reverse)
    assert s.plan_status("job")["plan"]["ripped_by"] == [["b", "a"]]
    s.restore(cp1, s.snapshot()["fingerprint"])
    assert s.plan_status("job")["plan"]["ripped_by"] == [["a", "b"]]
    assert s._state()["plan_owners"] == initial_owners


def test_repair_capabilities_and_cli_candidate_file(tmp_path, board, task):
    from test_frontend_parity import run_cli

    s = failed_job(tmp_path, board, task)
    s.plan_authorize("job", grant(board))
    args = dict(plan_id="job", connection_id="a", authorization_id="local", task=repair_task(task))
    file = tmp_path / "candidate.json"
    result = run_cli(tmp_path, "route", "repair_propose", "--args", json.dumps(args), "--out", str(file))
    assert result["ok"], result
    assert json.loads(file.read_text()) == result["candidate"]
    for command in ("preview", "apply"):
        assert run_cli(tmp_path, "route", command, "--patch", str(file))["ok"]
    caps = s.capabilities()
    cmd = next(row for row in caps["commands"] if row["name"] == "route.repair_propose")
    assert cmd["implementation_state"] == "partial"
    assert {"failed_connection", "current_operator_grant", "fixture_execution"} <= set(cmd["preconditions"])
    assert {"route.alternatives", "native_compound_repair"} <= set(caps["not_supported"])


def test_fixture_record_uses_proposal_scope_on_signal_only_plane_board(tmp_path, board, task):
    crossing(board)["tracks"] = []
    board["pads"][-1]["at"] = [8000, 1000]
    board["layers"][1]["order"] = 2
    board["layers"].insert(1, dict(id="Power", name="Power", kind="plane", order=1))
    s = Service(tmp_path)
    s.init(board)
    s.plan_create(example_plan(board))
    patch = s.propose(task)["candidate"]
    receipt = s.apply(patch)
    neighbour = s.propose(dict(task, source="N1", target="N2", net="OTHER"))["candidate"]
    s.apply(neighbour)
    assert s.snapshot()["fingerprint"] != receipt["after_fingerprint"]
    c = Service(tmp_path).plan_record("job", "a", operation_id=patch["operation_id"])["plan"]["connections"][
        0
    ]
    assert c["status"] == "verified"
    assert all(row["source_revision"] == s.snapshot()["fingerprint"] for row in c["verification"]["checks"])


def test_concave_reservation_retains_exact_disconnected_slices_by_layer():
    from fractions import Fraction
    from eda_ai_agent import planning
    from eda_ai_agent.geometry import near, stroke

    r = dict(
        id="fork",
        owner="b",
        layers=["Top", "Bottom"],
        polygon=[[0, 0], [14, 3], [14, 12], [11, 12], [11, 5], [4, 5], [4, 12], [0, 12]],
    )
    region = [2, 2, 13, 8]
    c = dict(id="a", status="pending")
    plan = dict(id="job", connections=[c, dict(id="b", status="pending")], reservations=[r])
    grant_scope = dict(layers=["Top"], reservation_ids=["fork"], region=region)
    (ob,) = planning.obstacles({"plans": {"job": plan}}, plan, c, grant_scope)
    faces = ob["faces"]
    assert (Fraction(28, 3), 2) in {point for s in faces["Top"].outer for point in s.points}
    shape = planning.reservation_solid(r)
    # Probe fractional coordinates throughout both arms, the gap and the sloping foot.
    for x in (Fraction(i, 2) + Fraction(1, 7) for i in range(29)):
        for y in (Fraction(j, 2) + Fraction(1, 9) for j in range(25)):
            point = stroke((x, y), (x, y))
            reserved = near(shape, point, contact=True)
            exempt = 2 < x < 13 and 2 < y < 8
            for layer in r["layers"]:
                occupied = any(near(s, point, contact=True) for s in faces[layer].outer)
                assert occupied == (reserved and (layer == "Bottom" or not exempt)), (layer, x, y)

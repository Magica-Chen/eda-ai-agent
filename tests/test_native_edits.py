import asyncio
from copy import deepcopy
import json
from pathlib import Path

import pytest

from eda_ai_agent.altium.adapter import AltiumAdapter
from eda_ai_agent.altium.fake import FakeAltiumTransport
from eda_ai_agent.altium.fake_boards import TOP, BOTTOM, rule
from eda_ai_agent.altium.native_edits import compile_patch
from eda_ai_agent.altium.native_executor import _execute_patch
from eda_ai_agent.capabilities import COMMANDS
from eda_ai_agent.contracts import structure
from eda_ai_agent.errors import EdaError
from eda_ai_agent.native import capture
from eda_ai_agent.service import Service
from eda_ai_agent.storage import canonical

PATH = r"C:\test\edit.PcbDoc"
run = asyncio.run
NET = "SIGNAL"
TRACK = dict(id="route", layer=TOP, net=NET, a=[200000, 300000], b=[800000, 300000], width=5000)
ARC = dict(
    id="bend",
    layer=TOP,
    net=NET,
    center=[500000, 300000],
    radius=300000,
    start_angle=0,
    end_angle=180,
    width=5000,
)
VIA = dict(id="transition", net=NET, at=[400021, 300000], span=[TOP, BOTTOM], diameter=20000, drill=8000)
STYLE = (
    "Routing Via (MinHoleWidth=0.8mil) (MaxHoleWidth=1mil) (PreferredHoleWidth=0.8mil) "
    "(MinWidth=1mil) (MaxWidth=3mil) (PreferedWidth=2mil) (All)"
)


def setup(*, vias=False, tracks=(), arcs=(), path=PATH):
    f = FakeAltiumTransport(path)
    a = AltiumAdapter(f, path)
    if vias:
        f.sections["rules"]["rules"].append(rule("Via Style", 9, STYLE))
        f.probes["pcb.get_drill_pairs"] = dict(
            count=1,
            pairs=[
                dict(
                    index=0,
                    low_layer=TOP,
                    high_layer=BOTTOM,
                    backdrill=False,
                    plot_drill_drawing=True,
                    plot_drill_guide=True,
                    description="Through",
                )
            ],
        )
    for t in tracks:
        f._put(
            "track",
            dict(
                x1=t["a"][0],
                y1=t["a"][1],
                x2=t["b"][0],
                y2=t["b"][1],
                net=t["net"],
                layer=t["layer"],
                width=t["width"],
                locked=t.get("locked", False),
            ),
        )
    for arc in arcs:
        f._put(
            "arc",
            dict(
                cx=arc["center"][0],
                cy=arc["center"][1],
                radius=arc["radius"],
                net=arc["net"],
                layer=arc["layer"],
                width=arc["width"],
                start_angle=arc["start_angle"],
                end_angle=arc["end_angle"],
                locked=arc.get("locked", False),
            ),
        )
    return f, a, run(capture(a))


def patch(cap, *, tracks=(), arcs=(), vias=(), updates=(), deletions=(), connect=True):
    board = cap["board"]
    task = json.loads((Path(__file__).parents[1] / "examples/task.json").read_text())
    task.update(
        units=board["units"],
        route_layers=[TOP],
        width=5000,
        grid=10000,
        corridor=[50000, 100000, 950000, 700000],
        allow_delete_ids=[x["id"] for x in (*updates, *deletions)],
    )
    if vias:
        task.update(via_spans=[[TOP, BOTTOM]], max_vias=2, via_diameter=20000, via_drill=8000)
    return dict(
        schema="eda-ai-agent.patch.v2",
        operation_id="edit-001",
        board_id=board["board_id"],
        units=board["units"],
        base_fingerprint=cap["fingerprint"],
        constraint_fingerprint=cap["rule_fingerprint"],
        task=task,
        add_tracks=list(tracks),
        add_arcs=list(arcs),
        add_vias=list(vias),
        deletions=list(deletions),
        updates=list(updates),
        max_mutations=15,
        expected_connectivity_delta=dict(connect=[["U1.1", "J1.1"]] if connect else [], disconnect=[]),
    )


class MemoryJournal:
    def __init__(self):
        self.events = []

    def record(self, event):
        self.events.append(deepcopy(event))


def apply(a, p, cap, j=None):
    return run(_execute_patch(a, p, cap, j if j is not None else MemoryJournal()))


def guard(cap, kind, **new):
    obj = cap["board"][kind + "s"][0]
    return dict(
        id=obj["id"],
        kind=kind,
        old=dict(net=NET, width=obj["width"], locked=False),
        **({"new": new} if new else {}),
    )


@pytest.mark.parametrize("kind,obj", [("track", TRACK), ("arc", ARC), ("via", VIA)])
def test_addition_and_offline_plan(kind, obj, tmp_path):
    f, a, cap = setup(vias=kind == "via")
    p = patch(
        cap,
        tracks=[TRACK] if kind != "arc" else [],
        arcs=[ARC] if kind == "arc" else [],
        vias=[VIA] if kind == "via" else [],
    )
    cmd = next(c for c in COMMANDS if c.name == "edit.native_compile")
    service = Service(tmp_path)
    calls = len(f.calls)
    plan = compile_patch(p, cap)
    assert service.execute(cmd, dict(patch=p, capture=cap)) == dict(ok=True, plan=plan)
    assert canonical(compile_patch(deepcopy(p), deepcopy(cap))) == canonical(plan)
    assert len(f.calls) == calls
    j = MemoryJournal()
    result = apply(a, p, cap, j)
    assert result["status"] == "READBACK_VERIFIED", result
    assert result["backend"] == "contract_fake" and result["native_drc"] == "NOT_RUN"
    assert [x["phase"] for x in j.events] == ["PREPARED", "SENT", "ACK"] * len(plan["steps"]) + ["OUTCOME"]
    assert j.events[-1]["result"] == result
    step = result["steps"][-1]
    assert step["addresses"] == list(f.rows[kind])
    wire = [params for verb, params, _ in f.calls if verb == step["verb"]][-1]
    assert not any(isinstance(v, float) for v in wire.values())
    if kind == "via":
        assert wire["vias"] == "40.0021,30.0000,2.0000,0.8000,TopLayer,BottomLayer,SIGNAL"


@pytest.mark.parametrize("kind,obj", [("track", TRACK), ("arc", ARC)])
def test_guarded_update_delete_replace(kind, obj):
    f, a, cap = setup(**{kind + "s": [{**obj, "width": 4000}]})
    m = guard(cap, kind, width=5000)
    p = patch(cap, updates=[m], connect=False)
    r = apply(a, p, cap)
    assert r["status"] == "READBACK_VERIFIED", r
    params = next(p for w, p, _ in f.calls if w == "rows.write_rows")
    for g in ("net=SIGNAL", "width=4000", "locked=false", "owner=free", "poured=false", "keepout=false"):
        assert "?" + g in params["rows"]
    assert params["undo"] is params["verify"] is True
    cap = run(capture(a))
    p = patch(cap, deletions=[guard(cap, kind)], tracks=[TRACK], connect=False)
    r = apply(a, p, cap)
    assert r["status"] == "READBACK_VERIFIED", r
    assert [s["verb"] for s in r["steps"]] == ["rows.delete_rows", "rows.create_rows"]
    where = next(p["where"] for w, p, _ in f.calls if w == "rows.delete_rows")
    assert "id=" in where and "locked=false" in where and "width=5000" in where


@pytest.mark.parametrize("kind,obj", [("track", TRACK), ("arc", ARC)])
@pytest.mark.parametrize(
    "fault,code",
    [
        ("locked", "PROTECTED_OBJECT"),
        ("protected", "PROTECTED_OBJECT"),
        ("guard", "STALE_OBJECT"),
        ("ambiguous", "PROTECTED_OBJECT"),
        ("scope", "OUT_OF_SCOPE"),
    ],
)
def test_refuse_existing_target(kind, obj, fault, code, tmp_path):
    f, a, cap = setup(
        **{kind + "s": [{**obj, "locked": fault == "locked"}] * (2 if fault == "ambiguous" else 1)}
    )
    m = guard(cap, kind, width=5001)
    p = patch(cap, updates=[m], connect=False)
    if fault == "scope":
        p["task"]["allow_delete_ids"] = []
    elif fault == "guard":
        m["old"]["width"] += 1
    elif fault == "protected":
        p["task"]["protected_nets"] = [NET]
    with pytest.raises(EdaError) as e:
        Service(tmp_path).native_compile(p, cap)
    assert e.value.code == code
    assert all(not w.startswith("rows.write") for w, _, _ in f.calls)


@pytest.mark.parametrize("kind,obj", [("track", TRACK), ("arc", ARC)])
@pytest.mark.parametrize(
    "change,code",
    [("width", "STALE_OBJECT"), ("locked", "PROTECTED_OBJECT"), ("unrelated", "STALE_SNAPSHOT")],
)
def test_live_preflight(kind, obj, change, code):
    f, a, cap = setup(**{kind + "s": [{**obj, "width": 4000}]})
    p = patch(cap, updates=[guard(cap, kind, width=5000)], connect=False)
    if change == "unrelated":
        f.sections["board"]["origin"][0] += 1
    else:
        next(iter(f.rows[kind].values()))[change] = True if change == "locked" else 4500
    r = apply(a, p, cap)
    assert r["error"]["code"] == code and r["steps"] == []


def test_via_refusals():
    f, a, cap = setup(vias=True)
    p = patch(cap, tracks=[TRACK], vias=[VIA])
    assert apply(a, p, cap)["ok"]
    cap = run(capture(a))
    ident = cap["board"]["vias"][0]["id"]
    for new in (None, {"diameter": 23000}, {"at": [401000, 300000]}, {"span": [TOP, BOTTOM]}):
        m = dict(kind="via", id=ident, old={"at": VIA["at"]})
        p = patch(cap, updates=[dict(m, new=new)] if new else [], deletions=[] if new else [m], connect=False)
        with pytest.raises(EdaError, match="lacks edit evidence") as e:
            compile_patch(p, cap)
        assert e.value.code == "PROTECTED_OBJECT"


@pytest.mark.parametrize(
    "fault,status",
    [
        ("partial", "IN_DOUBT"),
        ("setter_failure", "IN_DOUBT"),
        ("lost_response", "IN_DOUBT"),
        ("timeout_before_consume", "REJECTED"),
    ],
)
def test_failed_batch_stops_before_vias(fault, status):
    f, a, cap = setup(vias=True)
    mid = VIA["at"]
    p = patch(cap, tracks=[{**TRACK, "b": mid}, {**TRACK, "id": "second", "a": mid}], vias=[VIA])
    f.fail_next("rows.create_rows", fault)
    r = apply(a, p, cap)
    assert r["status"] == status and len(r["steps"]) == 1, r
    assert not f.rows["via"]
    if fault in ("partial", "setter_failure"):
        raw = r["steps"][0]["native_result"]
        assert raw["created"] == raw["failed"] == 1 and raw["backend"] == "contract_fake"
        assert (raw["ids"][1] in f.rows["track"]) == (fault == "setter_failure")


@pytest.mark.parametrize("kind,obj", [("track", TRACK), ("arc", ARC), ("via", VIA)])
def test_readback_mismatch_on_successful_ack(monkeypatch, kind, obj):
    f, a, cap = setup(vias=kind == "via")
    p = patch(
        cap,
        tracks=[] if kind == "arc" else [TRACK],
        arcs=[ARC] if kind == "arc" else [],
        vias=[VIA] if kind == "via" else [],
    )
    exchange = f._exchange

    async def changed(verb, params):
        reply = await exchange(verb, params)
        if verb.wire == "pcb.place_vias" or verb.wire == "rows.create_rows" and params["kind"] == kind:
            next(iter(f.rows[kind].values()))["hole" if kind == "via" else "width"] += 1
        return reply

    monkeypatch.setattr(f, "_exchange", changed)
    r = apply(a, p, cap)
    assert r["status"] == "IN_DOUBT" and r["error"]["code"] == "READBACK_MISMATCH", r


@pytest.mark.parametrize("kind,obj", [("track", TRACK), ("arc", ARC)])
def test_delete_overmatch_stops_before_replace(monkeypatch, kind, obj):
    f, a, cap = setup(**{kind + "s": [obj]})
    p = patch(cap, tracks=[TRACK], deletions=[guard(cap, kind)], connect=False)
    exchange = f._exchange

    async def repeated_address(verb, params):
        if verb.wire == "rows.delete_rows":
            # Inject a second iterator hit with the same observed address and geometry.
            f.rows[kind]["duplicate-hit"] = deepcopy(next(iter(f.rows[kind].values())))
        return await exchange(verb, params)

    monkeypatch.setattr(f, "_exchange", repeated_address)
    r = apply(a, p, cap)
    assert r["status"] == "IN_DOUBT" and len(r["steps"]) == 1
    assert r["steps"][0]["native_result"]["removed"] == 2


def test_unrelated_change_after_ack(monkeypatch):
    f, a, cap = setup()
    exchange = f._exchange

    async def unrelated(verb, params):
        reply = await exchange(verb, params)
        if verb.wire == "rows.create_rows":
            f.sections["components"]["components"][0]["comment"] = "changed"
        return reply

    monkeypatch.setattr(f, "_exchange", unrelated)
    r = apply(a, patch(cap, tracks=[TRACK]), cap)
    assert r["status"] == "IN_DOUBT" and "Non-target" in r["error"]["message"]


def test_no_via_rule_fabrication_or_rounding():
    f, a, cap = setup()
    with pytest.raises(EdaError) as e:
        compile_patch(patch(cap, tracks=[TRACK], vias=[VIA]), cap)
    assert e.value.code == "UNSUPPORTED_CONSTRAINT"
    with pytest.raises(EdaError) as e:
        compile_patch(patch(cap, arcs=[{**ARC, "start_angle": 0.00011}]), cap)
    assert e.value.code == "UNSUPPORTED_GEOMETRY"
    with pytest.raises(EdaError) as e:
        compile_patch(patch(cap, arcs=[{**ARC, "net": "OTHER"}]), cap)
    assert e.value.code == "OUT_OF_SCOPE"


def test_unknown_net_skipped_per_placement():
    f, a, _ = setup()
    via = dict(x=4, y=5, size=2000, hole_size=800, low_layer=TOP, high_layer=BOTTOM, net=NET)
    raw = run(a.place_vias([via, {**via, "net": "MISSING"}])).raw
    assert (raw["placed"], raw["failed"], raw["unknown_nets"]) == (1, 1, "MISSING")
    assert len(f.rows["via"]) == 1


def test_delete_update_add_order_and_fresh_guard_between_steps(monkeypatch):
    # Remove a branch, resize the left half, and extend the right half.
    mid = [500000, 300000]
    first = {**TRACK, "b": mid, "width": 4000}
    branch = {**TRACK, "a": mid, "b": [500000, 350000]}
    f, a, cap = setup(tracks=[first, branch])
    left, spur = (next(t for t in cap["board"]["tracks"] if t["a"] == pt) for pt in [TRACK["a"], mid])
    update = dict(id=left["id"], kind="track", old={"width": 4000}, new={"width": 5000})
    delete = dict(id=spur["id"], kind="track", old={"a": mid})
    p = patch(cap, updates=[update], deletions=[delete], tracks=[{**TRACK, "a": mid}])
    plan = compile_patch(p, cap)
    assert [s["verb"] for s in plan["steps"]] == ["rows.delete_rows", "rows.write_rows", "rows.create_rows"]
    r = apply(a, p, cap)
    assert r["ok"] and [s["verb"] for s in r["steps"]] == [s["verb"] for s in plan["steps"]]

    f, a, cap = setup(tracks=[first, branch])
    original = a.capture_raw
    reads_after_write = 0

    async def race():
        nonlocal reads_after_write
        if any(c[0] == "rows.delete_rows" for c in f.calls):
            reads_after_write += 1
            if reads_after_write == 2:
                f.rows["track"][left["native"]["address"]]["locked"] = True
        return await original()

    monkeypatch.setattr(a, "capture_raw", race)
    r = apply(a, p, cap)
    assert [s["verb"] for s in r["steps"]] == ["rows.delete_rows"]
    assert r["error"]["code"] == "PROTECTED_OBJECT" and r["status"] == "IN_DOUBT"


@pytest.mark.parametrize("kind,obj", [("track", TRACK), ("arc", ARC)])
def test_delete_did_not_remove_rejects_unchanged(kind, obj):
    f, a, cap = setup(**{kind + "s": [obj]})
    f.fail_next("rows.delete_rows", "partial")
    p = patch(cap, tracks=[TRACK], deletions=[guard(cap, kind)], connect=False)
    r = apply(a, p, cap)
    assert r["status"] == "REJECTED" and len(r["steps"]) == 1
    assert r["steps"][0]["native_result"]["left"] == 1


@pytest.mark.parametrize("kind,obj", [("track", TRACK), ("arc", ARC)])
def test_update_setter_failure_leaves_partial_geometry(kind, obj):
    f, a, cap = setup(**{kind + "s": [{**obj, "width": 4000}]})
    # Both new fields change while preserving endpoint-to-pad contact.
    changes = dict(width=5000, **({"a": [199990, 300000]} if kind == "track" else {"radius": 300010}))
    p = patch(cap, updates=[guard(cap, kind, **changes)], connect=False)
    f.fail_next("rows.write_rows", "setter_failure")
    r = apply(a, p, cap)
    assert r["status"] == "IN_DOUBT"
    assert r["steps"][0]["native_result"]["results"][0]["ok"] is False


def test_partial_vias_and_unproven_rules():
    f, a, cap = setup(vias=True, tracks=[TRACK])
    p = patch(cap, vias=[VIA, {**VIA, "id": "second", "at": [450001, 300000]}], connect=False)
    f.fail_next("pcb.place_vias", "partial")
    r = apply(a, p, cap)
    assert r["status"] == "IN_DOUBT" and r["steps"][0]["native_result"]["placed"] == 1
    for scoped, backdrill in [(True, False), (False, True)]:
        f, a, _ = setup(vias=True)
        if scoped:
            f.sections["rules"]["rules"][-1]["scope1"] = "InNet('OTHER')"
        f.probes["pcb.get_drill_pairs"]["pairs"][0]["backdrill"] = backdrill
        cap = run(capture(a))
        with pytest.raises(EdaError) as e:
            compile_patch(patch(cap, tracks=[TRACK], vias=[VIA]), cap)
        assert e.value.code == "UNSUPPORTED_CONSTRAINT"


def test_arc_extent_and_clearance_use_entire_sweep():
    f, a, cap = setup()
    p = patch(cap, arcs=[ARC])
    p["task"]["corridor"][3] = 400000  # chord fits, top of the arc does not
    with pytest.raises(EdaError) as e:
        compile_patch(p, cap)
    assert e.value.code == "OUT_OF_SCOPE"
    f, a, cap = setup(tracks=[{**TRACK, "net": "GND", "a": [500000, 590000], "b": [500000, 610000]}])
    with pytest.raises(EdaError) as e:
        compile_patch(patch(cap, arcs=[ARC]), cap)
    assert e.value.code == "GEOMETRY_REJECTED"


def test_compile_rejects_forged_capture_or_changed_session(tmp_path):
    _, _, cap = setup()
    p = patch(cap, tracks=[TRACK])
    forged = deepcopy(cap)
    forged["board"]["protected_nets"].append(NET)
    with pytest.raises(EdaError) as e:
        Service(tmp_path).native_compile(p, forged)
    assert e.value.code == "CAPTURE_INCONSISTENT"
    session = deepcopy(cap["raw_geometry"]["session"])
    session["instance"]["pid"] += 1
    with pytest.raises(EdaError) as e:
        compile_patch(p, cap, session)
    assert e.value.code == "STALE_SNAPSHOT"


@pytest.mark.parametrize("kind,obj", [("track", TRACK), ("arc", ARC), ("via", VIA)])
def test_protected_net_denies_addition(kind, obj):
    f, a, cap = setup(vias=kind == "via")
    p = patch(cap, **{kind + "s": [obj]})
    p["task"]["protected_nets"] = [NET]
    j = MemoryJournal()
    with pytest.raises(EdaError) as e:
        apply(a, p, cap, j)
    assert e.value.code == "PROTECTED_OBJECT" and [v["phase"] for v in j.events] == ["OUTCOME"]
    assert not any(w in ("rows.create_rows", "pcb.place_vias") for w, _, _ in f.calls)


def test_registered_machine_b_handler_and_frontend_gate(tmp_path):
    from eda_ai_agent.altium.native_executor import MachineBExecutor
    from eda_ai_agent.storage import digest

    f, a, cap = setup()
    p = patch(cap, tracks=[TRACK])
    p["base_fingerprint"] = digest(cap["board"])  # route.propose emits this form
    args = dict(patch=p, capture=cap)
    cmd = next(c for c in COMMANDS if c.name == "edit.native_patch")
    assert Service(tmp_path).execute(cmd, args)["error"]["code"] == "NATIVE_EXECUTOR_REQUIRED"
    result = cmd.handler(MachineBExecutor(a, tmp_path / "executor"), **args)
    structure("native-edit-result.v1", result)
    assert result["receipt"]["status"] == result["status"] == "ACCEPTED"


def test_incomplete_postwrite_counter_is_in_doubt(monkeypatch):
    f, a, cap = setup()
    read = a.capture_raw

    async def incomplete():
        raw = await read()
        if f.rows["track"]:
            for which in ("stamp_before", "stamp_after"):
                raw[which]["counts"] = []
        return raw

    monkeypatch.setattr(a, "capture_raw", incomplete)
    r = apply(a, patch(cap, tracks=[TRACK]), cap)
    assert r["status"] == "IN_DOUBT" and r["error"]["code"] == "READBACK_MISMATCH"


def test_partial_arc_batch_retains_each_live_address():
    f, a, cap = setup(tracks=[TRACK])
    arcs = [{**ARC, "id": str(x), "center": [x, 300000], "radius": 20000} for x in (320000, 680000)]
    p = patch(cap, arcs=arcs, connect=False)
    f.fail_next("rows.create_rows", "setter_failure")
    r = apply(a, p, cap)
    raw = r["steps"][0]["native_result"]
    assert r["status"] == "IN_DOUBT" and raw["failed"] == 1
    assert raw["ids"] == list(f.rows["arc"]) and len(raw["ids"]) == 2


@pytest.mark.parametrize("kind", ["track", "arc"])
def test_large_create_batch_binds_each_returned_address(kind):
    if kind == "track":
        f, a, cap = setup()
        items = [
            dict(TRACK, id=f"segment-{i}", a=[200000 + 50000 * i, 300000], b=[250000 + 50000 * i, 300000])
            for i in range(12)
        ]
    else:
        f, a, cap = setup(tracks=[TRACK])
        items = [
            dict(ARC, id=f"bend-{i}", center=[220000 + 50000 * i, 300000], radius=5000) for i in range(12)
        ]
    p = patch(cap, **{kind + "s": items}, connect=kind == "track")
    r = apply(a, p, cap)
    assert r["status"] == "READBACK_VERIFIED", r
    (step,) = r["steps"]
    assert step["native_result"]["ids"] == step["addresses"]
    expected = {x["id"]: x for x in items}
    for label, address in zip(step["targets"], step["addresses"], strict=True):
        obj = f.rows[kind][address]
        if kind == "track":
            assert [obj["x1"], obj["y1"]] == expected[label]["a"]
        else:
            assert [obj["cx"], obj["cy"]] == expected[label]["center"]


@pytest.mark.parametrize("swap", [True, False])
def test_update_identity_checked_after_each_step(swap):
    branches = [dict(TRACK, a=[x, 300000], b=[x, 330000]) for x in (300000, 400000)]
    f, a, cap = setup(tracks=[TRACK, *branches])
    first, second = sorted((x for x in cap["board"]["tracks"] if x["a"] != TRACK["a"]), key=lambda x: x["id"])
    free = dict(a=[600000, 300000], b=[600000, 330000])

    def move(obj, dest):
        return dict(kind="track", id=obj["id"], old={"a": obj["a"]}, new={k: dest[k] for k in ("a", "b")})

    p = patch(cap, updates=[move(second, first), move(first, second if swap else free)], connect=False)
    if swap:
        with pytest.raises(EdaError) as e:
            compile_patch(p, cap)
        assert e.value.code == "AMBIGUOUS_OBJECT" and e.value.details["step"] == 0
        with pytest.raises(EdaError):
            apply(a, p, cap)
        assert not any(w == "rows.write_rows" for w, _, _ in f.calls)
    else:
        assert apply(a, p, cap)["status"] == "READBACK_VERIFIED"


@pytest.mark.parametrize("action", ["delete", "resize", "angle"])
def test_precise_existing_arc_uses_observed_guards_and_converts_only_changes(action):
    angle = 26.565051177078
    f, a, cap = setup(
        tracks=[TRACK], arcs=[dict(ARC, start_angle=angle, width=4000 if action == "resize" else 5000)]
    )
    if action == "delete":
        p = patch(cap, deletions=[guard(cap, "arc")], connect=False)
    else:
        change = {"width": 5000} if action == "resize" else {"start_angle": 26.5651}
        p = patch(cap, updates=[guard(cap, "arc", **change)], connect=False)
    (step,) = compile_patch(p, cap)["steps"]
    if action == "delete":
        assert step["arguments"]["where"]["start_angle"] == 265651
    else:
        (row,) = step["arguments"]["rows"]
        assert row["old"]["start_angle"] == 265651
        assert row["changes"] == ({"width": 5000} if action == "resize" else {"start_angle": 265651})
    assert apply(a, p, cap)["status"] == "READBACK_VERIFIED"
    if action != "delete":
        (obj,) = f.rows["arc"].values()
        assert obj["start_angle"] == (angle if action == "resize" else 26.5651)


@pytest.mark.parametrize("kind,obj", [("track", TRACK), ("arc", ARC)])
@pytest.mark.parametrize("drift", [False, True])
def test_update_readback_ignores_selection_but_checks_other_row_fields(monkeypatch, kind, obj, drift):
    f, a, _ = setup(**{kind + "s": [dict(obj, width=4000)]})
    (target,) = f.rows[kind].values()
    target["selected"] = True
    cap = run(capture(a))
    exchange = f._exchange

    async def redraw(verb, params):
        reply = await exchange(verb, params)
        if verb.wire == "rows.write_rows":
            target["selected"] = False
            if drift:
                target["pattern"] = "unexpected"
        return reply

    monkeypatch.setattr(f, "_exchange", redraw)
    r = apply(a, patch(cap, updates=[guard(cap, kind, width=5000)], connect=False), cap)
    if drift:
        assert r["error"]["code"] == "READBACK_MISMATCH" and r["status"] == "IN_DOUBT"
    else:
        assert r["status"] == "READBACK_VERIFIED"

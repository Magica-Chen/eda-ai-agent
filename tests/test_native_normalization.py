import asyncio
from copy import deepcopy
import json
from pathlib import Path

import pytest

from eda_ai_agent.altium.adapter import AltiumAdapter
from eda_ai_agent.altium.bridge import WireReply
from eda_ai_agent.altium.fake import FakeAltiumTransport
from eda_ai_agent.altium.fake_boards import TOP, BOTTOM, RECT, copper, pad, rule
from eda_ai_agent.altium.normalize import normalize_capture
from eda_ai_agent.capabilities import COMMANDS
from eda_ai_agent.errors import EdaError
from eda_ai_agent.service import Service
from eda_ai_agent.storage import digest
from eda_ai_agent.support import editable_copper, kernel_board

PATH = r"C:\Boards\demo.PcbDoc"
run = asyncio.run


def peer(scenario="simple"):
    f = FakeAltiumTransport(PATH, scenario=scenario)
    return f, AltiumAdapter(f, PATH)


def snapshot(f, page=1500):
    return normalize_capture(run(AltiumAdapter(f, PATH).capture_raw(page)))


def task(board, **changes):
    template = json.loads((Path(__file__).resolve().parents[1] / "examples/task.json").read_text())
    return {
        **template,
        "units": board["units"],
        "route_layers": [TOP],
        "width": 5000,
        "grid": 10000,
        "corridor": [100000, 200000, 900000, 400000],
        **changes,
    }


def refusal(code, fn, *args):
    with pytest.raises(EdaError) as err:
        fn(*args)
    assert err.value.code == code, err.value.as_dict()
    return err.value.details


def test_copy_mismatched_destination_after_write_is_in_doubt(monkeypatch):
    f, adapter = peer()
    exchange = f._exchange

    async def wrong_ack(verb, params):
        r = await exchange(verb, params)
        if verb.wire == "pcb.save_copy_as":
            return WireReply(r.backend, {**r.data, "target": r"C:\elsewhere.PcbDoc"})
        return r

    monkeypatch.setattr(f, "_exchange", wrong_ack)
    dest = r"C:\Boards\copy.PcbDoc"
    details = refusal("IN_DOUBT", run, adapter.save_copy_as(dest))
    assert f.file_exists(dest) and details["expected"] == dest


@pytest.mark.parametrize("scenario", ["simple", "four_layer"])
def test_capture_init_route(tmp_path, monkeypatch, scenario):
    f, adapter = peer(scenario)
    service = Service(tmp_path, upstream_checkout="synthetic", board_path=PATH)
    monkeypatch.setattr(service, "_native_adapter", lambda: adapter)
    capture = service.execute(next(c for c in COMMANDS if c.name == "native.capture"), {})["capture"]
    board = capture["board"]
    assert board["origin"] == [12345, -12345] and board["y_axis"] == "up"
    assert board["units"] == {"name": "altium_coord", "per_mil": 10000}
    assert board["backend"] == capture["backend"] == "contract_fake"
    assert board["constraints"] == capture["constraints"] and board["coverage"] == capture["coverage"]
    assert any("manual" in text for text in board["coverage"]["limitations"])
    assert capture["raw_capture_digest"] == digest(capture["raw_geometry"])
    assert capture["rule_fingerprint"] == digest(board["constraints"])
    assert all(c[0] != "pcb.run_drc" for c in f.calls)
    service.init(board)
    patch = service.propose(task(board))["candidate"]
    assert patch["add_tracks"] and all(t["layer"] == TOP for t in patch["add_tracks"])
    assert not patch["add_vias"]
    if scenario == "four_layer":
        assert [(r["layer"], r["kind"], r["net"]) for r in board["regions"]] == [
            ("InternalPlane1", "split_plane", "GND")
        ]


def test_odd_coordinates_paging_and_stable_identity_on_reopen():
    f, a = peer("paged")
    raw = run(a.capture_raw(page=1))
    first = normalize_capture(raw)
    assert [p["more"] for p in raw["sections"]["copper"]] == [True, True, False]
    tracks = first["board"]["tracks"]
    assert all(t["a"][0] == 12345 and t["native"]["editable"] for t in tracks)
    assert normalize_capture(raw) == first
    assert snapshot(f, page=3)["fingerprint"] == first["fingerprint"]
    run(a.reopen())
    next_capture = snapshot(f)
    assert [t["id"] for t in tracks] == [t["id"] for t in next_capture["board"]["tracks"]]
    assert next_capture["fingerprint"] == first["fingerprint"]
    assert next_capture["raw_capture_digest"] != first["raw_capture_digest"]
    assert [t["native"]["address"] for t in tracks] != [
        t["native"]["address"] for t in next_capture["board"]["tracks"]
    ]
    list(f.rows["track"].values())[0]["locked"] = True
    locked = snapshot(f)
    assert locked["fingerprint"] != first["fingerprint"]


def test_ambiguous_identity_preserves_obstacles_and_protects_pads():
    f, _ = peer("duplicates")
    f.sections["pads"].append(deepcopy(f.sections["pads"][0]))
    board = snapshot(f)["board"]
    identities = {r["id"] for r in board["coverage"]["identity"]}
    tracks = board["tracks"]
    assert len(tracks) == len({t["id"] for t in tracks}) == 3
    assert all(
        t["id"] in identities and "address" not in t["native"] and not editable_copper(t, t["net"])
        for t in tracks
    )
    assert [t["id"] for t in kernel_board(board, task(board))["tracks"]] == [t["id"] for t in tracks]
    assert {"U1.1#1", "U1.1#2"} <= identities
    assert (
        "U1.1#1"
        in refusal("UNSUPPORTED_GEOMETRY", kernel_board, board, task(board, source="U1.1#1"))["object_ids"]
    )


def test_unmatched_layout_row_and_orphan_live_row():
    f, a = peer("paged")
    raw = run(a.capture_raw())
    page = raw["rows"]["track"][0]
    page["rows"][0][page["fields"].index("x1")] += 1
    board = normalize_capture(raw)["board"]
    assert len(board["tracks"]) == 3
    assert len(board["coverage"]["identity"]) == 1
    assert not next(t for t in board["tracks"] if t["id"] == board["coverage"]["identity"][0]["id"])[
        "native"
    ]["editable"]
    orphan = board["coverage"]["unknown"][0]["id"]
    assert orphan in refusal("UNSUPPORTED_GEOMETRY", kernel_board, board, task(board))["object_ids"]


def test_lock_arc_blind_via_and_pour():
    f, _ = peer("complex")
    f._put(
        "track",
        dict(
            x1=12345,
            y1=55555,
            x2=20000,
            y2=55555,
            width=2000,
            net="",
            layer=TOP,
            poured=True,
            pour_net="GND",
            pour="P1",
        ),
    )
    board = snapshot(f)["board"]
    arc, via, track = board["arcs"][0], board["vias"][0], board["tracks"][0]
    assert (
        arc["center"] == [12345, 60000]
        and arc["start_angle"] == 1.2345
        and arc["locked"]
        and arc["native"]["address"]
    )
    assert via["span"] == [TOP, "MidLayer1"] and via["stack"] == [
        {"layer": TOP, "diameter": 20000},
        {"layer": "MidLayer1", "diameter": 20000},
    ]
    assert via["native"]["address"] and not editable_copper(via, via["net"]) and "locked" not in via
    assert (
        track["parent_polygon"] == "P1"
        and track["net"] == "GND"
        and track["native"]["address"]
        and not editable_copper(track, "GND")
    )
    assert board["polygons"][0]["contours"]["outer"][0]["at"] == RECT[0]
    assert "poured" not in board["polygons"][0]
    assert any(i["id"] == via["id"] for i in board["coverage"]["identity"])
    assert refusal("UNSUPPORTED_CONSTRAINT", kernel_board, board, task(board))["pair"] == "DP"


@pytest.mark.parametrize("shape", ["round", "rect", "roundrect", "octagon", "custom", "new-shape"])
def test_stack_hole_shapes_and_untrusted_custom_bounds(shape):
    f, _ = peer()
    p = pad("P", 12345, shape)
    p.update(
        rotation=37.125,
        hole_type="slot",
        hole=12345,
        hole_width=22222,
        hole_rotation=-17.5,
        plated=True,
        layer="MultiLayer",
        copper=[
            [TOP, shape, 40001, 50003, 30, -12345, 987, False],
            [BOTTOM, "round", 44001, 44001, 0, 0, 0, True],
        ],
    )
    f.sections["pads"].append(p)
    board = snapshot(f)["board"]
    obj = next(p for p in board["pads"] if p["id"] == "P.1")
    assert obj["at"][0] == 12345 and obj["rotation"] == 37.125 and obj["plated"]
    assert obj["hole"] == dict(size=12345, shape="slot", width=22222, rotation=-17.5)
    assert (
        obj["stack"][0]["offset"] == [-12345, 987]
        and obj["stack"][0]["corner_percent"] == 30
        and obj["stack"][1]["removed"]
    )
    assert obj["shape"] == (shape if shape != "new-shape" else "custom")
    if obj["shape"] == "custom":
        assert any(r["id"] == obj["id"] and "bounds" not in r for r in board["coverage"]["unsupported"])
        assert obj["id"] in refusal("UNSUPPORTED_GEOMETRY",kernel_board,board,task(board))["object_ids"]
    else:
        modeled=next(p for p in kernel_board(board,task(board))["pads"] if p["id"]==obj["id"])
        assert modeled["faces"][TOP].outer and not modeled["faces"][BOTTOM].inner
        assert modeled["faces"][BOTTOM].drill


def test_region_holes_fills_cutout_true_arc_keepout_and_polygon_arc():
    f, _ = peer()
    hole = [[500, 500], [1000, 500], [1000, 1000]]
    region = copper("region", pts=RECT, holes=[hole], kind=0, copper=True, cutout=False)
    f.sections["copper"] = [
        region,
        {**region, "shape": [[0, 0, 45.5]], "holes": []},
        {**region, "cutout": True, "copper": False, "layer": "Mechanical1", "pts": hole, "holes": []},
        copper("fill", v=[12345, 20, 45678, 1111, 22.5]),
        {**copper("fill", v=[0, 0, 20, 30, 0]), "keepout": True},
        copper(
            "polygon", name="arc-bound", pour_over=False, pts=[[10, 0, 0, 0, 10, 0, 90], [0, 10], [0, 0]]
        ),
    ]
    board = snapshot(f)["board"]
    assert board["regions"][0]["contours"]["holes"][0][-1]["at"] == hole[0]
    assert board["fills"][0]["rect"] == [12345, 20, 45678, 1111] and board["fills"][0]["rotation"] == 22.5
    assert board["outline"]["cutouts"][0][-1]["at"] == hole[0]
    arc = board["polygons"][0]["contours"]["outer"][1]
    assert arc == dict(kind="arc", at=[0, 10], center=[0, 0], radius=10, start_angle=0, end_angle=90)
    rejected = refusal("UNSUPPORTED_GEOMETRY", kernel_board, board, task(board))["object_ids"]
    assert {r["kind"] for r in board["coverage"]["unsupported"]} == {
        "region",
        "keepout",
    }
    assert {r["id"] for r in board["coverage"]["unsupported"]} <= set(rejected)


def test_top_only_width_and_full_rule_provenance():
    f, _ = peer()
    board = snapshot(f)["board"]
    w = next(r for r in board["constraints"]["rules"] if r["kind"] == "width")
    assert w["native"]["known_width_layers"] == [TOP] and w["native"]["other_layer_width"] == "unknown"
    assert (
        refusal("UNSUPPORTED_CONSTRAINT", kernel_board, board, task(board, route_layers=[TOP, BOTTOM]))[
            "rule"
        ]
        == "Width"
    )
    r = rule("Length 2", 99, "Matched Length Constraint")
    r.update(priority=7, scope1="InNetClass('bus')", scope2="IsTrack")
    f.sections["rules"]["rules"].append(r)
    capture = snapshot(f)
    native = next(n for n in capture["constraints"]["rules"] if n["name"] == r["name"])
    assert native["mandatory"] and native["enabled"] and native["origin"] == "native_rule"
    assert (native["priority"], native["scope1"], native["scope2"]) == (7, r["scope1"], r["scope2"])
    assert native["native"]["ordinal"] == 99 and native["native"]["descriptor"] == r["descriptor"]
    assert capture["rule_fingerprint"] != digest(board["constraints"])
    assert (
        refusal("UNSUPPORTED_CONSTRAINT", kernel_board, capture["board"], task(board))["rule"] == r["name"]
    )


@pytest.mark.parametrize(
    "fault",
    [
        "stamp",
        "wrong_file",
        "unread",
        "capped",
        "truncated",
        "count",
        "decimal",
        "rule_mismatch",
        "missing_width",
        "layer_mismatch",
    ],
)
def test_reject_incomplete_or_inconsistent_evidence(fault):
    f, a = peer("stamp_change" if fault == "stamp" else "paged")
    if fault == "stamp":
        refusal("CAPTURE_INCONSISTENT", run, a.capture_raw())
        return
    raw = run(a.capture_raw(page=1))
    expected = "CAPTURE_INCOMPLETE"
    if fault == "wrong_file":
        raw["sections"]["board"][0]["file"] = r"C:\Other.PcbDoc"
        expected = "WRONG_DOCUMENT"
    elif fault == "unread":
        raw["sections"]["copper"].pop()
    elif fault == "capped":
        raw["stackup"]["capped"] = True
    elif fault == "truncated":
        raw["rows"]["via"][0]["truncated"] = True
    elif fault == "count":
        raw["drill_pairs"]["count"] = 1
    elif fault == "decimal":
        raw["sections"]["pads"][0]["pads"][0]["x"] = 12345.0
    elif fault == "rule_mismatch":
        raw["rule_properties"]["Width"]["priority"] += 1
        expected = "CAPTURE_INCONSISTENT"
    elif fault == "missing_width":
        raw["design_rules"]["rules"].pop()
        raw["design_rules"]["count"] -= 1
        expected = "CAPTURE_INCONSISTENT"
    elif fault == "layer_mismatch":
        raw["stackup"]["layers"][0]["name"] = "other"
        expected = "CAPTURE_INCONSISTENT"
    refusal(expected, normalize_capture, raw)


def test_nonuniform_pair_clearance_and_edge_table_unknown():
    f, a = peer()
    raw = run(a.capture_raw())
    raw["rule_properties"]["Clearance"]["object_clearances"]["Track-Track"] = 0.1001
    board = normalize_capture(raw)["board"]
    assert refusal("UNSUPPORTED_CONSTRAINT", kernel_board, board, task(board))["rule"] == "Clearance"
    f.sections["rules"]["rules"].append(rule("Edge", 63, "Board Outline Clearance"))
    f.sections["rules"]["typed"].append(dict(name="Edge", gap=12345))
    board = snapshot(f)["board"]
    edge = next(r for r in board["constraints"]["rules"] if r["name"] == "Edge")
    assert edge["values"]["clearance"] == 12345 and edge["native"]["per_object_clearance"] == "unknown"
    assert refusal("UNSUPPORTED_CONSTRAINT", kernel_board, board, task(board))["rule"] == "Edge"


def test_missing_multilayer_pad_face_blocks_routing():
    f, _ = peer()
    p = f.sections["pads"][0]
    p["layer"] = "MultiLayer"
    p["copper"][0].append(False)
    board = snapshot(f)["board"]
    assert (
        p["comp"] + ".1" in refusal("UNSUPPORTED_GEOMETRY", kernel_board, board, task(board))["object_ids"]
    )


def test_ambiguous_keepout_conflict_blocks_geometry():
    _, adapter = peer("duplicates")
    raw = run(adapter.capture_raw())
    rows = raw["rows"]["track"][0]
    rows["rows"][0][rows["fields"].index("keepout")] = True
    board = normalize_capture(raw)["board"]
    blocked = refusal("UNSUPPORTED_GEOMETRY", kernel_board, board, task(board))["object_ids"]
    assert set(blocked) == {t["id"] for t in board["tracks"]}


def test_orphan_identity_retains_raw_coord_obstacle():
    _, adapter = peer("paged")
    raw = run(adapter.capture_raw())
    rows = raw["rows"]["track"][0]
    rows["rows"][1][rows["fields"].index("x1")] = 23457
    board = normalize_capture(raw)["board"]
    (orphan,) = board["coverage"]["unknown"]
    assert orphan["native"] == {"kind": "track", "editable": False}
    assert orphan["unmatched_count"] == 1 and orphan["row_evidence"][0]["x1"] == 23457


def test_native_room_without_pair_and_disabled_rules():
    f, _ = peer("complex")
    f.sections["classes"]["diff_pairs"] = []
    f.probes["pcb.get_differential_pairs"] = {"count": 0, "pairs": []}
    board = snapshot(f)["board"]
    assert refusal("UNSUPPORTED_CONSTRAINT", kernel_board, board, task(board))["rule"] == "Room1"
    room = next(r for r in board["constraints"]["rules"] if r["name"] == "Room1")
    assert room["native"]["room"]["bbox"] == [0, 0, 400000, 400000]
    f.sections["rules"]["rules"][-1]["enabled"] = False
    f.probes["pcb.get_room_rules"]["room_rules"][0]["enabled"] = False
    board = snapshot(f)["board"]
    assert any(r["kind"] == "room" and not r["enabled"] for r in board["constraints"]["rules"])
    blocked = refusal("UNSUPPORTED_GEOMETRY", kernel_board, board, task(board))["object_ids"]
    assert board["vias"][0]["id"] in blocked and "C1.1" in blocked


def test_backend_tags_cannot_upgrade_fake_evidence():
    _, adapter = peer()
    raw = run(adapter.capture_raw())
    raw["session"]["backend"] = "pinned_upstream"
    refusal("CAPTURE_INCONSISTENT", normalize_capture, raw)


def wire_rows(raw, kind):
    return [dict(zip(p["fields"], cells)) for p in raw["rows"][kind] for cells in p["rows"]]


def test_realistic_capture_routes_clear_corridor_and_names_touching_obstacles(tmp_path, monkeypatch):
    f, adapter = peer("realistic")
    service = Service(tmp_path, upstream_checkout="synthetic", board_path=PATH)
    monkeypatch.setattr(service, "_native_adapter", lambda: adapter)
    capture = service.execute(next(c for c in COMMANDS if c.name == "native.capture"), {})["capture"]
    board, raw = capture["board"], capture["raw_geometry"]
    copper = [o for page in raw["sections"]["copper"] for o in page["copper"]]
    hatch = [o for o in copper if o["in_polygon"]]
    assert len(hatch) == 3 and all(o["net"] == "" and o["pour_net"] == "GND" for o in hatch)
    hatch_rows = [row for row in wire_rows(raw, "track") if row["poured"]]
    assert {r["net"] for r in hatch_rows} == {"GND"}
    assert {t["native"]["address"] for t in board["tracks"]} == {r["id"] for r in hatch_rows}
    assert all(t["parent_polygon"] == "HATCH" and not t["native"]["editable"] for t in board["tracks"])
    arc, via, polygon = board["arcs"][0], board["vias"][0], board["polygons"][0]
    (arc_row,) = wire_rows(raw, "arc")
    assert arc["native"]["address"] == arc_row["id"] and arc_row["start_angle"] == 265651
    assert arc["start_angle"] == 26.565051177078 and raw["arc_angle_text"][0][0] == "26.565051177078"
    (via_row,) = wire_rows(raw, "via")
    assert (
        via["native"]["address"] == via_row["id"] and via_row["size"] == 8000 and via["diameter"] == 24000
    )
    assert [s["diameter"] for s in via["stack"]] == [38000, 22000] and not via["native"]["editable"]
    text = wire_rows(raw, "text")
    assert len(text) == raw["stamp_before"]["counts"][8] == 2 * len(raw["stamp_before"]["parts"]) + 1
    assert {r["role"] for r in text} == {"designator", "comment", "free"}
    assert {d["geometry"]["layer"] for d in board["native_setup"]["non_copper"]} == {
        "TopOverlay",
        "BottomOverlay",
        "Mechanical1",
        "Mechanical17",
        "DrillGuide",
        "DrillDrawing",
        "TopSolder",
        "BottomSolder",
        "TopPaste",
        "BottomPaste",
    }
    assert not board["coverage"]["unknown"]
    (text_issue,) = board["coverage"]["unsupported"]
    assert text_issue["kind"] == "text" and text_issue["bounds"] == [670000, 640000, 710000, 665000]
    service.init(board)
    proposal = service.propose(task(board))["candidate"]
    assert proposal["add_tracks"] and not proposal["add_vias"]
    blocked = refusal(
        "UNSUPPORTED_GEOMETRY",
        service.propose,
        task(board, net="NEAR", source="U2.1", target="J2.1", corridor=[100000, 600000, 900000, 700000]),
    )
    assert blocked["object_ids"] == [text_issue["id"]]


@pytest.mark.parametrize(
    ("degrees", "row_angle"), [(0.00005, 0), (0.00025, 2), (-0.00025, -2), (26.565051177078, 265651)]
)
def test_arc_join_uses_rows_round_and_modulo(degrees, row_angle):
    f, adapter = peer()
    f._put(
        "arc",
        dict(
            cx=300000,
            cy=250000,
            radius=13457,
            width=4001,
            layer=TOP,
            net="GND",
            start_angle=degrees,
            end_angle=360.0,
        ),
    )
    raw = run(adapter.capture_raw())
    (record,) = wire_rows(raw, "arc")
    assert (record["start_angle"], record["end_angle"]) == (row_angle, 3600000)
    page = raw["rows"]["arc"][0]
    page["rows"][0][page["fields"].index("end_angle")] = 0
    result = normalize_capture(raw)
    (arc,) = result["board"]["arcs"]
    assert arc["native"]["address"] == record["id"] and (arc["start_angle"], arc["end_angle"]) == (
        degrees,
        360,
    )
    assert not result["coverage"]["unknown"]


def test_quantized_arc_collision_and_coincident_vias_stay_uneditable():
    f, _ = peer()
    for a in (26.565051, 26.565052):
        f._put(
            "arc",
            dict(
                cx=50500,
                cy=550000,
                radius=4000,
                width=2000,
                layer=TOP,
                net="GND",
                start_angle=a,
                end_angle=87.0,
            ),
        )
    for size in (18000, 22000):
        f._put(
            "via",
            dict(x=55500, y=550000, size=size, hole=8000, low_layer=TOP, high_layer=BOTTOM, net="GND"),
        )
    board = snapshot(f)["board"]
    objects = board["arcs"] + board["vias"]
    assert len(objects) == 4 and all(
        o["native"]["editable"] is False and "address" not in o["native"] for o in objects
    )
    assert {i["id"] for i in board["coverage"]["identity"]} == {o["id"] for o in objects}


@pytest.mark.parametrize(
    ("layer", "keepout"),
    [("TopOverlay", True), ("KeepOutLayer", False), ("Mechanical1025", False), ("Unknown", False)],
)
def test_layer_partition_keeps_routing_restrictions(layer, keepout):
    f, _ = peer()
    f.sections["copper"].append(
        {**copper("fill", v=[200000, 200000, 400000, 400000, 0]), "layer": layer, "keepout": keepout}
    )
    board = snapshot(f)["board"]
    (issue,) = board["coverage"]["unsupported"]
    assert refusal("UNSUPPORTED_GEOMETRY", kernel_board, board, task(board))["object_ids"] == [issue["id"]]


def test_unmatched_non_copper_row_with_uncertain_keepout_still_blocks():
    _, adapter = peer("realistic")
    raw = run(adapter.capture_raw())
    page = raw["rows"]["track"][0]
    fields = page["fields"]
    row = next(r for r in page["rows"] if r[fields.index("layer")] == "TopOverlay")
    row[fields.index("x1")] += 1
    assert not normalize_capture(raw)["coverage"]["unknown"]
    row[fields.index("keepout")] = None
    board = normalize_capture(raw)["board"]
    (orphan,) = board["coverage"]["unknown"]
    assert orphan["id"] in refusal("UNSUPPORTED_GEOMETRY", kernel_board, board, task(board))["object_ids"]


@pytest.mark.parametrize("layer", [TOP, "KeepOutLayer", "Unknown", "Mechanical18"])
def test_text_bounds_and_stamp_reconciliation(layer):
    f, adapter = peer()
    f._put(
        "text",
        dict(
            role="free",
            layer=layer,
            text="A",
            shown="A",
            left=200000,
            bottom=280000,
            right=240000,
            top=320000,
        ),
    )
    raw = run(adapter.capture_raw(page=1))
    board = normalize_capture(raw)["board"]
    assert len(raw["rows"]["text"]) == 5 and len(board["native_setup"]["text"]) == 5
    if layer == "Mechanical18":
        assert not board["coverage"]["unsupported"]
    else:
        (issue,) = board["coverage"]["unsupported"]
        assert refusal("UNSUPPORTED_GEOMETRY", kernel_board, board, task(board))["object_ids"] == [
            issue["id"]
        ]
    raw["rows"]["text"].pop()
    raw["rows"]["text"][-1]["more"] = False
    refusal("CAPTURE_INCOMPLETE", normalize_capture, raw)


def test_text_projection_is_fixed_and_read_only():
    f, adapter = peer()
    run(adapter.read_rows("text", limit=1))
    read_params = next(p for cmd, p, _ in f.calls if cmd == "rows.read_rows")
    assert read_params == dict(
        doc="pcb",
        kind="text",
        fields="id,owner,designator,role,layer,text,shown,left,bottom,right,top,locked",
        where="",
        offset=0,
        limit=1,
        target_document=PATH,
    )
    for wire, args in (
        ("rows.write_rows", dict(rows=[dict(id="1", old={"layer": TOP}, changes={"layer": BOTTOM})])),
        ("rows.create_rows", dict(rows=[{}])),
        ("rows.delete_rows", dict(where=dict(id="1", net="A", locked=False))),
        ("rows.read_rows", dict(where={"layer": TOP})),
        ("rows.read_rows", dict(include_pours=True)),
    ):
        calls = len(f.calls)
        refusal("INVALID_NATIVE_PARAMS", run, adapter._dispatch(wire, kind="text", **args))
        assert len(f.calls) == calls


def test_board_outline_rule_remains_mandatory_without_typed_gap():
    f, _ = peer()
    f.sections["rules"]["rules"].append(rule("Clearance at edge", 97, "Board Outline Clearance Constraint"))
    capture = snapshot(f)
    constraints = capture["constraints"]
    edge = next(r for r in constraints["rules"] if r["name"] == "Clearance at edge")
    assert edge["kind"] == "edge_clearance" and not edge["supported"] and edge["values"] == {}
    assert constraints["native_evidence"]["boundary_only"] is False
    board = capture["board"]
    assert refusal("UNSUPPORTED_CONSTRAINT", kernel_board, board, task(board))["rule"] == edge["name"]
    exclusion = [dict(name=edge["name"], reason="No typed gap")]
    assert (
        refusal("UNSUPPORTED_CONSTRAINT", kernel_board, board, task(board, excluded_rules=exclusion))[
            "rule"
        ]
        == edge["name"]
    )
    f.sections["rules"]["rules"][-1]["enabled"] = False
    board = snapshot(f)["board"]
    assert board["constraints"]["native_evidence"]["boundary_only"] and kernel_board(board, task(board))


def test_diagnostics_are_raw_only_and_domain_changes_affect_fingerprints():
    _, adapter = peer()
    raw = run(adapter.capture_raw())
    before = normalize_capture(raw)
    note = {
        "ensure_note": "focus",
        "outdated_note": "age",
        "next_step": "continue",
        "new_bridge_note": 12345,
    }
    for record in [
        raw["layer_info"],
        raw["stackup"],
        raw["stackup"]["layers"][0],
        raw["layer_info"]["electrical_layers"][0],
        raw["design_rules"],
        *raw["design_rules"]["rules"],
        *raw["rule_properties"].values(),
    ]:
        record.update(note)
    after = normalize_capture(raw)
    assert (before["fingerprint"], before["constraints"]) == (after["fingerprint"], after["constraints"])
    assert (
        after["rule_fingerprint"] == before["rule_fingerprint"]
        and after["raw_capture_digest"] != before["raw_capture_digest"]
    )
    assert after["raw_geometry"]["rule_properties"]["Width"]["new_bridge_note"] == 12345
    raw["stackup"]["layers"][0]["copper_thickness_mils"] += 0.001
    assert normalize_capture(raw)["fingerprint"] != after["fingerprint"]
    raw["rule_properties"]["Width"]["settings"] = {"tolerance": 5}
    changed = normalize_capture(raw)
    width = lambda cap: next(r for r in cap["constraints"]["rules"] if r["name"] == "Width")
    assert (
        changed["rule_fingerprint"] != after["rule_fingerprint"]
        and width(changed)["source_revision"] != width(after)["source_revision"]
    )


def test_previous_capture_cannot_exclude_misclassified_outline_rule():
    f, _ = peer()
    f.sections["rules"]["rules"].append(rule("Board edge", 97, "Board Outline Clearance Constraint"))
    board = snapshot(f)["board"]
    edge = next(r for r in board["constraints"]["rules"] if r["name"] == "Board edge")
    edge["kind"] = "unresolved_native_rule"
    board["constraints"]["native_evidence"]["boundary_only"] = True
    scope = task(board, excluded_rules=[dict(name="Board edge", reason="Legacy capture lacks typed gap")])
    assert refusal("UNSUPPORTED_CONSTRAINT", kernel_board, board, scope)["rule"] == "Board edge"


def test_missing_text_bounds_block_even_a_distant_corridor():
    f, _ = peer()
    f._put(
        "text",
        dict(
            role="free", layer=TOP, text="C", shown="C", left=500000, bottom=None, right=520000, top=750000
        ),
    )
    board = snapshot(f)["board"]
    (issue,) = board["coverage"]["unsupported"]
    assert "bounds" not in issue and refusal("UNSUPPORTED_GEOMETRY", kernel_board, board, task(board))[
        "object_ids"
    ] == [issue["id"]]


def test_poured_arc_resolves_polygon_net_and_keeps_free_arc_distinct():
    f, adapter = peer()
    obj = dict(
        cx=50001, cy=650002, radius=12000, width=1500, layer=TOP, start_angle=31.5678234567, end_angle=330.0
    )
    poured = f._put("arc", {**obj, "net": "", "poured": True, "pour": "Hatch", "pour_net": "PWR"})
    free = f._put("arc", {**obj, "net": "OTHER"})
    cap = snapshot(f)
    arcs = {o["native"]["address"]: o for o in cap["board"]["arcs"]}
    assert (
        arcs[poured]["net"] == "PWR"
        and arcs[poured]["parent_polygon"] == "Hatch"
        and not arcs[poured]["native"]["editable"]
    )
    assert arcs[free]["net"] == "OTHER" and arcs[free]["native"]["editable"]
    assert not cap["coverage"]["unknown"] and not cap["coverage"]["identity"]


def test_full_stack_via_fake_write_preserves_nominal_size():
    f, adapter = peer("realistic")
    (row,) = run(adapter.read_rows("via")).fields["rows"]
    run(adapter.write_rows("via", [dict(id=row["id"], old={"size": 8000}, changes={"size": 10000})]))
    cap = snapshot(f)
    (via,) = cap["board"]["vias"]
    assert wire_rows(cap["raw_geometry"], "via")[0]["size"] == 10000
    assert via["diameter"] == 24000 and via["native"]["address"] == row["id"]

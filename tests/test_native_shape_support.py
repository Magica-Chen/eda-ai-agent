import asyncio

import pytest

from eda_ai_agent.altium.connectivity import connectivity
from eda_ai_agent.altium.fake_boards import TOP, rule
from eda_ai_agent.altium.fake_encoders import copper_walk
from eda_ai_agent.errors import EdaError
from eda_ai_agent.geometry import connected_pad_pairs
from eda_ai_agent.native import capture
from eda_ai_agent.routing import propose
from eda_ai_agent.service import inspect_patch
from eda_ai_agent.support import kernel_board
from test_native_edits import setup, apply, patch
from test_native_normalization import peer, snapshot, task


@pytest.mark.parametrize("shape", ["rect", "roundrect", "octagon", "round"])
def test_native_shape_access_readback_and_walk(shape):
    f, adapter, _ = setup()
    p = f.sections["pads"][0]
    p.update(x=p["x"] + 3, y=p["y"] + 11, rotation=90)
    for side in ("top", "mid", "bot"):
        p[side] = [shape, 40101, 20000]
    p["copper"] = [[TOP, shape, 40101, 20000, 30, 17, 3]]
    cap = asyncio.run(capture(adapter))
    candidate = propose(cap["board"], task(cap["board"]))
    assert candidate["evidence"]["access_tracks"]
    # PCB.pas:14842-14847,29087-29110. Rotated local offset (-3,+17),
    # width on world X = 20000, plus the default 40000 mask on each side.
    row = copper_walk(f, dict(filter="Component=U1|Name=1", max=20000))["objects"][0]
    assert row["left"] == 15 and row["right"] == 25
    assert apply(adapter, candidate, cap)["status"] == "READBACK_VERIFIED"
    live = asyncio.run(capture(adapter))
    checked = asyncio.run(connectivity(adapter, live, candidate))
    assert checked["status"] == "PASS" and checked["pairs"] == [["J1.1", "U1.1"]]


def test_realistic_recapture_changed_text_layer_leaves_route_through_supported_shapes():
    f, _ = peer("realistic")
    # Move the artwork onto a mechanical layer, then recapture all native source evidence.
    text = next(o for o in f.rows["text"].values() if o["text"] == "ID")
    text["layer"] = "Mechanical1"
    cap = snapshot(f)
    board = cap["board"]
    request = task(board, net="NEAR", source="U2.1", target="J2.1", corridor=[100000, 580000, 900000, 720000])
    modeled = kernel_board(board, request)
    assert modeled["vias"][0]["layers"] == ["MidLayer1", "BottomLayer"]
    assert {s["id"] for s in modeled["solids"]} == {board[k][0]["id"] for k in ("arcs", "polygons")}
    inspect_patch(board, propose(board, request))


def test_native_hole_rule_needs_typed_gap_and_both_universal_scopes():
    f, _ = peer()
    header = rule("Hole Gap", 52, "Hole To Hole Clearance")
    f.sections["rules"]["rules"].append(header)
    board = snapshot(f)["board"]
    with pytest.raises(EdaError, match="Mandatory rule"):
        kernel_board(board, task(board))
    # PCB.pas:29720-29732 includes a typed integer gap for kind 52.
    f.sections["rules"]["typed"].append(dict(name="Hole Gap", gap=12501))
    board = snapshot(f)["board"]
    assert kernel_board(board, task(board))["rules"]["hole_clearance"] == 12501
    header["scope2"] = "InNet('A')"
    board = snapshot(f)["board"]
    with pytest.raises(EdaError, match="Mandatory rule"):
        kernel_board(board, task(board))


def test_observed_walk_only_rejects_a_partial_span_when_visited():
    f, adapter = peer("four_layer")
    cap = snapshot(f)
    request = patch(cap, connect=False)
    # The native walk itself supplies membership and TCoordRect. The contract
    # fake intentionally requires observed replies for a partial-span via.
    probes = {}
    for name in ("J1", "U1"):
        key = f"Component={name}|Name=1"
        probes[key] = copper_walk(f, dict(filter=key, max=20000))
    f._put(
        "via",
        dict(
            x=200000,
            y=300000,
            net="SIGNAL",
            hole=8000,
            size=20000,
            low_layer="MidLayer1",
            high_layer="BottomLayer",
        ),
    )
    f.probes["pcb.connected_copper"] = probes
    cap = snapshot(f)
    result = asyncio.run(connectivity(adapter, cap, request))
    assert result["status"] == "PASS"
    raw = probes["Component=U1|Name=1"]
    raw["objects"].append(
        dict(kind="via", layer="MultiLayer", net="SIGNAL", left=15, bottom=25, right=25, top=35)
    )
    raw["total"] += 1
    raw["vias"] += 1
    result = asyncio.run(connectivity(adapter, cap, request))
    assert result["status"] == "UNKNOWN" and "Blind" in result["error"]


def test_native_walk_respects_poured_region_hole_and_fill():
    from eda_ai_agent.altium.fake_boards import copper

    f, adapter, _ = setup()
    # Child region covers U1. J1 sits inside a clearance hole; a fill can bridge it.
    poly = [[150000, 250000], [850000, 250000], [850000, 350000], [150000, 350000]]
    hole = [[770000, 270000], [830000, 270000], [830000, 330000], [770000, 330000]]
    region = dict(copper("region", pts=poly, holes=[hole], kind=0, copper=True, cutout=False), net="SIGNAL")
    f.sections["copper"].append(region)
    for bridged in (False, True):
        if bridged:
            f.sections["copper"].append(
                dict(copper("fill", v=[750000, 295000, 800000, 305000, 0]), net="SIGNAL")
            )
        cap = asyncio.run(capture(adapter))
        p = patch(cap, connect=bridged)
        result = asyncio.run(connectivity(adapter, cap, p))
        assert result["status"] == "PASS"
        assert bool(result["pairs"]) == bridged
        assert bool(connected_pad_pairs(kernel_board(cap["board"], p["task"]))) == bridged


def test_hole_rule_ordinal_does_not_override_short_circuit_descriptor():
    f, _ = peer()
    header = rule("Short", 52, "Short-Circuit Constraint (Allowed=No) (All),(All)")
    f.sections["rules"]["rules"].append(header)
    f.sections["rules"]["typed"].append(dict(name="Short", gap=20000))
    board = snapshot(f)["board"]
    normalized = next(r for r in board["constraints"]["rules"] if r["name"] == "Short")
    assert normalized["kind"] == "unresolved_native_rule" and not normalized["supported"]
    with pytest.raises(EdaError, match="Mandatory rule") as exc:
        kernel_board(board, task(board))
    assert exc.value.code == "UNSUPPORTED_CONSTRAINT"


@pytest.mark.parametrize("capped", [False, True])
def test_unresolved_raw_via_span_cannot_prove_short(capped):
    f, adapter = peer("four_layer")
    request = patch(snapshot(f), connect=False)
    probes = {}
    for comp in ("U1", "J1"):
        key = f"Component={comp}|Name=1"
        probes[key] = copper_walk(f, dict(filter=key, max=20000))
    f._put(
        "via",
        dict(
            x=200000,
            y=300000,
            net="GND",
            hole=8000,
            size=20000,
            low_layer="MidUnmapped",
            high_layer="BottomLayer",
        ),
    )
    f.probes["pcb.connected_copper"] = probes
    cap = snapshot(f)
    assert not cap["board"]["vias"]
    assert any(i["reason"] == "Unresolved via span" for i in cap["board"]["coverage"]["unknown"])
    assert asyncio.run(connectivity(adapter, cap, request))["status"] == "PASS"
    walk = probes["Component=U1|Name=1"]
    walk["objects"].append(
        dict(kind="via", layer="MultiLayer", net="GND", left=15, bottom=25, right=25, top=35)
    )
    walk["total"] += 1
    walk["vias"] += 1
    walk["nets"].append("GND")
    walk["capped"] = capped
    result = asyncio.run(connectivity(adapter, cap, request))
    assert result["status"] == "UNKNOWN" and result["shorts"] == []

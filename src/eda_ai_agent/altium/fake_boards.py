"""Small pinned-wire observations for exercising capture offline."""

from itertools import combinations_with_replacement

TOP, BOTTOM = "TopLayer", "BottomLayer"
RECT = [[0, 0], [1000000, 0], [1000000, 800000], [0, 800000]]
NUMBERS = {TOP: 1, BOTTOM: 32, "MidLayer1": 2, "InternalPlane1": 39}


def pad(owner, x, shape="round"):
    face = [shape, 20000, 20000]
    return dict(
        comp=owner,
        name="1",
        x=x,
        y=300000,
        rotation=0,
        layer=TOP,
        net="SIGNAL",
        mode=0,
        simple=True,
        top=face,
        mid=face,
        bot=face,
        copper=[[TOP, *face, 0, 0, 0]],
        hole=0,
        hole_type="round",
        hole_width=0,
        hole_rotation=0,
        plated=False,
        tent=[False, False],
        from_hole=False,
        mask=None,
    )


def rule(name, kind, descriptor):
    return dict(
        name=name, kind=kind, descriptor=descriptor, priority=1, scope1="All", scope2="All", enabled=True
    )


def design(header):
    return dict(
        name=header["name"],
        rule_kind=header["kind"],
        descriptor=header["descriptor"],
        priority=header["priority"],
        scope_1=header["scope1"],
        scope_2=header["scope2"],
        comment="",
        enabled=header["enabled"],
        drc_enabled=True,
        from_schematic=False,
    )


def clearance_cells():
    kinds = ("Track", "Arc", "SMDPad", "THPad", "Via", "Fill", "Poly", "Region", "Text")
    return {f"{a}-{b}": 0.1 for a, b in combinations_with_replacement(kinds, 2)}


def copper(primitive, **data):
    return dict(
        k=primitive,
        layer=TOP,
        net="GND",
        comp="",
        keepout=False,
        in_polygon=False,
        pour="",
        pour_net="",
        **data,
    )


def observations(path, scenario):
    if scenario not in (
        "simple",
        "four_layer",
        "complex",
        "duplicates",
        "paged",
        "stamp_change",
        "realistic",
    ):
        raise ValueError(f"Unknown fake board {scenario}")
    ids = [TOP, BOTTOM]
    if scenario in ("complex", "four_layer", "realistic"):
        ids[1:1] = ["InternalPlane1", "MidLayer1"]
    layers = [
        dict(id=l, name=l, order=i, kind="plane" if l == "InternalPlane1" else "signal", copper=13780)
        for i, l in enumerate(ids)
    ]
    split = (
        [dict(layer="InternalPlane1", net="GND", regions=[dict(pts=RECT, holes=[])])]
        if len(ids) == 4
        else []
    )
    pads = [pad("U1", 200000), pad("J1", 800000)]
    rules = [
        rule("Clearance", 0, "Clearance Constraint (Gap=0.1mil)"),
        rule("Width", 2, "Width Constraint (Min=0.2mil) (Max=1mil) (Preferred=0.5mil)"),
    ]
    typed = [dict(name="Clearance", gap=1000), dict(name="Width", min=2000, max=10000, preferred=5000)]
    rooms, pairs, copper_rows, live = [], [], [], []
    probes = {}
    if scenario == "complex":
        pads.append(pad("C1", 400000, "custom"))
        live.extend(
            [
                (
                    "arc",
                    dict(
                        cx=12345,
                        cy=60000,
                        radius=30000,
                        start_angle=1.2345,
                        end_angle=90.0,
                        width=5000,
                        layer=TOP,
                        net="GND",
                        locked=True,
                    ),
                ),
                (
                    "via",
                    dict(
                        x=500000,
                        y=400000,
                        size=20000,
                        hole=8000,
                        low_layer=TOP,
                        high_layer="MidLayer1",
                        net="GND",
                    ),
                ),
            ]
        )
        copper_rows.append(copper("polygon", name="P1", pour_over=True, pts=RECT))
        pairs = [dict(name="DP", positive="SIGNAL", negative="SIGNAL_N")]
        rooms = [dict(name="Room1", scope="All", confine_in=True, bbox=[0, 0, 400000, 400000])]
        rules.append(rule("Room1", 11, "Room Definition"))
        probes["pcb.get_room_rules"] = dict(
            count=1,
            room_rules=[
                dict(
                    name="Room1",
                    enabled=True,
                    scope_1="All",
                    kind="ConfineIn",
                    comment="",
                    x1=0,
                    y1=0,
                    x2=40,
                    y2=40,
                )
            ],
        )
        probes["pcb.get_differential_pairs"] = dict(
            count=1,
            pairs=[
                dict(
                    name="DP",
                    positive_net="SIGNAL",
                    negative_net="SIGNAL_N",
                    pos_length_mils=0,
                    neg_length_mils=0,
                    skew_mils=0,
                    both_routed=False,
                )
            ],
        )
    if scenario == "realistic":
        for ref, x in (("U2", 200000), ("J2", 800000)):
            pads.append({**pad(ref, x), "y": 650000, "net": "NEAR"})
        pour = [[360000, 625000], [455000, 625000], [455000, 675000], [360000, 675000]]
        copper_rows.append(copper("polygon", name="HATCH", pour_over=False, pts=pour))
        for x in (380000, 400000, 420000):
            live.append(
                (
                    "track",
                    dict(
                        x1=x,
                        y1=625000,
                        x2=x,
                        y2=675000,
                        width=5000,
                        net="",
                        layer=TOP,
                        poured=True,
                        pour_net="GND",
                        pour="HATCH",
                    ),
                )
            )
        live.append(
            (
                "arc",
                dict(
                    cx=500000,
                    cy=650000,
                    radius=25000,
                    start_angle=26.56505117707799,
                    end_angle=360.0,
                    width=5000,
                    net="GND",
                    layer=TOP,
                ),
            )
        )
        live.append(
            (
                "via",
                dict(
                    x=610000,
                    y=650000,
                    size=24000,
                    hole=8000,
                    low_layer="MidLayer1",
                    high_layer=BOTTOM,
                    net="GND",
                    layer_sizes={TOP: 8000, "MidLayer1": 38000, BOTTOM: 22000},
                ),
            )
        )
        live.append(
            (
                "text",
                dict(
                    layer=TOP,
                    role="free",
                    text="ID",
                    shown="ID",
                    left=670000,
                    bottom=640000,
                    right=710000,
                    top=665000,
                ),
            )
        )
        for layer in (
            "TopOverlay",
            "BottomOverlay",
            "Mechanical1",
            "Mechanical17",
            "TopSolder",
            "BottomSolder",
            "TopPaste",
            "BottomPaste",
            "DrillGuide",
            "DrillDrawing",
        ):
            live.append(
                (
                    "track",
                    dict(
                        x1=200000,
                        y1=295000,
                        x2=230000,
                        y2=300000,
                        width=5000,
                        layer=layer,
                        net="",
                        owner="component",
                        designator="U1",
                        pattern="test",
                    ),
                )
            )
    if scenario in ("paged", "duplicates"):
        for i in range(3):
            y = 12345 if scenario == "duplicates" else 12345 + i * 10000
            live.append(("track", dict(x1=12345, y1=y, x2=60000, y2=y, width=4000, layer=TOP, net="GND")))
    components = [
        dict(
            ref=p["comp"],
            x=p["x"],
            y=p["y"],
            rotation=0,
            layer=TOP,
            locked=False,
            footprint="test",
            bbox=[p["x"] - 10000, p["y"] - 10000, p["x"] + 10000, p["y"] + 10000],
            mech=[],
            bodies=[],
            comment="",
            height=0,
        )
        for p in pads
    ]
    sections = dict(
        board=dict(
            file=path,
            origin=[12345, -12345],
            outline=RECT,
            layers=layers,
            mech_layers=[],
            split_planes=split,
        ),
        pads=pads,
        copper=copper_rows,
        components=dict(components=components),
        rules=dict(rules=rules, typed=typed, rooms=rooms),
        classes=dict(net_classes=[], diff_pairs=pairs),
    )
    return sections, probes, live

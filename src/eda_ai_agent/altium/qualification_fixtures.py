"""Synthetic disposable boards for offline qualification and fault injection."""

from copy import deepcopy

from .adapter import AltiumAdapter
from .fake import FakeAltiumTransport
from .fake_boards import TOP, BOTTOM, pad, rule
from ..routing import propose

VIA_STYLE = (
    "Routing Via (MinHoleWidth=0.8mil) (MaxHoleWidth=1mil) (PreferredHoleWidth=0.8mil) "
    "(MinWidth=1mil) (MaxWidth=3mil) (PreferedWidth=2mil) (All)"
)


def track(peer, start, end, *, net="SIGNAL", locked=False):
    peer._put(
        "track",
        dict(x1=start[0], y1=start[1], x2=end[0], y2=end[1], net=net, layer=TOP, width=5000, locked=locked),
    )


def fixture_adapter(case, path):
    peer = FakeAltiumTransport(path)
    if case == "B04":
        peer.sections["rules"]["rules"].append(rule("Via Style", 9, VIA_STYLE))
        peer.probes["pcb.get_drill_pairs"] = dict(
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
    elif case == "B05":
        track(peer, [200000, 300000], [800000, 300000])
    elif case == "B06":
        track(peer, [200000, 400000], [400000, 400000], locked=True)
    elif case == "B07":
        track(peer, [440000, 290000], [490000, 340000], net="GND")
        track(peer, [440000, 260000], [500000, 320000], net="GND")
    elif case == "B08":
        peer.sections["pads"].append(dict(pad("K1", 200000), y=400000))
        track(peer, [200000, 300000], [200000, 400000])
    elif case == "B02":
        peer.sections["board"]["layers"][0]["name"] = "Signal face"
    return peer, AltiumAdapter(peer, path)


def task_for(board):
    return dict(
        schema="eda-ai-agent.task.v2",
        mode="agent_only",
        task_id="qualification",
        net="SIGNAL",
        source="U1.1",
        target="J1.1",
        units=board["units"],
        route_layers=[TOP],
        width=5000,
        grid=10000,
        max_vias=0,
        via_spans=[],
        corridor=[50000, 100000, 950000, 700000],
        allow_delete_ids=[],
        constraint_sources=["board.constraints"],
        decision_summary="Join the synthetic test pads.",
    )


def fixture_patch(case, cap, algorithm="astar", **limits):
    board = cap["board"]
    task = task_for(board)
    if case == "B07":
        task["corridor"] = [100000, 260000, 900000, 340000]
    if case == "B05":
        task["allow_delete_ids"] = [board["tracks"][0]["id"]]
    if case == "B04":
        # A05 can resolve native via-style descriptors during compilation. The
        # general solver deliberately refuses those unprojected mandatory rules.
        first, last = ([200000, 300000], [800000, 300000])
        patch = dict(
            schema="eda-ai-agent.patch.v2",
            operation_id="through-via",
            board_id=board["board_id"],
            units=board["units"],
            base_fingerprint=cap["fingerprint"],
            constraint_fingerprint=cap["rule_fingerprint"],
            task=task,
            max_mutations=2,
            add_tracks=[dict(id="trace", net="SIGNAL", layer=TOP, width=5000, a=first, b=last)],
            updates=[],
            deletions=[],
            add_arcs=[],
            expected_connectivity_delta=dict(connect=[["U1.1", "J1.1"]], disconnect=[]),
        )
        patch["task"].update(max_vias=1, via_diameter=20000, via_drill=8000, via_spans=[[TOP, BOTTOM]])
        patch["add_vias"] = [
            dict(
                id="through",
                at=[400000, 300000],
                span=[TOP, BOTTOM],
                net="SIGNAL",
                diameter=20000,
                drill=8000,
            )
        ]
        return patch
    patch = propose(board, task, algorithm, **limits)
    if case == "B05":
        # Replace the straight section with a three-segment offset route.
        points = [[200000, 300000], [250000, 350000], [750000, 350000], [800000, 300000]]
        template = patch["add_tracks"][0]
        patch["add_tracks"] = [
            dict(template, id=f"replacement-{i}", a=a, b=b)
            for i, (a, b) in enumerate(zip(points, points[1:]))
        ]
    elif case == "partial":
        first = patch["add_tracks"][0]
        patch["add_tracks"] = [dict(first, b=[500000, 300000]), dict(first, id="second", a=[500000, 300000])]
    elif case == "B06":
        obj = board["tracks"][0]
        patch["task"]["allow_delete_ids"] = [obj["id"]]
        patch["deletions"] = [dict(kind="track", id=obj["id"], old=dict(locked=obj["locked"]))]
    elif case == "B09":
        patch["base_fingerprint"] = "0" * 64
    elif case == "B14":
        patch["task"] = dict(deepcopy(task), impedance_ohms=50)
    return patch

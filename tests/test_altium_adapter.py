import asyncio
from dataclasses import FrozenInstanceError
import subprocess

import pytest

from eda_ai_agent.altium.abi import ABI, SECTIONS, Reopen
from eda_ai_agent.altium.adapter import AltiumAdapter
from eda_ai_agent.altium.bridge import PIN, PinnedUpstreamTransport, WireReply, verify_checkout
from eda_ai_agent.altium.fake import FakeAltiumTransport, FakeCommandError
from eda_ai_agent.capabilities import COMMANDS
from eda_ai_agent.errors import EdaError
from eda_ai_agent.service import Service


PATH = r"C:\Boards\tiny_eda_ai_test.PcbDoc"
COPY = r"C:\Boards\copy.PcbDoc"
TRACK = dict(x1=-13, y1=36, x2=750011, y2=36, width=40001, net="A", layer="TopLayer")
ARC = dict(
    cx=101, cy=321, radius=120000, width=40000, start_angle=123, end_angle=900456, net="A", layer="TopLayer"
)
VIA = dict(
    x=-1, y=123456789, size=45678, hole_size=12345, low_layer="TopLayer", high_layer="BottomLayer", net="A"
)
run = asyncio.run


@pytest.fixture
def pair():
    peer = FakeAltiumTransport(PATH)
    return AltiumAdapter(peer, PATH), peer


# Inventory lines 298-313, plus generic editing, file, script and UI aliases.
EXCLUDED = """
pcb.autoroute pcb.route_round pcb.autoroute_apply pcb_autoroute pcb_route_round pcb_autoroute_apply
generic.run_process generic.launch_command application.run_process application.execute_menu application.set_active_document
pcb.unroute pcb.gloss pcb.clean_net pcb.tidy_tracks pcb_tidy_tracks pcb.lock_net_routing
pcb.set_rules_enabled pcb.set_rule_properties pcb.create_design_rule pcb.set_design_rule pcb.delete_design_rule pcb.set_drill_pair pcb.physical_stack
generic.modify_object generic.delete_object generic.batch_modify generic.batch_delete generic.modify_objects generic.delete_objects pcb.delete_object pcb.delete_selected
pcb.dump_free_primitives pcb.apply_free_primitives pcb.apply_geometry_map pcb_apply_geometry_map
project.restore checkpoint.put_back app_restore_checkpoint
app_canvas app_invoke_element app_click_menu app_press_dialog_button app_drive_dialogs uiauto.click
application.run_script RunScript RunScriptFile RunScriptText script.eval pcb_route_path
""".split()


@pytest.mark.parametrize("verb", EXCLUDED)
def test_reject_excluded_verb_without_any_transport_call(pair, verb):
    adapter, peer = pair
    with pytest.raises(EdaError, match="outside") as exc:
        run(adapter._dispatch(verb))
    assert exc.value.code == "NATIVE_VERB_DENIED" and peer.calls == []


@pytest.mark.parametrize(
    ("key", "args"),
    [
        ("pcb.run_drc", {"allow_modal": True}),
        ("pcb.connected_copper", {"component": "U1|Layer=Bottom", "pad": "1"}),
        ("pcb.get_layout_model", {"section": "text"}),
        ("pcb.place_vias", {"rows": [{**VIA, "net": "A|1"}]}),
        ("pcb.place_vias", {"rows": [{**VIA, "x": 1.0}]}),
        ("rows.create_rows", {"kind": "track", "rows": [{**TRACK, "y1": True}]}),
        ("rows.create_rows", {"kind": "via", "rows": [VIA]}),
        ("rows.write_rows", {"kind": "via", "rows": [{"id": "1", "old": {"net": "A"}, "changes": {"x": 0}}]}),
        ("rows.delete_rows", {"kind": "via", "where": {"id": "1", "net": "A", "locked": False}}),
        ("rows.delete_rows", {"kind": "track", "where": {"net": "A"}}),
        (
            "rows.delete_rows",
            {"kind": "track", "where": {"id": "4`locked=true", "net": "A", "locked": False}},
        ),
        ("application.save_document", {"file_path": COPY}),
        ("application.close_document", {"discard_changes": True}),
        ("application.get_edited_documents", {"acknowledge_lost": True}),
        ("pcb.save_copy_as", {"destination": "relative.PcbDoc"}),
        ("pcb.save_copy_as", {"destination": PATH.upper()}),
        (Reopen.OPEN, {"parameters": "FileName=anything"}),
    ],
)
def test_fixed_and_typed_parameters(pair, key, args):
    adapter, peer = pair
    with pytest.raises(EdaError) as exc:
        run(adapter._dispatch(key, **args))
    assert exc.value.code == "INVALID_NATIVE_PARAMS" and peer.calls == []


@pytest.mark.parametrize("field,value", [("script_version", "old"), ("protocol_version", 1)])
def test_reject_host_version_before_board_access(pair, field, value):
    adapter, peer = pair
    setattr(peer, field, value)
    with pytest.raises(EdaError) as exc:
        run(adapter.create_tracks([TRACK]))
    assert exc.value.code == "VERSION_MISMATCH" and [c[0] for c in peer.calls] == ["application.ping"]


@pytest.mark.parametrize("focus", ["", COPY])
def test_recheck_focus_before_each_mutation_and_front_board_read(pair, focus):
    adapter, peer = pair
    run(adapter.create_tracks([TRACK]))
    peer.focus = focus
    for op, args in [
        (adapter.place_vias, ([VIA],)),
        (adapter.read_rows, ("track",)),
        (adapter.exit_active_command, ()),
        (adapter.release, ()),
        (adapter.save, ()),
        (adapter.claim, ()),
    ]:
        peer.calls.clear()
        with pytest.raises(EdaError) as exc:
            run(op(*args))
        assert exc.value.code == "WRONG_DOCUMENT"
        assert peer.calls == [("application.get_active_document", {"front": True}, 30)]
    run(adapter.focus_board())
    assert peer.focus == PATH


@pytest.mark.parametrize(
    "fault,code,count",
    [
        ("modal", "NATIVE_NOT_SENT", 0),
        ("modal_consumed", "IN_DOUBT", 0),
        ("timeout_before_consume", "NATIVE_NOT_SENT", 0),
        ("lost_response", "IN_DOUBT", 1),
    ],
)
def test_uncertain_ack_never_retries_or_invents_success(pair, fault, code, count):
    adapter, peer = pair
    peer.fail_next("rows.create_rows", fault)
    with pytest.raises(EdaError) as exc:
        run(adapter.create_tracks([TRACK]))
    assert exc.value.code == code
    assert exc.value.details["upstream_code"] == "ALTIUM_TIMEOUT"
    if fault in ("modal", "modal_consumed"):
        details = exc.value.details["upstream_details"]
        assert details["dialogs"]["summary"] and details["request_withdrawn"] is (fault == "modal")
        if fault == "modal_consumed":
            assert details["raised_by"]["command"] == "rows.create_rows"
    assert len(peer.rows["track"]) == count
    assert sum(c[0] == "rows.create_rows" for c in peer.calls) == 1


def test_cells_pagination_guards_and_partial_batches(pair):
    adapter, peer = pair
    peer.fail_next("rows.create_rows", "partial")
    c = run(adapter.create_tracks([TRACK, {**TRACK, "width": 50000}]))
    assert c.fields["failed"] == 1 and c.fields["created"] == 1
    ident = c.fields["ids"][0]
    run(adapter.create_arcs([ARC]))
    peer.fail_next("pcb.place_vias", "partial")
    assert run(adapter.place_vias([VIA, VIA])).fields["failed"] == 1
    wire = peer.calls[-1][1]["vias"]
    assert wire.split("|")[0] == "-0.0001,12345.6789,4.5678,1.2345,TopLayer,BottomLayer,A"
    for kind, expected in [
        ("track", TRACK),
        ("arc", ARC),
        ("via", {"x": -1, "size": VIA["size"], "y": VIA["y"]}),
    ]:
        result = run(adapter.read_rows(kind, {"net": "A"}))
        row = result.fields["rows"][0]
        assert all(row[k] == v and type(row[k]) is type(v) for k, v in expected.items())
        assert result.raw["rows"][0][0] == row["id"]
    update = {"id": ident, "old": {"width": TRACK["width"], "locked": False}, "changes": {"width": 90001}}
    assert run(adapter.write_rows("track", [update])).fields["written"] == 1
    with pytest.raises(EdaError) as exc:
        run(adapter.write_rows("track", [update]))
    assert exc.value.details["upstream_code"] == "ROWS_REFUSED"
    peer.fail_next("rows.write_rows", "partial")
    update["old"] = {"width": 90001}
    partial = run(adapter.write_rows("track", [update]))
    assert partial.fields["failed"] == partial.fields["written"] == 1
    via_id = run(adapter.read_rows("via")).fields["rows"][0]["id"]
    assert (
        run(
            adapter.write_rows("via", [{"id": via_id, "old": {"size": 45678}, "changes": {"size": 50001}}])
        ).fields["written"]
        == 1
    )
    sections = run(adapter.read_sections(SECTIONS, page=1))
    assert len(sections.raw["copper"]) == len(sections.fields["copper"]) == 3
    assert all(p["backend"] == "contract_fake" for p in sections.raw["copper"])
    pred = {"id": ident, "net": "A", "locked": False, "width": 90001}
    assert run(adapter.delete_rows("track", {**pred, "width": 17})).fields["removed"] == 0
    assert run(adapter.delete_rows("track", pred)).fields["removed"] == 1
    for wire, params, timeout in peer.calls:
        if ABI[wire].target == "focused":
            assert params["target_document"] == PATH
        if wire.startswith("rows."):
            assert "units" not in params and params["doc"] == "pcb"
        assert timeout == ABI[wire].timeout


def test_stale_even_when_geometry_counts_equal(pair):
    adapter, peer = pair
    peer.fail_next("pcb.get_layout_model", "stale_stamp")
    with pytest.raises(EdaError) as exc:
        run(adapter.read_sections(["board", "pads"]))
    assert exc.value.code == "STALE_SNAPSHOT"


def test_save_copy_reopen_and_new_live_addresses(pair):
    adapter, peer = pair
    ident = run(adapter.create_tracks([TRACK])).fields["ids"][0]
    checkpoint = run(adapter.save_copy_as(COPY))
    assert checkpoint.fields["written"] and peer.disk[COPY.lower()]["track"][ident]["net"] == "A"
    assert run(adapter.edited_documents()).fields["documents"]
    with pytest.raises(EdaError) as exc:
        run(adapter.close())
    assert exc.value.details["upstream_code"] == "MODIFIED"
    report = run(adapter.reopen())
    assert report.fields["reopened"] and peer.focus == PATH
    assert run(adapter.read_rows("track")).fields["rows"][0]["id"] != ident
    reopen = [p for v, p, _ in peer.calls if v == "application.run_process"]
    assert reopen == [
        {"process_name": "WorkspaceManager:OpenObject", "parameters": "ObjectKind=Document|FileName=" + PATH}
    ]
    assert run(adapter.claim()).fields["document"] == PATH
    assert run(adapter.owners()).fields["documents"][0]["held"]
    assert run(adapter.release()).fields["released"] == [PATH.upper()]


def test_probe_fields_and_fake_provenance(pair):
    adapter, peer = pair
    peer.probes["pcb.get_rule_properties"] = {
        "Clearance": dict(name="Clearance", rule_kind=0, enabled=True, priority=1, descriptor="Clearance")
    }
    peer.drc_runs.append({"confirmed": False})
    peer.probes["pcb.connected_copper"] = {
        "Component=U1|Name=1": dict(total=1, capped=False, nets=["A"], objects=[{"kind": "pad"}])
    }
    for op in [
        adapter.read_rules,
        adapter.layer_info,
        adapter.stackup,
        adapter.unrouted,
        adapter.exit_active_command,
        adapter.drill_pairs,
        adapter.room_rules,
        adapter.differential_pairs,
        adapter.diff_pair_rules,
        lambda: adapter.rule_properties("Clearance"),
        lambda: adapter.dominant_rule("U1.1", rule_name="Clearance"),
        lambda: adapter.connected_copper("U1", "1"),
        adapter.run_drc,
    ]:
        r = run(op())
        assert r.backend == r.raw["backend"] == "contract_fake" and r.native_validation == "NOT_RUN"
        with pytest.raises(FrozenInstanceError):
            r.native_validation = "PASS"
        with pytest.raises(EdaError) as exc:
            r.require_native_evidence()
        assert exc.value.code == "NATIVE_EVIDENCE_REQUIRED"
    assert not r.fields["drc_confirmed"]
    assert peer.calls[-1] == ("pcb.run_drc", {"allow_modal": False, "target_document": PATH}, 120)
    walk = next(p for v, p, _ in peer.calls if v == "pcb.connected_copper")
    assert walk["select"] is walk["clear_selection"] is False
    assert walk["filter"] == "Component=U1|Name=1"


def test_frontend_reads_through_adapter(tmp_path, monkeypatch, pair):
    adapter, _ = pair
    service = Service(tmp_path, upstream_checkout="test", board_path=PATH)
    monkeypatch.setattr(service, "_native_adapter", lambda: adapter)
    commands = {c.name: c for c in COMMANDS}
    session = service.execute(commands["native.session"], {})["session"]
    assert session["native_validation"] == "NOT_RUN" and session["backend"] == "contract_fake"
    assert session["instance"]["pid"] and session["commit"] == PIN["commit"]
    capture = service.execute(commands["native.capture"], {})["capture"]
    assert (
        capture["units"] == "coord"
        and capture["native_drc"] == "NOT_RUN"
        and capture["backend"] == "contract_fake"
    )
    assert commands["native.session"].effect == commands["native.capture"].effect == "read"
    for name in ("native.apply", "native.drc", "edit.native_patch"):
        assert service.execute(commands[name], {})["error"]["code"] == "NATIVE_EXECUTOR_REQUIRED"


def test_checkout_guard_real_git(tmp_path, monkeypatch):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(tmp_path), *args], text=True).strip()

    git("init", "-q")
    git(
        "-c",
        "user.name=test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-qm",
        "pin",
        "--allow-empty",
    )
    with pytest.raises(EdaError) as exc:
        verify_checkout(tmp_path)
    assert exc.value.code == "UPSTREAM_VERSION_MISMATCH"
    monkeypatch.setitem(PIN, "commit", git("rev-parse", "HEAD"))
    assert verify_checkout(tmp_path) == tmp_path
    (tmp_path / "untracked").touch()
    with pytest.raises(EdaError) as exc:
        verify_checkout(tmp_path)
    assert exc.value.code == "UPSTREAM_VERSION_MISMATCH"


def test_pinned_singleton_wire_and_error_translation():
    calls = []

    class Bridge:
        def get_altium_status(self):
            return {"pid": 123}

        async def send_command_async(self, verb, params, timeout):
            calls.append(verb)
            if verb == "application.ping":
                return dict(
                    protocol_version=2,
                    script_version=PIN["script_version"],
                    pong=True,
                    altium_version="test",
                    workspace_dir="W",
                )
            if verb == "application.get_open_documents":
                return [{"file_path": PATH, "loaded": True}]
            if verb == "application.get_active_document":
                assert params == {"front": True}
                return {"file_path": PATH}
            assert params["file_path"] == params["target_document"] == PATH and timeout == 60
            raise FakeCommandError("ALTIUM_TIMEOUT", "unknown outcome", request_withdrawn=None, extra=42)

    transport = object.__new__(PinnedUpstreamTransport)
    transport._bridge = Bridge()
    adapter = AltiumAdapter(transport, PATH)
    assert run(adapter.session_info())["instance"] == {"pid": 123}
    with pytest.raises(EdaError) as exc:
        run(adapter.save())
    assert exc.value.code == "IN_DOUBT" and exc.value.details["upstream_details"]["extra"] == 42
    assert calls == [
        "application.ping",
        "application.get_active_document",
        "application.get_open_documents",
        "application.get_active_document",
        "application.save_document",
    ]


@pytest.mark.parametrize("fault", ["wrong_document", "unfocused"])
def test_injected_document_fault_stops_before_target_call(pair, fault):
    adapter, peer = pair
    peer.fail_next("pcb.place_vias", fault)
    with pytest.raises(EdaError) as exc:
        run(adapter.place_vias([VIA]))
    assert exc.value.code == "WRONG_DOCUMENT"
    assert all(wire != "pcb.place_vias" for wire, _, _ in peer.calls)


def test_failure_envelope_and_missing_write_ack(pair, monkeypatch):
    adapter, peer = pair
    exchange = peer._exchange

    async def reply(verb, params):
        if verb.wire == "application.save_document":
            raise FakeCommandError("COMMAND_FAILED", "corrupt reply", recovery={"fault": "corrupt_response"})
        if verb.wire == "rows.create_rows":
            return WireReply(
                peer.backend,
                {"success": False, "error": {"code": "INVALID_LAYER", "message": "No such layer"}},
            )
        if verb.wire == "pcb.place_vias":
            return WireReply(peer.backend, {"placed": 1})
        return await exchange(verb, params)

    monkeypatch.setattr(peer, "_exchange", reply)
    with pytest.raises(EdaError) as exc:
        run(adapter.create_tracks([TRACK]))
    assert exc.value.code == "NATIVE_COMMAND_FAILED" and exc.value.details["upstream_code"] == "INVALID_LAYER"
    for action in (adapter.save, lambda: adapter.place_vias([VIA])):
        with pytest.raises(EdaError) as exc:
            run(action())
        assert exc.value.code == "IN_DOUBT"


def test_reopen_stops_on_unconfirmed_save(pair, monkeypatch):
    adapter, peer = pair
    exchange = peer._exchange

    async def reply(verb, params):
        raw = await exchange(verb, params)
        if verb.wire == "application.save_document":
            raw.data.update(saved=False, reason="file age did not change")
        return raw

    monkeypatch.setattr(peer, "_exchange", reply)
    with pytest.raises(EdaError) as exc:
        run(adapter.reopen())
    assert exc.value.code == "REOPEN_FAILED" and exc.value.details["stage"] == "save"
    assert exc.value.details["stages"]["save"]["saved"] is False
    assert peer.calls[-1][0] == "application.save_document" and peer.loaded


@pytest.mark.parametrize(
    "path",
    [
        "tiny.PcbDoc",
        r"\tiny.PcbDoc",
        r"C:tiny.PcbDoc",
        r"C:\tiny.PcbDoc|ObjectKind=Project.PcbDoc",
        r"C:\tiny.PrjPcb",
    ],
)
def test_board_binding_rejects_relative_names_and_parameter_injection(path):
    peer = FakeAltiumTransport(path)
    with pytest.raises(EdaError) as exc:
        AltiumAdapter(peer, path)
    assert exc.value.code == "INVALID_NATIVE_PARAMS" and peer.calls == []


def test_protocol_error_raised_by_upstream_before_ping_payload(pair, monkeypatch):
    adapter, peer = pair

    async def refuse(verb, params):
        raise FakeCommandError("PROTOCOL_VERSION_MISMATCH", "Incompatible peer", server_version=1)

    monkeypatch.setattr(peer, "_exchange", refuse)
    with pytest.raises(EdaError) as exc:
        run(adapter.session_info())
    assert (
        exc.value.code == "VERSION_MISMATCH" and exc.value.details["upstream_details"]["server_version"] == 1
    )


def test_open_document_array_and_front_after_session_restore(pair, monkeypatch):
    adapter, peer = pair
    docs = run(adapter.open_documents())
    assert isinstance(docs.raw, list) and docs.fields["documents"] == docs.raw
    assert docs.backend == "contract_fake"
    exchange = peer._exchange

    async def restore_session_on_list(verb, params):
        if verb.wire == "application.get_open_documents":
            # A pinned list call may restore another session document between checks.
            peer.focus = COPY
        return await exchange(verb, params)

    monkeypatch.setattr(peer, "_exchange", restore_session_on_list)
    peer.calls.clear()
    with pytest.raises(EdaError) as exc:
        run(adapter.save())
    assert exc.value.code == "WRONG_DOCUMENT"
    assert [(v, p) for v, p, _ in peer.calls] == [
        ("application.get_active_document", {"front": True}),
        ("application.get_open_documents", {}),
        ("application.get_active_document", {"front": True}),
    ]


def test_documented_abi_matches_dispatch():
    from pathlib import Path

    lines = (Path(__file__).resolve().parents[1] / "docs" / "ADAPTER_ABI.md").read_text().splitlines()
    rows = [line.split("|") for line in lines if line.startswith("| `")]
    documented = {
        cells[1].split("`")[1]: (
            cells[2].strip(),
            cells[3].strip().strip("`"),
            int(cells[6]),
            cells[7].strip(),
            cells[9].strip(),
            cells[10].strip().strip("`"),
        )
        for cells in rows
    }
    assert documented == {
        v.wire: (v.effect, v.keys or "—", v.timeout, v.target, v.source, v.upstream_only or "—")
        for key, v in ABI.items()
        if key not in (Reopen.CLAIM_NAMED, Reopen.RELEASE_NAMED)
    }


# Representative logical inputs for each builder with arguments. The remaining
# entries consume only the bound path. Include both branches of the rule selector.
BUILD_INPUTS = {
    "pcb.get_layout_model": {"section": "copper"},
    "pcb.get_rule_properties": {"name": "Clearance_1,2"},
    "pcb.find_dominant_rule": {"object1": "net:A", "object2": "net:B", "rule_name": "Width=10mil"},
    "rows.read_rows": {"kind": "track", "where": {"x1": -7}},
    "rows.create_rows": {"kind": "arc", "rows": [ARC]},
    "rows.write_rows": {
        "kind": "via",
        "rows": [{"id": "83", "old": {"size": 25000}, "changes": {"size": 30000}}],
    },
    "rows.delete_rows": {"kind": "track", "where": {"id": "83", "net": "A", "locked": False}},
    "pcb.place_vias": {"rows": [VIA]},
    "pcb.connected_copper": {"component": "U1", "pad": "1"},
    "pcb.save_copy_as": {"destination": COPY},
}


def request_params(key, **kwargs):
    verb = ABI[key]
    params = verb.build(PATH, **(kwargs or BUILD_INPUTS.get(key, {})))
    if verb.target in ("loaded", "focused"):
        params["target_document"] = PATH
    return params


@pytest.mark.parametrize("key", ABI)
def test_every_builder_matches_pinned_wire_contract(pair, key):
    from eda_ai_agent.altium.fake_wire import check_wire

    _, peer = pair
    verb = ABI[key]
    check_wire(verb, verb.build(PATH, **BUILD_INPUTS.get(key, {})), PATH)
    params = request_params(key)
    check_wire(verb, params, PATH)
    for field in verb.upstream_only.split():
        with pytest.raises(FakeCommandError, match="Outside the round-one"):
            run(peer._exchange(verb, {**params, field: True}))
    if key == "pcb.find_dominant_rule":
        check_wire(verb, request_params(key, object1="net:A", rule_kind=0), PATH)
    with pytest.raises(FakeCommandError) as exc:
        run(peer._exchange(verb, {**params, "unknown_wire_parameter": True}))
    assert exc.value.code == "BAD_PARAM"
    assert not peer.modified and peer.loaded


@pytest.mark.parametrize(
    ("key", "name", "value", "code"),
    [
        ("rows.read_rows", "units", "coord", "BAD_UNITS"),
        ("rows.write_rows", "units", "coord", "BAD_UNITS"),
        ("rows.create_rows", "units", "coord", "BAD_PARAM"),
        ("rows.delete_rows", "units", "coord", "BAD_PARAM"),
        ("pcb.save_copy_as", "source_path", PATH, "BAD_PARAM"),
        ("pcb.save_copy_as", "backup", True, "BAD_PARAM"),
        ("application.close_document", "discard_changes", False, "BAD_PARAM"),
        ("application.get_edited_documents", "acknowledge_lost", False, "BAD_PARAM"),
        ("rows.write_rows", "verify", "invalid", "BAD_PARAM"),
        ("pcb.save_copy_as", "board_path", COPY, "WRONG_DOCUMENT"),
    ],
)
def test_fake_refuses_ignored_aliases_and_invalid_values(pair, key, name, value, code):
    _, peer = pair
    with pytest.raises(FakeCommandError) as exc:
        run(peer._exchange(ABI[key], {**request_params(key), name: value}))
    assert exc.value.code == code and not peer.modified and peer.loaded


@pytest.mark.parametrize("kind", ["track", "arc", "via"])
def test_row_wire_units_and_pascal_validation(pair, kind):
    adapter, peer = pair
    run(adapter.read_rows(kind))
    assert "units" not in peer.calls[-1][1]
    params = request_params("rows.read_rows", kind=kind)
    for units in ("", "mil", "mils", " MM "):
        reply = run(peer._exchange(ABI["rows.read_rows"], {**params, "units": units}))
        assert reply.data["units"] == "coord"
    for key in ("rows.read_rows", "rows.write_rows"):
        with pytest.raises(FakeCommandError) as exc:
            run(peer._exchange(ABI[key], {**request_params(key), "kind": kind, "units": "coord"}))
        assert exc.value.code == "BAD_UNITS"


@pytest.mark.parametrize("number", [-2147483647, 2147483647])
def test_row_coordinate_bounds_end_to_end(pair, number):
    adapter, _ = pair
    run(adapter.create_tracks([{**TRACK, "x1": number}]))
    assert run(adapter.read_rows("track", {"x1": number})).fields["rows"][0]["x1"] == number
    with pytest.raises(EdaError) as exc:
        run(adapter.create_tracks([{**TRACK, "x1": number + (1 if number > 0 else -1)}]))
    assert exc.value.code == "INVALID_NATIVE_PARAMS"


@pytest.mark.parametrize("invalid", ["-2147483648", "2147483648", "-0", "01", "+1", "1.0"])
def test_raw_numeric_cells_and_predicates_reject_noncanonical_values(pair, invalid):
    _, peer = pair
    for key, field, old, new, code in [
        ("rows.create_rows", "rows", "cx=101", "cx=" + invalid, "BAD_VALUE"),
        ("rows.write_rows", "rows", "?size=25000", "?size=" + invalid, "BAD_VALUE"),
        ("rows.read_rows", "where", "x1=-7", "x1=" + invalid, "BAD_WHERE"),
    ]:
        p = request_params(key)
        p[field] = p[field].replace(old, new)
        with pytest.raises(FakeCommandError) as exc:
            run(peer._exchange(ABI[key], p))
        assert exc.value.code == code and not peer.modified


def test_save_copy_fresh_overwrite_and_backup_contents(pair):
    adapter, peer = pair
    a = run(adapter.create_tracks([TRACK])).fields["ids"][0]
    initial = run(adapter.save_copy_as(COPY))
    expected = {
        "board_path": PATH,
        "target_path": COPY,
        "backup_path": COPY + ".bak",
        "target_document": PATH,
    }
    assert peer.calls[-1][1] == expected
    assert not initial.fields["target_existed"] and initial.fields["backup"] == ""
    assert not peer.file_exists(COPY + ".bak")
    b = run(adapter.create_tracks([TRACK])).fields["ids"][0]
    overwrite = run(adapter.save_copy_as(COPY))
    assert peer.calls[-1][1] == expected
    assert (
        overwrite.fields["written"]
        and overwrite.fields["target_existed"]
        and overwrite.fields["backup"] == COPY + ".bak"
    )
    assert set(peer.disk[(COPY + ".bak").lower()]["track"]) == {a}
    assert set(peer.disk[COPY.lower()]["track"]) == {a, b}
    # Pascal only backs up when this key is supplied (PCB.pas:30176-30190).
    peer.disk.pop((COPY + ".bak").lower())
    expected.pop("backup_path")
    reply = run(peer._exchange(ABI["pcb.save_copy_as"], expected))
    assert reply.data["backup"] == "" and not peer.file_exists(COPY + ".bak")


def test_document_queries_send_only_handler_keys(pair):
    adapter, peer = pair
    run(adapter.edited_documents())
    assert peer.calls[-1][1] == {"file_path": PATH, "target_document": PATH}
    run(adapter.close())
    assert peer.calls[-1][1] == {"file_path": PATH, "target_document": PATH, "discard": False}


@pytest.mark.parametrize("listed", [True, False])
def test_free_document_uses_verified_full_path_without_project_membership(listed, monkeypatch):
    peer = FakeAltiumTransport(PATH, free_document=True)
    adapter = AltiumAdapter(peer, PATH)
    exchange = peer._exchange

    async def omit_free_board(verb, params):
        reply = await exchange(verb, params)
        if verb.wire == "application.get_open_documents":
            return WireReply(peer.backend, [])
        return reply

    if not listed:
        monkeypatch.setattr(peer, "_exchange", omit_free_board)
    docs = run(adapter.open_documents()).raw
    if listed:
        assert docs[0]["file_path"] == PATH.split("\\")[-1] and docs[0]["loaded"] is False
    else:
        assert docs == []
    run(adapter.focus_board())
    run(adapter.create_tracks([TRACK]))
    assert peer.calls[-1][1]["target_document"] == PATH
    assert run(adapter.read_rows("track")).fields["rows"][0]["x1"] == TRACK["x1"]
    assert run(adapter.reopen()).fields["reopened"]
    peer.focus = PATH.replace("Boards", "Different")
    with pytest.raises(EdaError) as exc:
        run(adapter.save())
    assert exc.value.code == "WRONG_DOCUMENT" and peer.calls[-1][0] == "application.get_active_document"


def test_full_path_unloaded_conflicts_with_front(pair):
    adapter, peer = pair
    peer.loaded = False
    with pytest.raises(EdaError) as exc:
        run(adapter.create_tracks([TRACK]))
    assert exc.value.code == "WRONG_DOCUMENT" and all(w != "rows.create_rows" for w, _, _ in peer.calls)


@pytest.mark.parametrize("recovery", [None, "", [], {"fault": "corrupt_response"}])
def test_native_failure_preserves_optional_recovery(recovery):
    from eda_ai_agent.altium.bridge import native_failure

    result = native_failure(
        FakeCommandError("COMMAND_FAILED", "Readback failed", recovery=recovery),
        "rows.write_rows",
        write=True,
    )
    assert result.code == ("IN_DOUBT" if isinstance(recovery, dict) else "NATIVE_COMMAND_FAILED")
    assert result.details["upstream_details"] == {"recovery": recovery}


@pytest.mark.parametrize("name", ["Width=10mil", "Clearance_1,2", "R`2~~x|y;z"])
def test_rule_json_names_survive_unchanged(pair, name):
    adapter, peer = pair
    peer.probes["pcb.get_rule_properties"] = {
        name: dict(name=name, rule_kind=0, enabled=True, priority=1, descriptor="Width")
    }
    assert run(adapter.rule_properties(name)).fields["name"] == name
    assert peer.calls[-1][1]["name"] == name
    run(adapter.dominant_rule("net:A,1", object2="net:B=2", rule_name=name))
    assert peer.calls[-1][1] == {
        "object1": "net:A,1",
        "object2": "net:B=2",
        "rule_name": name,
        "target_document": PATH,
    }


def test_upstream_namespace_package_without_file_refused(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from eda_ai_agent.altium import bridge

    monkeypatch.setattr(bridge, "sys", SimpleNamespace(platform="win32", path=[]))
    monkeypatch.setattr(bridge, "verify_checkout", lambda checkout: tmp_path)
    monkeypatch.setattr(
        bridge, "importlib", SimpleNamespace(import_module=lambda name: SimpleNamespace(__file__=None))
    )
    with pytest.raises(EdaError) as exc:
        PinnedUpstreamTransport(tmp_path)
    assert exc.value.code == "UPSTREAM_VERSION_MISMATCH" and bridge.sys.path == []


@pytest.mark.parametrize("kind,geometry", [("track", TRACK), ("arc", ARC)])
def test_native_create_uses_lexical_wire_ids(pair, kind, geometry):
    _, peer = pair
    create = ABI["rows.create_rows"]
    widths = [40002, 40010, 40001]
    p = create.build(PATH, kind=kind, rows=[dict(geometry, width=w) for w in widths])
    # Exercise the raw peer with legacy unpadded labels, in unsorted input order.
    labels = ["2", "10", "1"]
    p["rows"] = "~~".join(
        "id=" + label + "`" + line.split("`", 1)[1] for label, line in zip(labels, p["rows"].split("~~"))
    )
    reply = run(peer._exchange(create, {**p, "target_document": PATH}))
    assert [peer.rows[kind][address]["width"] for address in reply.data["ids"]] == [40001, 40010, 40002]


@pytest.mark.parametrize(
    "kind,geometry,field", [("track", TRACK, "width"), ("arc", ARC, "width"), ("via", VIA, "hole")]
)
def test_native_reads_and_write_results_follow_board_iterator(pair, kind, geometry, field):
    a, f = pair
    f._next_address = 8
    if kind == "via":
        run(a.place_vias([dict(geometry, x=i) for i in range(3)]))
    else:
        create = a.create_tracks if kind == "track" else a.create_arcs
        run(create([dict(geometry, width=40001 + i) for i in range(3)]))
    # Deliberately choose three different orders for the board, request and sorted address list.
    order = ["11", "9", "10"]
    table = f.rows[kind]
    f.rows[kind] = {address: table[address] for address in order}
    first = run(a.read_rows(kind, limit=2)).fields
    last = run(a.read_rows(kind, offset=2, limit=2)).fields
    assert first["more"] and not last["more"]
    assert [r["id"] for r in first["rows"] + last["rows"]] == order
    changes = [dict(id=i, old={"net": "A"}, changes={field: 15000 + int(i)}) for i in reversed(order)]
    out = run(a.write_rows(kind, changes)).raw
    assert [(r["id"], r[field]) for r in out["results"]] == [(i, 15000 + int(i)) for i in order]


@pytest.mark.parametrize("kind,geometry", [("track", TRACK), ("arc", ARC)])
def test_delete_walk_recounts_partial_matches_without_id_list(pair, kind, geometry):
    a, f = pair
    create = a.create_tracks if kind == "track" else a.create_arcs
    first, second = run(create([geometry, geometry])).fields["ids"]
    # Inject repeated observed addresses to exercise the all-matches path.
    table = f.rows[kind]
    table[second]["id"] = first
    f.rows[kind] = {second: table[second], first: table[first]}
    f.fail_next("rows.delete_rows", "partial")
    r = run(a.delete_rows(kind, dict(id=first, net="A", locked=False))).raw
    assert (r["route"], r["matched"], r["removed"], r["left"]) == ("board", 2, 1, 1)
    assert list(f.rows[kind]) == [first] and "ids" not in r


@pytest.mark.parametrize("kind,geometry", [("track", TRACK), ("arc", ARC)])
@pytest.mark.parametrize("fault,code", [("poured", "ROWS_REFUSED"), ("layer", "BAD_VALUE")])
def test_rows_write_validates_whole_scope_and_layers_before_edit(pair, kind, geometry, fault, code):
    a, f = pair
    create = a.create_tracks if kind == "track" else a.create_arcs
    first, second = run(create([geometry, geometry])).fields["ids"]
    f.rows[kind][second]["poured"] = fault == "poured"
    changes = {"layer": "unknown-copper-layer"} if fault == "layer" else {"width": 60000}
    batch = [
        dict(id=first, old={"net": "A"}, changes={"width": 50000}),
        dict(id=second, old={"net": "A"}, changes=changes),
    ]
    serial = f.serial
    with pytest.raises(EdaError) as e:
        run(a.write_rows(kind, batch))
    assert e.value.details["upstream_code"] == code and f.serial == serial
    assert [r["width"] for r in f.rows[kind].values()] == [geometry["width"]] * 2


def test_rows_write_resolves_renamed_layer(pair):
    a, f = pair
    f.sections["board"]["layers"][-1]["name"] = "L2 signal"
    (address,) = run(a.create_tracks([TRACK])).fields["ids"]
    run(a.write_rows("track", [dict(id=address, old={"layer": "Top Layer"}, changes={"layer": "l2SIGNAL"})]))
    (row,) = run(a.read_rows("track")).fields["rows"]
    assert (row["layer"], row["layer_name"]) == ("BottomLayer", "L2 signal")


def test_native_via_encoder_rounds_decimal_mils_before_placement(pair):
    from eda_ai_agent.altium.fake_encoders import place_vias

    _, peer = pair
    # Probe the Pascal conversion independently of the ABI's four-place wire grammar.
    ack = place_vias(peer, "0.00025,-0.00035,2.00016,0.80006,TopLayer,BottomLayer,A", None)
    (via,) = peer.rows["via"].values()
    assert ack["placed"] == 1
    assert (via["x"], via["y"], via["size"], via["hole"]) == (2, -4, 20002, 8001)


@pytest.mark.parametrize("path", [
    r"C:\PROGRA~1\test.PcbDoc",
    r"C:\Boards\board~2.PcbDoc",
    r"\\localhost\Boards\test.PcbDoc",
    r"\\127.0.1.2\Boards\test.PcbDoc",
    r"\\0-0-0-0-0-0-0-1.ipv6-literal.net\Boards\test.PcbDoc",
    r"\\fileserver\C$\Boards\test.PcbDoc",
    r"\\fileserver\ADMIN$\test.PcbDoc",
])
def test_board_binding_rejects_short_and_unc_aliases(path):
    peer = FakeAltiumTransport(path)
    with pytest.raises(EdaError) as exc:
        AltiumAdapter(peer, path)
    assert exc.value.code == "INVALID_NATIVE_PARAMS" and not peer.calls


def test_board_binding_allows_remote_design_share():
    path = r"\\fileserver\Design$\team\board.PcbDoc"
    assert AltiumAdapter(FakeAltiumTransport(path), path).board_path == path

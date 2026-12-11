from eda_ai_agent.support import kernel_board
import copy
import pytest
from eda_ai_agent.errors import EdaError
from eda_ai_agent.geometry import connected_pad_pairs
from eda_ai_agent.service import Service
from eda_ai_agent.storage import digest


def test_same_net_name_is_not_connection(board):
    assert connected_pad_pairs(kernel_board(board))==set()


def test_explicit_delete_and_replace_preserves_connection(service,task):
    first=service.propose(task)["candidate"]
    service.apply(first)
    task["allow_delete_ids"]=[t["id"] for t in service.snapshot()["board"]["tracks"]]
    task["decision_summary"]="Replace exactly this connection's unlocked tracks with a freshly checked path."
    second=service.propose(task)["candidate"]
    service.apply(second)
    current=service.snapshot()["board"]
    assert not set(task["allow_delete_ids"]) & {t["id"] for t in current["tracks"]}
    assert connected_pad_pairs(kernel_board(current))=={("J1.1","U1.1")}


def test_lock_enforced_on_apply_not_just_proposal(service,task):
    p=service.propose(task)["candidate"]
    service.apply(p)
    state=service._state()
    for t in state["board"]["tracks"]: t["locked"]=True
    from eda_ai_agent.storage import atomic_json
    atomic_json(service.file,state)
    p["base_fingerprint"]=digest(state["board"])
    p["operation_id"]="second"
    p["task"]["allow_delete_ids"]=[t["id"] for t in state["board"]["tracks"]]
    p["deletions"]=[{"id":i, "kind":"track", "old":{"net":"SIGNAL"}} for i in p["task"]["allow_delete_ids"]]
    for t in p["add_tracks"]: t["id"] += "-replacement"
    with pytest.raises(EdaError) as e: service.apply(p)
    assert e.value.code=="PROTECTED_OBJECT"


def test_freeze_net_enforced(service,task):
    p=service.propose(task)["candidate"]
    state=service._state(); state["board"]["protected_nets"]=["SIGNAL"]
    from eda_ai_agent.storage import atomic_json
    atomic_json(service.file,state)
    p["base_fingerprint"]=digest(state["board"])
    with pytest.raises(EdaError) as e: service.apply(p)
    assert e.value.code=="PROTECTED_OBJECT"


def test_rule_change_invalidates_patch(service,task):
    p=service.propose(task)["candidate"]
    state=service._state(); state["board"]["constraints"]["rules"][0]["values"]["clearance"]+=50
    from eda_ai_agent.storage import atomic_json
    atomic_json(service.file,state)
    with pytest.raises(EdaError) as e: service.apply(p)
    assert e.value.code=="STALE_SNAPSHOT"


def test_breaking_third_pad_connection_is_rejected(board,task,tmp_path):
    board["keepouts"]=[]
    board["pads"].append({"id":"TP1.1","net":"SIGNAL","at":[3000,6000],"shape":"round","size_x":600,"size_y":600,"rotation":0,"layers":["Top"]})
    board["tracks"]=[{"id":"trunk","net":"SIGNAL","layer":"Top","a":[1000,4000],"b":[11000,4000],"width":250},
                     {"id":"branch","net":"SIGNAL","layer":"Top","a":[3000,4000],"b":[3000,6000],"width":250}]
    s=Service(tmp_path/"branched"); s.init(board)
    task["allow_delete_ids"]=["trunk","branch"]
    with pytest.raises(EdaError) as e: s.propose(task)
    assert e.value.code=="CONNECTIVITY_REGRESSION"


def test_empty_board_constraints_cannot_mean_missing_rules(board):
    board["constraints"]["rules"][0]["values"]["impedance_ohm"]=50
    from eda_ai_agent.model import validate_board
    with pytest.raises(EdaError) as e: validate_board(board)
    assert e.value.code=="INVALID_SCHEMA"


def test_extra_task_requirement_cannot_be_ignored(service,task):
    task["max_length_um"]=100
    with pytest.raises(EdaError) as e: service.propose(task)
    assert e.value.code=="UNSUPPORTED_CONSTRAINT"


def test_extra_patch_mutation_field_cannot_be_ignored(service,task):
    p=service.propose(task)["candidate"]
    p["move_components"]=[{"id":"U1","x":0}]
    with pytest.raises(EdaError) as e: service.apply(p)
    assert e.value.code=="UNSUPPORTED_PATCH_FIELD"

import copy
import pytest
from eda_ai_agent.errors import EdaError
from eda_ai_agent.service import Service, inspect_patch
from eda_ai_agent.storage import digest, exclusive, atomic_json, read_json, contained


def test_apply_verify_and_idempotency(service, task):
    patch = service.propose(task)["candidate"]
    first = service.apply(patch)
    second = service.apply(patch)
    assert first["status"] == "APPLIED_FIXTURE_ONLY" and second["replayed"]
    assert service.snapshot()["board"]["revision"] == 1
    report = service.verify()
    assert report["unconnected_pad_pairs"] == []
    assert report["production_acceptance"] == "INCOMPLETE"
    assert report["native_drc"] == "NOT_RUN"


def test_stale_snapshot(service, task):
    first = service.propose(task)["candidate"]
    second = copy.deepcopy(first); second["operation_id"] = "different"
    service.apply(first)
    with pytest.raises(EdaError) as e: service.apply(second)
    assert e.value.code == "STALE_SNAPSHOT"


def test_changed_idempotency_payload(service, task):
    patch = service.propose(task)["candidate"]
    service.apply(patch)
    patch["task"]["decision_summary"] = "changed"
    with pytest.raises(EdaError) as e: service.apply(patch)
    assert e.value.code == "IDEMPOTENCY_CONFLICT"


def test_checkpoint_restore_does_not_repeat_old_operation(service, task):
    before = service.snapshot()["board"]
    patch = service.propose(task)["candidate"]
    receipt = service.apply(patch)
    service.restore(receipt["checkpoint_id"], service.snapshot()["fingerprint"])
    restored = service.snapshot()["board"]
    assert restored["tracks"] == before["tracks"] and restored["revision"] == 2
    replay = service.apply(patch)
    assert replay["replayed"] and not replay["effect_current"]
    assert service.snapshot()["board"]["tracks"] == []


def test_restore_stale(service):
    cp = service.checkpoint()
    with pytest.raises(EdaError) as e: service.restore(cp["checkpoint_id"], "old")
    assert e.value.code == "STALE_SNAPSHOT"


def test_collision_rejection_is_nonmutating(service, task):
    p = service.propose(task)["candidate"]
    p["add_tracks"] = [{"id":"bad", "net":"SIGNAL", "layer":"Top", "a":[1000,4000], "b":[11000,4000], "width_um":250}]
    old = service.snapshot()["fingerprint"]
    with pytest.raises(EdaError) as e: service.apply(p)
    assert e.value.code == "GEOMETRY_REJECTED"
    assert service.snapshot()["fingerprint"] == old


def test_foreign_net_and_width_and_corridor(service, task):
    original = service.propose(task)["candidate"]
    for key, value in [("net","OTHER"),("width_um",1),("layer","Bottom")]:
        p = copy.deepcopy(original); p["add_tracks"][0][key]=value
        with pytest.raises(EdaError): service.apply(p)


def test_stray_copper_refused(service, task):
    p = service.propose(task)["candidate"]
    p["add_tracks"].append({"id":"stray","net":"SIGNAL","layer":"Top","a":[1000,1000],"b":[2000,1000],"width_um":250})
    with pytest.raises(EdaError) as e: service.apply(p)
    assert e.value.code == "STRAY_COPPER"


def test_duplicate_track_refused(service, task):
    p = service.propose(task)["candidate"]
    other = copy.deepcopy(p["add_tracks"][0]); other["id"]="duplicate"
    p["add_tracks"].append(other)
    with pytest.raises(EdaError) as e: service.apply(p)
    assert e.value.code == "OVERLAPPING_COPPER"


def test_no_autoroute_mode(service, task):
    task["mode"]="autoroute"
    with pytest.raises(EdaError) as e: service.propose(task)
    assert e.value.code == "POLICY_DENIED"


def test_replay_bundle(service, task, tmp_path):
    p=service.propose(task)["candidate"]
    bundle=service.export_bundle(p)
    other=Service(tmp_path/"machine-b-fixture")
    result=other.run_bundle(bundle)
    assert result["status"]=="APPLIED_FIXTURE_ONLY"
    assert other.run_bundle(bundle)["replayed"]
    bundle["payload"]["patch"]["task"]["decision_summary"]="tampered"
    with pytest.raises(EdaError) as e: other.run_bundle(bundle)
    assert e.value.code=="INTEGRITY_FAILURE"


def test_no_workspace_overwrite(service, board):
    with pytest.raises(EdaError): service.init(board)


def test_writer_lock(service):
    with exclusive(service.root):
        with pytest.raises(EdaError) as e: service.checkpoint()
        assert e.value.code=="BUSY_OR_RECOVERY_REQUIRED"


def test_path_escape(tmp_path):
    with pytest.raises(EdaError): contained(tmp_path, "../../outside")


def test_invalid_json_nonfinite(tmp_path):
    p=tmp_path/"x.json"; p.write_text('{"x": NaN}')
    with pytest.raises(EdaError): read_json(p)


def test_decision_is_public_summary(service):
    service.decision("Reserve the upper corridor for this signal.", "task-1")
    assert service.history()["events"][0]["kind"]=="decision"


def test_atomic_failure_leaves_previous_state(service, task, monkeypatch):
    import eda_ai_agent.storage as storage
    p=service.propose(task)["candidate"]
    old=service.snapshot()["fingerprint"]
    def fail(*args): raise OSError("injected replacement failure")
    monkeypatch.setattr(storage.os,"replace",fail)
    with pytest.raises(OSError): service.apply(p)
    assert service.snapshot()["fingerprint"]==old
    assert not list(service.root.glob('.pending-*'))

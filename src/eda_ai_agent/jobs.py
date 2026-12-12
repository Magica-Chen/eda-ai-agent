"""Portable job contracts and the bounded program shared by both hosts."""

import hashlib
import hmac
import subprocess
from copy import deepcopy
from pathlib import Path

from . import __version__
from .altium.bridge import PIN
from .contracts import structure
from .errors import EdaError, require
from .storage import canonical, digest

BRIDGE_PIN = {key: PIN[key] for key in ("commit", "protocol_version", "script_version")}
# The v1 fixture envelope predates the owned bridge and never executes native code.
LEGACY_FIXTURE_PIN = dict(BRIDGE_PIN, script_version="2026.12.10.1")
EXPECTED = dict(
    capture="CAPTURED",
    compile="COMPILED",
    apply_patch="ACCEPTED",
    verify="NATIVE_CHECKED",
    drc="NATIVE_CHECKED",
    save="SAVED",
    reopen="REOPEN_VERIFIED",
    reconcile_report="REPORTED",
)


def key_bytes(path):
    if path is None:
        return None
    try:
        key = Path(path).read_bytes()
    except OSError as exc:
        raise EdaError("HMAC_KEY_UNAVAILABLE", "Cannot read the operator key file") from exc
    require(key, "HMAC_KEY_UNAVAILABLE", "Empty operator key file")
    return key


def envelope_mac(key, envelope):
    return hmac.digest(key, canonical([envelope["schema"], envelope["payload"]]), "sha256").hex()


def seal(name, payload, key=None):
    payload = deepcopy(payload)
    envelope = dict(schema="eda-ai-agent." + name, payload=payload, sha256=digest(payload))
    if key is not None:
        envelope["hmac_sha256"] = envelope_mac(key, envelope)
    return structure(name, envelope)


def unseal(name, envelope, key=None, require_hmac=False):
    structure(name, envelope)
    data = canonical(envelope["payload"])
    require(
        hmac.compare_digest(hashlib.sha256(data).hexdigest(), envelope["sha256"]),
        "INTEGRITY_FAILURE",
        "Payload digest differs",
    )
    tag = envelope.get("hmac_sha256")
    if require_hmac or key is not None or tag is not None:
        require(
            tag is not None and key is not None,
            "HMAC_REQUIRED",
            "Both a signature and a local key are required",
        )
        require(
            hmac.compare_digest(envelope_mac(key, envelope), tag),
            "HMAC_MISMATCH",
            "Signature differs",
        )
    return envelope["payload"]


def creator():
    info = {"version": __version__}
    root = Path(__file__).resolve().parents[2]
    if (root / ".git").exists():
        try:
            info["git_commit"] = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "--verify", "HEAD"],
                stdin=subprocess.DEVNULL,
                check=True,
                capture_output=True,
                text=True,
                timeout=3,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return info


def program(backend, durability):
    if backend == "fixture":
        require(durability == "none", "INVALID_JOB", "Fixture commits use fixture receipts")
        return ["capture", "compile", "apply_patch", "reconcile_report"]
    actions = ["capture", "compile", "apply_patch", "verify", "drc"]
    if durability in ("save", "save_and_reopen"):
        actions.append("save")
    if durability == "save_and_reopen":
        actions.append("reopen")
    return [*actions, "reconcile_report"]


def make_job(job_id, backend, target, patch, after_sha, durability, *, native_plan=None, **context):
    steps = []
    for action in program(backend, durability):
        expect = EXPECTED[action]
        args = {}
        if action == "apply_patch":
            args["patch"] = patch
            if backend == "fixture":
                expect = "APPLIED_UNVERIFIED"
        if action == "compile" and native_plan is not None:
            args["expected_plan"] = native_plan
        steps.append(dict(action=action, expect=expect, payload=args))
    return dict(
        job_id=job_id,
        backend=backend,
        target=target,
        steps=steps,
        durability=durability,
        expected_after_sha256=after_sha,
        created_by=creator(),
        upstream_pin=BRIDGE_PIN,
        acknowledgement="fixture_workspace" if backend == "fixture" else "exact_canonical_test_board",
        stop_policy="first_unexpected_status",
        **context,
    )


def validate_job(envelope, key=None, require_hmac=False):
    p = unseal("job.v1", envelope, key, require_hmac)
    require(
        p["created_by"]["version"] == __version__ and (p["upstream_pin"] == BRIDGE_PIN
             or p["backend"] == "fixture" and p["upstream_pin"] == LEGACY_FIXTURE_PIN),
        "VERSION_MISMATCH",
        "Runtime release or upstream pin differs",
    )
    commit = p["created_by"].get("git_commit")
    if commit:
        require(creator().get("git_commit", commit) == commit, "VERSION_MISMATCH", "Source checkouts differ")
    fixture = p["backend"] == "fixture"
    require(
        [s["action"] for s in p["steps"]] == program(p["backend"], p["durability"])
        and ("fixture_board" in p) == fixture
        and ("expected_plan" in p["steps"][1]["payload"]) != fixture
        and p["acknowledgement"] == ("fixture_workspace" if fixture else "exact_canonical_test_board"),
        "INVALID_JOB",
        "Step order, backend or acknowledgement differs from the bounded program",
    )
    for s in p["steps"]:
        expected = "APPLIED_UNVERIFIED" if fixture and s["action"] == "apply_patch" else EXPECTED[s["action"]]
        require(s["expect"] == expected, "INVALID_JOB", "Unexpected step stop policy")
    require(job_patch(p)["board_id"] == p["target"]["board_id"], "WRONG_BOARD", "Patch and job target differ")
    return p


def job_patch(p):
    return p["steps"][2]["payload"]["patch"]


def op_id(p, action):
    if action == "apply_patch":
        return job_patch(p)["operation_id"]
    return digest(["eda-ai-agent.job.v1", p["job_id"], action])


def after_state(board):
    """Address-independent physical result; A05/A10 separately prove raw protected records."""
    from .altium.native_edits import geometry_fields

    stable = deepcopy(board)

    def physical_fields(group, obj):
        result = []
        for field in geometry_fields(group[:-1]):
            value = obj[field]
            # Altium can return an integral arc angle as either JSON number spelling.
            result.append(int(value) if type(value) is float and value.is_integer() else value)
        return result

    for group in ("tracks", "arcs", "vias"):
        stable[group] = sorted((physical_fields(group, o) for o in board[group]), key=digest)
    stable.pop("revision", None)
    setup = stable["native_setup"]
    for field in ("primitive_counts", "copper_records", "row_records"):
        setup.pop(field, None)
    stable["coverage"].pop("identity", None)
    from .model import GROUPS

    for group in set(GROUPS) - {"tracks", "arcs", "vias"}:
        for obj in stable[group]:
            obj.get("native", {}).pop("address", None)
    return digest(stable)


def plan_options(service, board, payload):
    from . import planning

    patch = job_patch(payload)
    plans = {p["id"]: planning.validate_plan(board, p) for p in payload.get("plans", [])}
    state = dict(board=board, plans=plans, plan_candidates={})
    if "plan_ref" in patch:
        ref = patch["plan_ref"]
        state["plan_candidates"][patch["operation_id"]] = dict(
            **ref, digest=digest(patch), victims=[], authorization_id=payload.get("authorization_id")
        )
    return service._inspection_options(state, patch)


def target_for(capture):
    return dict(
        board_id=capture["board"]["board_id"],
        path_hint=capture["board_path"],
        base_fingerprint=capture["fingerprint"],
        constraint_fingerprint=capture["rule_fingerprint"],
    )


def match_capture(target, capture, backend):
    from .altium.abi import same_path

    require(
        target["board_id"] == capture["board"]["board_id"]
        and same_path(target["path_hint"], capture["board_path"]),
        "WRONG_BOARD",
        "Job names a different document",
    )
    require(capture["backend"] == backend, "BACKEND_MISMATCH", "Capture provenance differs")
    require(
        capture["rule_fingerprint"] == target["constraint_fingerprint"],
        "STALE_CONSTRAINTS",
        "Job rules changed",
    )
    require(capture["fingerprint"] == target["base_fingerprint"], "STALE_SNAPSHOT", "Job geometry changed")

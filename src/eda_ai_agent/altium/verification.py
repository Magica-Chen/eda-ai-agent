"""Evidence for native verification steps, bound to a journaled patch and capture."""

from ..contracts import check_report
from ..errors import EdaError, require
from ..storage import digest
from .connectivity import connectivity, required_pairs
from .drc import batch, rule_coverage, violation_delta
from .native_executor import patch_objects
from .native_edits import check_session, geometry_fields
from .native_readback import protected_diff

CHECKS = (
    "native_write",
    "native_readback",
    "target_connectivity",
    "protected_geometry",
    "native_drc",
    "required_rule_coverage",
    "save_reload",
)


def report(cap, drc, **checks):
    return check_report(
        {k: checks.get(k, "NOT_RUN") for k in CHECKS},
        cap["fingerprint"] + ":" + drc.get("sha256", "no-report"),
    )


def protected(before, after, patch, plan, steps):
    mutations = {r["id"] for r in patch["updates"] + patch["deletions"]}
    _, desired = patch_objects(patch, before)
    wanted = {}
    for step in steps:
        kind = plan["steps"][step["index"]]["kind"]
        wanted.setdefault(kind, {}).update(
            {a: desired[t] for a, t in zip(step["addresses"], step["targets"])}
        )
    before_targets, after_targets = {}, {}
    for kind in ("track", "arc", "via"):
        before_targets[kind] = [x for x in before["board"][kind + "s"] if x["id"] in mutations]
        expected = wanted.get(kind, {})
        after_targets[kind] = []
        for obj in after["board"][kind + "s"]:
            target = expected.get(obj["native"].get("address"))
            if target and all(obj[k] == target[k] for k in geometry_fields(kind)):
                after_targets[kind].append(obj)
    try:
        return protected_diff(before, before_targets, after, after_targets)
    except (EdaError, ValueError) as exc:
        return dict(status="UNKNOWN", error=str(exc))


async def observe_checks(tx, cap, patch=None):
    result = {"drc": await batch(tx, cap)}
    if patch is not None:
        result["connectivity"] = await connectivity(tx.adapter, cap, patch)
    try:
        fresh = await tx.observe()
        check_session(fresh["raw_geometry"]["session"], cap["raw_geometry"]["session"])
        result["observed_board_digest"] = digest(fresh["board"])
        result["stable"] = result["observed_board_digest"] == digest(cap["board"])
    except (EdaError, OSError) as exc:
        fresh = None
        result.update(stable=False, capture_error=str(exc))
    if not result["stable"]:
        drc = result["drc"]
        drc.update(complete=False, error="Board changed or could not be recaptured during verification")
        drc["coverage"] = rule_coverage(cap, drc)
        if patch is not None:
            result["connectivity"]["status"] = "UNKNOWN"
    return result, fresh


def absolute_checks(drc):
    coverage = drc["coverage"]["status"] == "COMPLETE"
    status = "UNKNOWN"
    if drc["complete"]:
        if drc["response"]["violation_count"]:
            status = "FAIL"
        elif coverage and not drc["counts"].get("waived"):
            status = "PASS"
    return dict(native_drc=status, required_rule_coverage="PASS" if coverage else "UNKNOWN")


def proof(before, post, patch, baseline, live, plan, readback, board_digest):
    delta = violation_delta(before["drc"], post["drc"])
    delta["new_on_touched_net"] = [
        i
        for i, v in enumerate(delta["new"])
        if patch["task"]["net"] in (v["primitive1"]["net"], v["primitive2"]["net"])
    ]
    delta["new_elsewhere"] = [i for i in range(len(delta["new"])) if i not in delta["new_on_touched_net"]]
    pairs = required_pairs(patch, before["connectivity"], post["connectivity"])
    geometry = protected(baseline, live, patch, plan, readback["steps"])
    coverage = all(s["drc"]["coverage"]["status"] == "COMPLETE" for s in (before, post))
    checks = dict(
        native_write="PASS",
        native_readback="PASS" if digest(live["board"]) == board_digest else "FAIL",
        target_connectivity=pairs["status"],
        protected_geometry=geometry["status"],
        native_drc=delta["status"],
        required_rule_coverage="PASS" if coverage else "UNKNOWN",
    )
    return checks, dict(
        baseline=before,
        post=post,
        required_rule_coverage="COMPLETE" if coverage else "INCOMPLETE",
        violation_delta=delta,
        connectivity=pairs,
        protected_geometry=geometry,
    )


async def verify_patch(
    tx,
    baseline,
    before,
    patch,
    plan,
    readback,
    board_digest,
    record,
    durable,
    *,
    reopened=None,
    diagnostic=False,
):
    live, drc = baseline, before["drc"]
    checks = dict(
        native_write="PASS",
        native_readback="UNKNOWN",
        target_connectivity="UNKNOWN",
        protected_geometry="UNKNOWN",
        native_drc="UNKNOWN",
        required_rule_coverage="UNKNOWN",
    )
    details = dict(baseline=before)
    status = "READBACK_VERIFIED"
    try:
        live = await tx.observe()
        check_session(live["raw_geometry"]["session"], baseline["raw_geometry"]["session"])
        post, final = await observe_checks(tx, live, patch)
        if final is not None:
            live = final
        drc = post["drc"]
        checks, details = proof(before, post, patch, baseline, live, plan, readback, board_digest)
        if reopened:
            reference = reopened["capture"]
            expected = digest(reference["board"])
            checks["native_readback"] = "PASS" if expected == digest(live["board"]) else "FAIL"
            # At the confirmed reopen the entire stable board matched the verified pre-save state.
            # This new identity epoch authorizes no edits for a subsequent verification.
            geometry = protected_diff(reference, {}, live, {})
            details["protected_geometry"] = geometry
            checks["protected_geometry"] = geometry["status"]
        if final is None:
            checks.update(native_readback="UNKNOWN", protected_geometry="UNKNOWN")
            details["protected_geometry"] = {"status": "UNKNOWN", "error": post.get("capture_error")}
        record("CHECK_REPORT", step="post", checks=report(live, drc, **checks))
        if all(v == "PASS" for v in checks.values()):
            status = "NATIVE_CHECKED"
            record(status, fingerprint=live["fingerprint"], rule_fingerprint=live["rule_fingerprint"])
            if durable:
                fresh = await tx.observe()
                check_session(fresh["raw_geometry"]["session"], live["raw_geometry"]["session"])
                require(
                    digest(fresh["board"]) == digest(live["board"]),
                    "STALE_SNAPSHOT",
                    "Board changed between native verification and save",
                )
                prior_disk = tx.files.disk(tx.path)
                status = "IN_DOUBT"
                disk = await tx.save_verified(prior_disk, record, "DURABLE_")
                status = "SAVED"
                record(status, disk=disk, disk_before=prior_disk, checks=report(live, drc, **checks))
                details["disk_before"], details["disk"] = prior_disk, disk
                reopened = await tx.reopen_capture(record, "DURABLE_")
                details["reopen"] = dict(
                    fingerprint=reopened["fingerprint"], rule_fingerprint=reopened["rule_fingerprint"]
                )
                live_before = live
                live = reopened
                check_session(live["raw_geometry"]["session"], live_before["raw_geometry"]["session"])
                require(
                    all(live[k] == live_before[k] for k in ("fingerprint", "rule_fingerprint")),
                    "REOPEN_MISMATCH",
                    "Reopened geometry or rules differ",
                )
                walks = await connectivity(tx.adapter, live, patch)
                pairs = required_pairs(patch, post["connectivity"], walks)
                details["reopen"].update(connectivity=walks, pairs=pairs)
                final = await tx.observe()
                check_session(final["raw_geometry"]["session"], live["raw_geometry"]["session"])
                require(
                    digest(final["board"]) == digest(live["board"]),
                    "REOPEN_MISMATCH",
                    "Board changed during reopened walks",
                )
                checks["save_reload"] = pairs["status"]
                if pairs["status"] == "PASS":
                    status = "REOPEN_VERIFIED"
                    record(
                        status,
                        fingerprint=live["fingerprint"],
                        capture=live,
                        verification=details,
                        checks=report(live, drc, **checks),
                    )
            if not diagnostic and (not durable or status == "REOPEN_VERIFIED"):
                status = "ACCEPTED"
                record(status)
    except (EdaError, OSError) as exc:
        details["error"] = str(exc)
        if durable and status in ("SAVED", "IN_DOUBT", "NATIVE_CHECKED"):
            checks["save_reload"] = "UNKNOWN" if status == "IN_DOUBT" else "FAIL"
    return dict(
        ok=status == "ACCEPTED" or (diagnostic and status == "NATIVE_CHECKED"),
        status=status,
        native_drc=checks["native_drc"],
        verification=details,
        checks=report(live, drc, **checks),
        after_fingerprint=live["fingerprint"],
    )

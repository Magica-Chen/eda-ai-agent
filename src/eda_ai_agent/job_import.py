"""Check offline evidence against the exported job and the A06/A10 proof."""

import base64
import binascii
import hashlib
import re

from . import __version__
from .contracts import check_report, validate_check_report, validate_receipt
from .errors import EdaError, require
from .job_evidence import record_read, report_files, reporting
from .jobs import UPSTREAM, after_state, job_patch, match_capture, op_id, target_for
from .storage import digest


def recompile_export(payload, before):
    """Check the recorded native plan against the exported scope, without a live workspace."""
    from .altium.native_edits import compile_with_after
    from .jobs import plan_options
    from .service import Service

    options = plan_options(Service("."), before["board"], payload)
    plan, after = compile_with_after(job_patch(payload), before, inspection=options)
    bound(
        plan == payload["steps"][1]["payload"]["expected_plan"]
        and after_state(after) == payload["expected_after_sha256"],
        "Exported compilation differs",
    )


def verify_evidence(job, e):
    # Native verification details originate outside this process. Malformed
    # nested observations must fail before any workspace state is changed.
    try:
        return _verify_evidence(job, e)
    except (KeyError, ValueError, IndexError, TypeError, AttributeError, StopIteration) as exc:
        raise EdaError("INVALID_EVIDENCE", "Missing or malformed executor evidence") from exc


def _verify_evidence(job, e):
    p = job["payload"]
    require(
        e["job_sha256"] == job["sha256"] and e["job_id"] == p["job_id"],
        "JOB_MISMATCH",
        "Evidence names a different job",
    )
    require(e["backend"] == p["backend"], "BACKEND_MISMATCH", "Evidence provenance differs")
    require(
        e["executor_version"] == __version__ and e["upstream_pin"] == UPSTREAM,
        "VERSION_MISMATCH",
        "Executor release or pin differs",
    )
    steps = e["steps"]
    require(0 < len(steps) <= len(p["steps"]), "INVALID_EVIDENCE", "Invalid executed prefix")
    completed = e["status"] == "COMPLETED"
    require(
        (not completed or len(steps) == len(p["steps"]))
        and e["reporting"] == reporting(e["backend"], steps),
        "INVALID_EVIDENCE",
        "Completion or reported checks disagree",
    )
    for index, row in enumerate(steps):
        expected = p["steps"][index]
        require(
            row["action"] == expected["action"]
            and (row["status"] == expected["expect"]) == (completed or index < len(steps) - 1),
            "INVALID_EVIDENCE",
            "Steps differ from the job stop policy",
        )
        if "receipt" in row:
            r = validate_receipt(row["receipt"])
            require(
                r["operation_id"] == op_id(p, row["action"])
                and r["backend"] == {"pinned_upstream": "native"}.get(e["backend"], e["backend"]),
                "INVALID_EVIDENCE",
                "Step receipt is not bound to this job",
            )
        if "checks" in row:
            validate_check_report(row["checks"])
    reports = archived_reports(e)
    verify_journal(p, e)
    if e["redacted"]:
        return
    require(
        reports.keys() == report_files(steps).keys(),
        "INVALID_EVIDENCE",
        "DRC hashes differ from the archived runs",
    )
    readback_only = (
        p["backend"] != "fixture"
        and e["status"] == "STOPPED"
        and len(steps) == 3
        and steps[-1]["status"] == "READBACK_VERIFIED"
        and any(
            c["name"] == "native_readback" and c["status"] == "PASS"
            for c in steps[-1].get("receipt", {}).get("checks", {}).get("checks", [])
        )
    )
    if not (completed or readback_only):
        return
    require("before" in e and "after" in e, "INVALID_EVIDENCE", "Missing capture pair")
    before, after, patch = e["before"], e["after"], job_patch(p)
    # Read-only phases also carry receipts tied to the observed revision.
    for row in steps:
        check = {
            "capture": "base_and_rules",
            "compile": "plan_equivalence",
            "reconcile_report": "final_fingerprint",
        }.get(row["action"])
        if check:
            cap = after if row["action"] == "reconcile_report" else before
            revision = digest(cap) if p["backend"] == "fixture" else cap["fingerprint"]
            require(
                row == record_read(p, row["action"], row["status"], revision, check),
                "INVALID_EVIDENCE",
                "Read-only receipt differs from its capture",
            )
    if p["backend"] == "fixture":
        require(
            before == p["fixture_board"] and digest(after) == p["expected_after_sha256"],
            "INVALID_EVIDENCE",
            "Fixture snapshots differ",
        )
        receipt = steps[2]["receipt"]
        require(
            receipt.get("ok") is True
            and receipt.get("effect_current") is True
            and receipt["status"] == steps[2]["status"]
            and "checks" not in steps[2]
            and any(
                event.get("phase") == "OUTCOME"
                and event.get("operation_id") == receipt["operation_id"]
                and event.get("receipt_sha256") == digest(dict(receipt, replayed=False))
                for event in e["journal"]
            )
            and receipt["payload_fingerprint"] == digest(patch)
            and receipt["before_fingerprint"] == digest(before)
            and receipt["after_fingerprint"] == digest(after),
            "INVALID_EVIDENCE",
            "Fixture receipt differs",
        )
        return "verified"
    return verify_native_evidence(p, e, reports, readback_only)


def archived_reports(e):
    reports = {}
    for report in e["reports"]:
        sha = report["sha256"]
        bound(sha not in reports, "Duplicate report")
        reports[sha] = None
        if "content_base64" in report:
            try:
                data = base64.b64decode(report["content_base64"], validate=True)
            except (ValueError, binascii.Error) as exc:
                raise EdaError("INTEGRITY_FAILURE", "Invalid report encoding") from exc
            require(
                hashlib.sha256(data).hexdigest() == report["sha256"],
                "INTEGRITY_FAILURE",
                "Report bytes differ",
            )
            reports[sha] = data
    return reports


def replay_evidence(job, e):
    level = verify_evidence(job, e)
    if level:
        return level, reporting(e["backend"], e["steps"])
    fields = reporting(e["backend"], [])
    if e["redacted"] or e["backend"] == "fixture":
        return None, fields
    try:
        for row in e["steps"]:
            receipt = row.get("receipt", {})
            source = row.get("checks", receipt.get("checks", {}))
            observed = {c["name"]: c["status"] for c in source.get("checks", []) if c["name"] in fields}
            failed = {name for name, status in observed.items() if status == "FAIL"}
            if failed:
                failed &= stopped_failures(job["payload"], e, row)
            for name, status in observed.items():
                if fields[name] != "FAIL" and status != "NOT_RUN":
                    fields[name] = "FAIL" if name in failed else "UNKNOWN"
    except (KeyError, ValueError, IndexError, TypeError, AttributeError, StopIteration) as exc:
        raise EdaError("INVALID_EVIDENCE", "Malformed stopped-job observations") from exc
    return None, fields


def stopped_failures(p, e, row):
    """Recompute a negative diagnosis. A stopped step cannot establish a pass."""
    from .altium.verification import absolute_checks, proof, report

    if "after" not in e:
        return set()
    cap = replay_capture(e["after"]["raw_geometry"])
    bound(cap == e["after"], "Stopped capture differs from its source")
    action = row["action"]
    if "checks" in row:
        # The job can supersede an A06 receipt after a failed postcondition.
        # Without a reproducible mismatch, the diagnosis remains unknown.
        if action not in ("capture", "compile") and after_state(cap["board"]) != p["expected_after_sha256"]:
            return {"save_reload" if action == "reopen" else "native_readback"}
        return set()

    run = row.get("verification", {})
    if not run:
        return set()
    receipt = row["receipt"]
    events = [ev for ev in e["journal"] if ev.get("operation_id") == receipt["operation_id"]]
    outcome = one(events, "OUTCOME")
    bound(
        outcome.get("receipt_sha256") == digest(receipt)
        and outcome.get("verification_sha256") == digest(run),
        "Stopped verification differs from its native outcome",
    )
    reports = archived_reports(e)
    if action == "drc":
        from .altium.abi import same_path

        request = one(events, "REQUEST")
        bound(
            cap["backend"] == e["backend"]
            and same_path(cap["board_path"], p["target"]["path_hint"])
            and request["payload"]
            == receipt["payload_fingerprint"]
            == digest(dict(action="drc", ack_board=cap["board_path"])),
            "Stopped DRC names another board or request",
        )
        drc = verify_run(run, cap, reports)
        checks = absolute_checks(drc)
    elif action in ("apply_patch", "verify") and "post" in run:
        before = replay_capture(e["before"]["raw_geometry"])
        bound(before == e["before"], "Stopped baseline differs from its source")
        patch = job_patch(p)
        match_capture(p["target"], before, e["backend"])
        plan = p["steps"][1]["payload"]["expected_plan"]
        entries = [ev for ev in e["journal"] if ev.get("operation_id") == patch["operation_id"]]
        readback = one(entries, "READBACK_VERIFIED")
        for phase, capture in (("baseline", before), ("post", cap)):
            drc = verify_run(run[phase], capture, reports)
            verify_walks(capture, patch, run[phase]["connectivity"], stable=run[phase]["stable"])
        writes = [ev["entry"] for ev in entries if ev["phase"] == "STEP_VERIFIED"]
        checks, _ = proof(
            run["baseline"],
            run["post"],
            patch,
            before,
            cap,
            plan,
            {"steps": writes},
            readback["board_digest"],
        )
    else:
        return set()
    bound(receipt["checks"] == report(cap, drc, **checks), "Stopped diagnosis differs from observations")
    return {name for name, status in checks.items() if status == "FAIL"}


def bound(condition, message):
    require(condition, "INVALID_EVIDENCE", message)


def native_phases(action, plan):
    phases = [("REQUEST", action)]
    if action in ("apply_patch", "save", "reopen"):
        phases.extend([("CHECKPOINT_REQUEST", None), ("PREPARED", None)])
    if action == "apply_patch":
        phases[0] = ("REQUEST", "patch")
        phases.append(("BASELINE_CHECKS", None))
        for i in range(len(plan["steps"])):
            phases.extend((phase, i) for phase in ("STEP_PREPARED", "SENT", "ACK", "STEP_VERIFIED"))
        phases.append(("READBACK_VERIFIED", None))
    if action in ("apply_patch", "verify"):
        phases.extend([("CHECK_REPORT", None), ("NATIVE_CHECKED", None)])
    if action == "apply_patch":
        phases.append(("ACCEPTED", None))
    elif action == "save":
        phases.extend([("SENT", "save"), ("ACK", "save")])
    elif action == "reopen":
        phases.extend(("SENT", stage) for stage in ("close", "open", "activate"))
    return phases


def verify_journal(p, e):
    ledger = e["journal"]
    sequence = [ev["sequence"] for ev in ledger]
    bound(sequence == sorted(set(sequence)), "Journal sequence is not strictly increasing")
    if p["backend"] == "fixture":
        expected = op_id(p, "apply_patch")
        bound(
            len(ledger) <= 1
            and all(ev["phase"] == "OUTCOME" and ev["operation_id"] == expected for ev in ledger)
            and (ledger or e["status"] != "COMPLETED"),
            "Unexpected fixture journal entry",
        )
        return
    pos = 0

    def job_entry(phase):
        nonlocal pos
        bound(pos < len(ledger), "Incomplete job journal")
        ev = ledger[pos]
        bound(ev.get("job_id") == p["job_id"] and ev["phase"] == phase, "Unexpected job journal entry")
        pos += 1
        return ev

    bound(job_entry("JOB_REQUEST")["job_sha256"] == e["job_sha256"], "Journal names another job")
    for row, spec in zip(e["steps"], p["steps"]):
        action = row["action"]
        start = pos
        while pos < len(ledger) and "operation_id" in ledger[pos]:
            bound(ledger[pos]["operation_id"] == op_id(p, action), "Journal names another operation")
            pos += 1
        events = ledger[start:pos]
        success = row["status"] == spec["expect"]
        if action in ("capture", "compile", "reconcile_report"):
            bound(not events, "Unexpected native operation on a read-only step")
        elif events or success:
            expected = native_phases(action, p["steps"][1]["payload"]["expected_plan"])
            phases = [(ev["phase"], ev.get("index", ev.get("stage", ev.get("action")))) for ev in events]
            # A failed operation can close early, or leave an interrupted prefix.
            closed = phases[-1:] == [("OUTCOME", None)]
            prefix = phases[:-1] if closed else phases
            bound(
                prefix
                and prefix == expected[: len(prefix)]
                and (not success or (closed and prefix == expected)),
                "Native journal phases differ from the executed step",
            )
        entry = job_entry("JOB_STEP")
        if not e["redacted"]:
            bound(entry["step_sha256"] == digest(row), "Step differs from job journal")
    bound(pos == len(ledger), "Unexpected trailing journal entry")


def one(events, phase):
    found = [ev for ev in events if ev["phase"] == phase]
    bound(len(found) == 1, f"Expected one {phase} journal entry")
    return found[0]


def replay_capture(raw):
    from .altium.adapter import CAPTURE_PROBES, parse_reply
    from .altium.normalize import normalize_capture

    session = raw["session"]
    path = session["board_path"]
    ping = parse_reply("application.ping", {}, session["ping"], path)
    bound(ping["pong"] and all(session[k] == v for k, v in ping.items()), "Stored session and ping differ")
    for stamp in ("stamp_before", "stamp_after"):
        parse_reply("pcb.get_layout_model", {"section": "stamp"}, raw[stamp], path)
    for section, pages in raw["sections"].items():
        for page in pages:
            parse_reply("pcb.get_layout_model", {"section": section}, page, path)
    for kind, pages in raw["rows"].items():
        offset = 0
        for page in pages:
            fields = parse_reply("rows.read_rows", {"kind": kind, "offset": offset}, page, path)
            offset += fields["count"]
    for name, key in CAPTURE_PROBES.items():
        parse_reply(key, {}, raw[name], path)
    for name, reply in raw["rule_properties"].items():
        parse_reply("pcb.get_rule_properties", {"name": name}, reply, path)
    return normalize_capture(raw)


def verify_native_evidence(p, e, reports, readback_only):
    from .altium.adapter import parse_reply
    from .altium.connectivity import required_pairs
    from .altium.native_edits import check_session
    from .altium.verification import absolute_checks, report

    steps = e["steps"]
    before, after, patch = e["before"], e["after"], job_patch(p)
    for cap in (before, after):
        require(
            "raw_geometry" in cap and replay_capture(cap["raw_geometry"]) == cap,
            "CAPTURE_INCONSISTENT",
            "Evidence capture differs from its source",
        )
    match_capture(p["target"], before, e["backend"])
    require(
        target_for(after)["board_id"] == p["target"]["board_id"]
        and after["backend"] == before["backend"]
        and after["rule_fingerprint"] == before["rule_fingerprint"]
        and after_state(after["board"]) == p["expected_after_sha256"],
        "INVALID_EVIDENCE",
        "After-state differs",
    )
    ping = before["raw_geometry"]["session"]
    require(
        e["ping"] == {k: ping[k] for k in ("protocol_version", "script_version", "altium_version")},
        "INVALID_EVIDENCE",
        "Live ping and capture disagree",
    )

    check_session(after["raw_geometry"]["session"], ping)
    live = after
    if any(row["action"] == "reopen" for row in steps):
        reopen_events = [ev for ev in e["journal"] if ev.get("operation_id") == op_id(p, "reopen")]
        live = replay_capture(one(reopen_events, "REQUEST")["raw_before"])
        check_session(live["raw_geometry"]["session"], ping)
        bound(live["fingerprint"] == after["fingerprint"], "Reopen changed the verified board")
    plan = p["steps"][1]["payload"]["expected_plan"]
    job_steps = [ev for ev in e["journal"] if ev.get("job_id") == p["job_id"] and ev["phase"] == "JOB_STEP"]
    for index, row in enumerate(steps[2:3] if readback_only else steps[2:-1], 2):
        action = row["action"]
        r = row.get("receipt", {})
        require(
            r.get("ok") is (not readback_only) and r["status"] == row["status"],
            "INVALID_EVIDENCE",
            "Missing successful step receipt",
        )
        events = [event for event in e["journal"] if event.get("operation_id") == r["operation_id"]]
        native_action = "patch" if action == "apply_patch" else action
        args = (
            dict(patch=patch, baseline=before)
            if action == "apply_patch"
            else {"ack_board": before["board_path"]}
        )
        if action == "verify":
            args["patch_operation_id"] = patch["operation_id"]
        require(
            events
            and events[0].get("phase") == "REQUEST"
            and events[0].get("action") == native_action
            and events[0].get("payload")
            == r["payload_fingerprint"]
            == digest(dict(action=native_action, **args))
            and events[-1].get("phase") == "OUTCOME"
            and events[-1].get("receipt_sha256") == digest(r),
            "INVALID_EVIDENCE",
            "Receipt and A06 document journal disagree",
        )
        start_cap = before if action == "apply_patch" else live
        bound(
            job_steps[index - 1]["sequence"]
            < events[0]["sequence"]
            <= events[-1]["sequence"]
            < job_steps[index]["sequence"]
            and events[0]["board_digest"] == digest(start_cap["board"])
            and "error" not in row
            and ("checks" in row) == (action in ("save", "reopen")),
            "Job step differs from its journaled request or checks",
        )
        if action in ("apply_patch", "save", "reopen"):
            prepared = one(events, "PREPARED")
            bound(
                prepared["before_fingerprint"] == r["before_fingerprint"] == start_cap["fingerprint"]
                and prepared["checkpoint"] == r["checkpoint_id"],
                "Checkpoint and request differ",
            )
        if action == "apply_patch":
            bound(events[0].get("patch_sha256") == digest(patch), "Journal names another patch")
            entries = verify_writes(events, before, live, patch, plan)
            baseline_event = one(events, "BASELINE_CHECKS")
            baseline_sha = baseline_event["observation_sha256"]
            drc = row["verification"]["baseline"]["drc"]
            baseline_checks = absolute_checks(drc)
            if baseline_checks["native_drc"] == "FAIL":
                baseline_checks["native_drc"] = "NOT_RUN"
            bound(
                baseline_event["checks"] == report(before, drc, **baseline_checks),
                "Baseline report differs",
            )
        if action in ("apply_patch", "verify", "drc"):
            require(
                events[-1].get("verification_sha256") == digest(row["verification"]),
                "INVALID_EVIDENCE",
                "Verification details differ from the recorded A06 outcome",
            )
        if action in ("apply_patch", "verify"):
            verify_patch_checks(
                row, before, live, patch, plan, entries, baseline_sha, reports, readback_only
            )
            if not readback_only:
                bound(
                    one(events, "NATIVE_CHECKED")["fingerprint"] == live["fingerprint"],
                    "Checked board differs",
                )
            bound(one(events, "CHECK_REPORT")["checks"] == r["checks"], "A10 journal checks differ")
        elif action == "drc":
            drc = verify_run(row["verification"], live, reports)
            checks = absolute_checks(drc)
            bound(
                all(status == "PASS" for status in checks.values())
                and r["checks"] == report(live, drc, **checks),
                "Absolute DRC and its receipt disagree",
            )
        elif action == "save":
            sent, ack = one(events, "SENT"), one(events, "ACK")
            saved = parse_reply("application.save_document", {}, ack["reply"], before["board_path"])
            disk = row["verification"]["disk"]
            bound(
                disk["size"] > 0
                and disk != prepared["disk_before"]
                and digest(disk) == events[-1]["disk_sha256"]
                and sent["stage"] == ack["stage"] == "save"
                and sent["sequence"] < ack["sequence"]
                and saved["saved"] is True
                and row["checks"] == check_report({"disk_save": "PASS"}, live["fingerprint"])
                and "checks" not in r,
                "Save receipt and disk observation disagree",
            )
        elif action == "reopen":
            proof = row["verification"]["reopen"]
            walks = verify_walks(after, patch, proof["connectivity"])
            pairs = required_pairs(patch, steps[2]["verification"]["post"]["connectivity"], walks)
            bound(
                prepared["disk_before"] == disk
                and [ev["stage"] for ev in events if ev["phase"] == "SENT"] == ["close", "open", "activate"]
                and events[-1]["board_digest"] == digest(after["board"])
                and r["after_fingerprint"] == proof["fingerprint"] == after["fingerprint"]
                and pairs["status"] == "PASS"
                and pairs == proof["pairs"]
                and row["checks"] == check_report({"save_reload": "PASS"}, after["fingerprint"])
                and "checks" not in r,
                "Reopened capture, disk or required pad pairs disagree",
            )
    return "applied" if readback_only else "verified"


def verify_writes(events, before, after, patch, plan):
    from .altium.adapter import parse_reply
    from .altium.native_edits import check_session
    from .altium.native_executor import acknowledged, patch_objects, verify_delta
    from .altium.native_readback import verify_step
    from .altium.verification import report

    phases = ("STEP_PREPARED", "SENT", "ACK", "STEP_VERIFIED")
    stream = [ev for ev in events if ev["phase"] in phases]
    bound(
        [(ev["index"], ev["phase"]) for ev in stream]
        == [(i, phase) for i in range(len(plan["steps"])) for phase in phases],
        "Incomplete or unordered native writes",
    )
    caps = [before]
    for prepared in stream[4::4]:
        cap = replay_capture(prepared["raw_before"])
        check_session(cap["raw_geometry"]["session"], before["raw_geometry"]["session"])
        caps.append(cap)
    caps.append(after)
    entries = []
    _, desired = patch_objects(patch, before)
    for i, step in enumerate(plan["steps"]):
        prepared, _, ack, verified = stream[4 * i : 4 * i + 4]
        raw = ack["reply"]
        fields = parse_reply(step["verb"], step["arguments"], raw, before["board_path"])
        bound(
            prepared["step_sha256"] == digest(step)
            and prepared["before_fingerprint"] == caps[i]["fingerprint"]
            and verified["board_digest"] == digest(caps[i + 1]["board"])
            and acknowledged(step, fields),
            "Native acknowledgement or capture differs",
        )
        addresses = verify_step(caps[i], caps[i + 1], step, desired, raw)
        entry = dict(
            index=i, verb=step["verb"], targets=step["targets"], addresses=addresses, native_result=raw
        )
        checks = report(
            caps[i + 1], {}, native_write="PASS", native_readback="PASS", protected_geometry="PASS"
        )
        bound(verified["entry"] == entry and verified["checks"] == checks, "Native write readback differs")
        entries.append(entry)
    readback = one(events, "READBACK_VERIFIED")
    bound(
        entries
        and readback["sequence"] > stream[-1]["sequence"]
        and readback["board_digest"] == digest(after["board"]),
        "Native readback differs",
    )
    verify_delta(patch, before, after)
    return entries


def verify_walks(cap, patch, observed, *, stable=True):
    from .altium.adapter import parse_reply
    from .altium.connectivity import evaluate_walks, walk_context

    if "unrouted" in observed:
        parse_reply("pcb.get_unrouted_nets", {}, observed["unrouted"], cap["board_path"])
    for walk in observed["walks"]:
        if "response" in walk:
            parse_reply("pcb.connected_copper", {}, walk["response"], cap["board_path"])

    try:
        context = walk_context(cap, patch)
    except EdaError as exc:
        expected = dict(status="UNKNOWN", walks=[], shorts=[], pairs=[], error=str(exc))
    else:
        expected = evaluate_walks(context, patch["task"]["net"], observed["walks"])
    if not stable:
        expected["status"] = "UNKNOWN"
    bound(
        {k: v for k, v in observed.items() if k not in ("unrouted", "unrouted_error")} == expected,
        "Connectivity summary differs from raw pad walks",
    )
    return expected


def verify_run(observation, cap, reports):
    from .altium.adapter import parse_reply
    from .altium.drc import confirm_batch_source, confirm_report, parse_report, rule_coverage

    drc = observation["drc"]
    stable = observation.get("observed_board_digest") == digest(cap["board"])
    bound(
        observation["stable"] is stable
        and drc["capture_fingerprint"] == cap["fingerprint"]
        and drc["backend"] == cap["backend"],
        "Observation and capture differ",
    )
    bound(type(drc["complete"]) is bool, "Invalid DRC completion indicator")
    if drc["complete"] or "sha256" in drc or "archive" in drc:
        bound(
            drc["sha256"] in reports and re.fullmatch(r"drc-[0-9a-f]{32}\.html", drc["archive"]),
            "DRC run has no matching archive",
        )
    if "response" in drc:
        parse_reply("pcb.run_drc", {}, drc["response"], cap["board_path"])
    if drc["complete"]:
        bound(
            stable and drc["after"] != drc["before"] and drc["after"]["size"] > 0 and "error" not in drc,
            "Missing a fresh and stable batch observation",
        )
        confirm_batch_source(
            drc["response"], cap["board_path"], cap["raw_geometry"]["session"]["workspace_dir"]
        )
        confirm_report(cap, drc)
        bound(
            sum(r["violations"] for r in drc["checked_rules"]) == drc["counts"]["violations"],
            "DRC rule totals disagree",
        )
        data = reports[drc["sha256"]]
        if data is not None:
            bound(
                len(data) == drc["after"]["size"]
                and all(drc[k] == v for k, v in parse_report(data).items()),
                "DRC tables differ from archived HTML",
            )
    bound(drc["coverage"] == rule_coverage(cap, drc), "DRC rule coverage differs")
    return drc


def verify_patch_checks(row, before, live, patch, plan, entries, baseline_sha, reports, readback_only):
    from .altium.verification import proof, report

    verified = row["verification"]
    baseline, post = verified["baseline"], verified["post"]
    bound(digest(baseline) == baseline_sha, "Verification used another patch baseline")
    for observation, cap in ((baseline, before), (post, live)):
        verify_run(observation, cap, reports)
        verify_walks(cap, patch, observation["connectivity"], stable=observation["stable"])
    checks, details = proof(
        baseline, post, patch, before, live, plan, {"steps": entries}, digest(live["board"])
    )
    if row["action"] == "verify":
        details["patch_operation_id"] = patch["operation_id"]
    bound(
        verified == details
        and row["receipt"]["after_fingerprint"] == live["fingerprint"]
        and row["receipt"]["checks"] == report(live, post["drc"], **checks)
        and checks["native_readback"] == checks["native_write"] == "PASS"
        and all(status == "PASS" for status in checks.values()) != readback_only,
        "A10 receipt differs from recomputed checks",
    )

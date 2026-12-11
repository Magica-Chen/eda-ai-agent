"""Collect and project evidence from actual executor receipts."""

import base64
import hashlib
import re
from copy import deepcopy

from . import __version__
from .contracts import check_report
from .errors import require
from .jobs import UPSTREAM, op_id, seal
from .storage import digest


def record_read(p, action, status, revision, check):
    checks = check_report({check: "PASS"}, revision)
    receipt = dict(
        schema="eda-ai-agent.receipt.v1",
        operation_id=op_id(p, action),
        backend={"pinned_upstream": "native"}.get(p["backend"], p["backend"]),
        payload_fingerprint=digest([p["job_id"], action, revision]),
        after_fingerprint=revision,
        status="PRECHECKED" if action != "reconcile_report" else "ACCEPTED",
        ok=True,
        checks=checks,
    )
    return dict(action=action, status=status, receipt=receipt)


def reporting(backend, steps):
    from .altium.verification import CHECKS

    fields = dict.fromkeys(CHECKS, "NOT_RUN")
    for step in steps:
        for row in step.get("checks", step.get("receipt", {}).get("checks", {})).get("checks", []):
            name, status = row["name"], row["status"]
            if status == "PASS" and step["status"] in ("REJECTED", "IN_DOUBT"):
                status = "UNKNOWN"
            if name in fields and status != "NOT_RUN":
                # Preserve a failed check if another step checked the same property.
                if fields[name] != "FAIL":
                    fields[name] = status if backend == "pinned_upstream" or status != "PASS" else "UNKNOWN"
    fields["release_acceptance"] = "INCOMPLETE" if backend == "pinned_upstream" else "BLOCKED"
    return fields


def report_files(steps):
    reports = {}
    for s in steps:
        v = s.get("verification", {})
        for run in (v, v.get("baseline", {}), v.get("post", {})):
            drc = run.get("drc", {})
            if drc.get("sha256") and drc.get("archive"):
                reports[drc["sha256"]] = drc["archive"]
    return reports


def portable_error(error):
    return {key: error[key] for key in ("code", "message")}


def portable_verification(verification):
    """Keep adapter-specific exception details in the executor's local journal."""
    result = verification.copy()
    drc = result.get("drc", {})
    if "response_error" in drc:
        result["drc"] = dict(drc, response_error=portable_error(drc["response_error"]))
    for phase in ("baseline", "post"):
        if phase in result:
            result[phase] = portable_verification(result[phase])
    return result


def portable_step(step):
    result = step.copy()
    if "error" in result:
        result["error"] = portable_error(result["error"])
    if "verification" in result:
        result["verification"] = portable_verification(result["verification"])
    return result


def journal_excerpt(events, ids, job_id):
    fields = (
        "sequence",
        "operation_id",
        "phase",
        "action",
        "payload",
        "index",
        "board_digest",
        "before_fingerprint",
        "fingerprint",
        "stage",
        "checks",
        "disk_before",
        "entry",
        "checkpoint",
    )
    rows = []
    for e in events:
        if e.get("job_id") == job_id:
            entry = {k: e[k] for k in ("sequence", "phase", "job_id")}
            if e["phase"] == "JOB_REQUEST":
                entry["job_sha256"] = e["job_sha256"]
            elif e["phase"] == "JOB_STEP":
                entry["step_sha256"] = digest(portable_step(e["step"]))
            rows.append(entry)
            continue
        if e.get("operation_id") not in ids:
            continue
        row = {k: e[k] for k in fields if k in e}
        if e["phase"] == "REQUEST":
            row["board_digest"] = digest(e["baseline"]["board"])
            if e["action"] == "reopen":
                # Native addresses may change on reopen. Preserve the last
                # capture in the identity epoch in which the writes occurred.
                row["raw_before"] = e["baseline"]["raw_geometry"]
        elif e["phase"] == "STEP_PREPARED":
            row["step_sha256"] = digest(e["step"])
            if e["index"]:
                row["raw_before"] = e["before"]["raw_geometry"]
        elif e["phase"] == "ACK":
            row["reply"] = e["reply"]
        elif e["phase"] == "BASELINE_CHECKS":
            row["observation_sha256"] = digest(portable_verification(e["evidence"]))
        elif e["phase"] == "OUTCOME":
            if "disk" in e["result"]:
                row["disk_sha256"] = digest(e["result"]["disk"])
            if "capture" in e["result"]:
                row["board_digest"] = digest(e["result"]["capture"]["board"])
            row["receipt_sha256"] = digest(e["result"]["receipt"])
            if "verification" in e["result"]:
                row["verification_sha256"] = digest(portable_verification(e["result"]["verification"]))
        if e["phase"] == "REQUEST" and e.get("patch") is not None:
            row["patch_sha256"] = digest(e["patch"])
        rows.append(row)
    return rows


def evidence_payload(job, status, steps, journal, before, after):
    p = job["payload"]
    fields = dict(
        job_id=p["job_id"],
        job_sha256=job["sha256"],
        backend=p["backend"],
        executor_version=__version__,
        upstream_pin=UPSTREAM,
        ping={},
        status=status,
        steps=steps,
        journal=journal,
        reports=[{"sha256": h} for h in sorted(report_files(steps))],
        reporting=reporting(p["backend"], steps),
        redacted=False,
    )
    if before:
        fields["before"] = before
        if "raw_geometry" in before:
            session = before["raw_geometry"]["session"]
            fields["ping"] = {
                k: session[k] for k in ("script_version", "protocol_version", "altium_version")
            }
    if after:
        fields["after"] = after
    return fields


def summary(cap):
    board = cap.get("board", cap)
    fp = cap.get("fingerprint") or digest(board)
    nets = {
        o["net"]
        for group in ("pads", "tracks", "vias", "arcs", "fills", "regions", "polygons")
        for o in board[group]
        if o.get("net")
    }
    return dict(
        fingerprint=fp,
        geometry_fingerprint=fp,
        rule_fingerprint=digest(board["constraints"]),
        net_hashes=sorted(digest(["net", n]) for n in nets),
    )


def publish(payload, key=None, *, redact=False, include_reports=False, directory=None):
    p = deepcopy(payload)
    p["steps"] = [portable_step(step) for step in p["steps"]]
    if redact:
        p["redacted"] = True
        for k in ("before", "after"):
            if k in p:
                p[k] = summary(p[k])
        for step in p["steps"]:
            step.pop("verification", None)
            if "error" in step:
                step["error"] = {"code": step["error"]["code"]}
            if "receipt" in step:
                step["receipt"].pop("checkpoint_id", None)
        # Free text, native acknowledgements, board paths and net-bearing rule descriptors stay on B.
        p["journal"] = [
            {
                k: v
                for k, v in e.items()
                if k
                in (
                    "sequence",
                    "operation_id",
                    "phase",
                    "action",
                    "job_id",
                    "job_sha256",
                    "step_sha256",
                    "stage",
                    "payload",
                    "receipt_sha256",
                    "patch_sha256",
                    "board_digest",
                    "index",
                )
            }
            for e in p["journal"]
        ]
    elif include_reports:
        files = report_files(p["steps"])
        for report in p["reports"]:
            name = files[report["sha256"]]
            require(
                re.fullmatch(r"drc-[0-9a-f]{32}\.html", name), "INTEGRITY_FAILURE", "Invalid archive name"
            )
            data = (directory / name).read_bytes()
            require(
                hashlib.sha256(data).hexdigest() == report["sha256"],
                "INTEGRITY_FAILURE",
                "Archived DRC bytes changed",
            )
            report["content_base64"] = base64.b64encode(data).decode("ascii")
    return seal("evidence.v1", p, key)

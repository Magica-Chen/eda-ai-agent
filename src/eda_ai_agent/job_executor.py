"""Offline Machine B job runner. All native actions hold the A06 document lock."""

import asyncio
from copy import deepcopy

from .altium.abi import same_path
from .altium.native_edits import check_session, compile_with_after
from .altium.transaction import blocked
from .altium.connectivity import connectivity, required_pairs
from .contracts import check_report
from .errors import EdaError, require
from .job_evidence import evidence_payload, journal_excerpt, publish, record_read
from .jobs import after_state, job_patch, match_capture, op_id, plan_options, validate_job
from .storage import digest


async def execute(tx, job):
    from .service import Service

    p = job["payload"]
    patch = job_patch(p)
    before = latest = None
    steps = []
    status = "COMPLETED"
    operations = tx.journal.operations()
    ids = {op_id(p, step["action"]) for step in p["steps"]}
    require(
        len(ids) == len(p["steps"]) and not ids.intersection(operations),
        "IDEMPOTENCY_CONFLICT",
        "A job operation ID is already in use",
    )
    tx.journal.record("JOB_REQUEST", job_id=p["job_id"], job_sha256=job["sha256"])
    for spec in p["steps"]:
        action = spec["action"]
        row = {"action": action}
        try:
            if action == "capture":
                before = latest = await tx.observe()
                match_capture(p["target"], before, p["backend"])
                row = record_read(p, action, "CAPTURED", before["fingerprint"], "base_and_rules")
            elif action == "compile":
                inspection = plan_options(Service(tx.journal.directory.parent), before["board"], p)
                plan, after = compile_with_after(patch, before, inspection=inspection)
                require(
                    plan == spec["payload"]["expected_plan"]
                    and after_state(after) == p["expected_after_sha256"],
                    "PLAN_MISMATCH",
                    "Local compilation differs from the exported operation or expected result",
                )
                row = record_read(p, action, "COMPILED", before["fingerprint"], "plan_equivalence")
            elif action == "reconcile_report":
                observed = await tx.observe()
                require(
                    observed["fingerprint"] == latest["fingerprint"],
                    "STALE_SNAPSHOT",
                    "Board changed after checks",
                )
                latest = observed
                row = record_read(p, action, "REPORTED", latest["fingerprint"], "final_fingerprint")
            else:
                if action == "reopen":
                    require(
                        tx.files.disk(tx.path) == steps[-1]["verification"]["disk"],
                        "STALE_SNAPSHOT",
                        "Saved file changed before reopen",
                    )
                args = {"expected_capture": latest}
                if action == "apply_patch":
                    args.update(patch=patch, baseline=before, inspection=inspection)
                else:
                    args["ack_board"] = tx.path
                    if action == "verify":
                        args["patch_operation_id"] = patch["operation_id"]
                result = await tx._run_locked(
                    "patch" if action == "apply_patch" else action, op_id(p, action), **args
                )
                row.update(status=result["status"], receipt=result["receipt"])
                for k in ("verification", "error"):
                    if k in result:
                        row[k] = result[k]
                if "disk" in result:
                    row.setdefault("verification", {})["disk"] = result["disk"]
                observed = await tx.observe()
                check_session(before["raw_geometry"]["session"], observed["raw_geometry"]["session"])
                latest = observed
                if row["status"] == spec["expect"]:
                    require(
                        after_state(latest["board"]) == p["expected_after_sha256"],
                        "READBACK_MISMATCH",
                        "Physical after-state differs from the exported result",
                    )
                    if "after_fingerprint" in result:
                        require(
                            result["after_fingerprint"] == latest["fingerprint"],
                            "STALE_SNAPSHOT",
                            "Receipt and live capture differ",
                        )
                    if action == "apply_patch":
                        patch_capture = latest
                        verified_post = result["verification"]["post"]["connectivity"]
                    if action == "reopen":
                        walks = await connectivity(tx.adapter, latest, patch)
                        pairs = required_pairs(patch, verified_post, walks)
                        fresh = await tx.observe()
                        require(
                            pairs["status"] == "PASS"
                            and latest["fingerprint"]
                            == fresh["fingerprint"]
                            == patch_capture["fingerprint"],
                            "REOPEN_MISMATCH",
                            "Reopened board or required pad pairs differ",
                        )
                        row["checks"] = check_report({"save_reload": "PASS"}, latest["fingerprint"])
                        row["verification"] = {
                            "reopen": {
                                "fingerprint": latest["fingerprint"],
                                "pairs": pairs,
                                "connectivity": walks,
                            }
                        }
            if row["status"] != spec["expect"]:
                status = "IN_DOUBT" if row["status"] == "IN_DOUBT" else "STOPPED"
        except (EdaError, OSError) as exc:
            uncertain = any(blocked(stream) for stream in tx.journal.operations().values())
            status = "IN_DOUBT" if uncertain or row.get("status") == "IN_DOUBT" else "STOPPED"
            row.update(
                status="IN_DOUBT" if status == "IN_DOUBT" else "REJECTED",
                error=exc.as_dict()["error"]
                if isinstance(exc, EdaError)
                else {"code": "NATIVE_IO_ERROR", "message": str(exc)},
            )
        if row["status"] in ("REJECTED", "IN_DOUBT") and (
            ("receipt" in row and row["receipt"]["status"] != row["status"])
            or action in ("reopen", "reconcile_report")
        ):
            # The A06 receipt remains in its OUTCOME. The job receipt also
            # accounts for the observation that stopped this step.
            condition = "save_reload" if action == "reopen" else "native_readback"
            drift = row.get("error", {}).get("code") in {
                "READBACK_MISMATCH",
                "REOPEN_MISMATCH",
                "STALE_SNAPSHOT",
                "STALE_CONSTRAINTS",
            }
            row["checks"] = check_report({condition: "FAIL" if drift else "UNKNOWN"}, latest["fingerprint"])
            if "receipt" in row:
                row["receipt"] = dict(row["receipt"], ok=False, status=row["status"], checks=row["checks"])
        if "receipt" not in row:
            revision = latest["fingerprint"] if latest else p["target"]["base_fingerprint"] + ":unobserved"
            row["receipt"] = dict(
                schema="eda-ai-agent.receipt.v1",
                operation_id=op_id(p, action),
                backend="native" if p["backend"] == "pinned_upstream" else p["backend"],
                payload_fingerprint=digest(spec),
                ok=False,
                status=row["status"],
                checks=row.get("checks") or check_report({"job_preconditions": "FAIL"}, revision),
            )
        elif "checks" not in row["receipt"] and "checks" not in row:
            revision = latest["fingerprint"] if latest else p["target"]["base_fingerprint"] + ":unobserved"
            condition = "disk_save" if action == "save" else "step_result"
            row["checks"] = check_report(
                {condition: "PASS" if row["status"] == spec["expect"] else "UNKNOWN"}, revision
            )
        steps.append(row)
        tx.journal.record("JOB_STEP", job_id=p["job_id"], step=row)
        if status != "COMPLETED":
            break
    excerpt = journal_excerpt(tx.journal.events, ids, p["job_id"])
    evidence = evidence_payload(job, status, steps, excerpt, before, latest)
    tx.journal.record("JOB_OUTCOME", job_id=p["job_id"], evidence=evidence)
    return evidence


def run_job(host, job, ack_board, *, key=None, require_hmac=False, include_reports=False, redact=False):
    job = deepcopy(job)
    p = validate_job(job, key, require_hmac)
    tx = host.transactions
    require(ack_board == tx.path, "BOARD_ACK_REQUIRED", "Acknowledge the exact canonical bound board")
    require(
        tx.path.lower().endswith("_eda_ai_test.pcbdoc"),
        "TEST_BOARD_REQUIRED",
        "Native jobs require a disposable test board",
    )
    require(
        same_path(p["target"]["path_hint"], tx.path)
        and p["target"]["board_id"] == tx.journal.document["board_id"],
        "WRONG_BOARD",
        "Job does not target the bound board",
    )
    require(p["backend"] == tx.adapter.backend, "BACKEND_MISMATCH", "Job backend differs from the adapter")
    with tx.locked(writing_patch=True):
        history = [e for e in tx.journal.events if e.get("job_id") == p["job_id"]]
        if history:
            require(
                history[0]["job_sha256"] == job["sha256"],
                "IDEMPOTENCY_CONFLICT",
                "Job ID has another payload",
            )
        outstanding = [ident for ident, events in tx.journal.operations().items() if blocked(events)]
        require(not outstanding, "DOCUMENT_IN_DOUBT", "A06 recovery required", operation_ids=outstanding)
        if history:
            require(
                history[-1]["phase"] == "JOB_OUTCOME" and history[-1]["evidence"]["status"] != "IN_DOUBT",
                "JOB_IN_DOUBT",
                "Interrupted job requires operator review",
            )
            # Rebuild the portable excerpt from the original A06 records so that
            # replay of a previously cached job uses the current evidence schema.
            outcome = history[-1]
            ids = {op_id(p, spec["action"]) for spec in p["steps"]}
            events = tx.journal.events[: outcome["sequence"] - 1]
            evidence = dict(outcome["evidence"], journal=journal_excerpt(events, ids, p["job_id"]))
        else:
            evidence = asyncio.run(execute(tx, job))
        return publish(
            evidence, key, redact=redact, include_reports=include_reports, directory=tx.journal.directory
        )

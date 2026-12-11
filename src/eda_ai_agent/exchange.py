"""Machine A export ledger, verified evidence import, and offline fixture exchange."""

from . import planning
from .errors import EdaError, require
from .job_evidence import evidence_payload, publish, record_read
from .jobs import (
    after_state,
    job_patch,
    key_bytes,
    make_job,
    plan_options,
    seal,
    target_for,
    unseal,
    validate_job,
)
from .job_import import recompile_export, replay_evidence, verify_evidence
from .model import validate_board
from .storage import atomic_json, digest, exclusive, read_json


def exported_path(service, ident):
    return service.root / "exported-jobs" / (digest(ident) + ".json")


def register(service, job):
    path = exported_path(service, job["payload"]["job_id"])
    if path.exists():
        require(read_json(path) == job, "IDEMPOTENCY_CONFLICT", "Exported job ID already bound")
    else:
        atomic_json(path, job)
    return job


def export_context(state, patch):
    context = {}
    if state.get("plans"):
        context["plans"] = list(state["plans"].values())
    record = state.get("plan_candidates", {}).get(patch["operation_id"], {})
    if record.get("authorization_id"):
        context["authorization_id"] = record["authorization_id"]
    return context


def fixture_job(board, patch, after_sha256, key=None, **context):
    require("backend" not in board, "BACKEND_MISMATCH", "Fixture job needs a fixture board")
    target = dict(
        board_id=board["board_id"],
        path_hint=board["board_id"],
        base_fingerprint=digest(board),
        constraint_fingerprint=digest(board["constraints"]),
    )
    return seal(
        "job.v1",
        make_job(
            patch["operation_id"],
            "fixture",
            target,
            patch,
            after_sha256,
            "none",
            fixture_board=board,
            **context,
        ),
        key,
    )


def empty_state(board):
    validate_board(board)
    return dict(board=board, receipts={}, checkpoints={}, events=[])


def run_fixture(service, job, *, key=None, require_hmac=False, legacy_receipt=False, redact=False):
    p = validate_job(job, key, require_hmac)
    require(p["backend"] == "fixture", "BACKEND_MISMATCH", "Expected a fixture job")
    board, patch = p["fixture_board"], job_patch(p)
    target = p["target"]
    require(
        "backend" not in board
        and target["board_id"] == board["board_id"] == target["path_hint"]
        and digest(board) == target["base_fingerprint"],
        "STALE_SNAPSHOT",
        "Fixture baseline differs",
    )
    require(
        target["constraint_fingerprint"] == digest(board["constraints"]),
        "STALE_CONSTRAINTS",
        "Fixture rules differ",
    )
    with exclusive(service.root):
        state = service._state() if service.file.exists() else empty_state(board)
        history = state.setdefault("fixture_jobs", {})
        previous = history.get(p["job_id"])
        if previous:
            require(
                previous["job_sha256"] == job["sha256"],
                "IDEMPOTENCY_CONFLICT",
                "Fixture job ID already bound",
            )
            if legacy_receipt:
                if previous["status"] != "COMPLETED":
                    err = previous["steps"][-1]["error"]
                    raise EdaError(err["code"], err["message"], **err.get("details", {}))
                return service._apply_locked(state, patch)
            return publish(previous, key, redact=redact)
        steps = []
        current = state["board"]
        receipt = state["receipts"].get(patch["operation_id"])
        if receipt:
            receipt = service._apply_locked(state, patch)
            if not receipt["effect_current"] and legacy_receipt:
                return receipt
        action = "capture"
        failure = None
        try:
            if receipt:
                require(
                    receipt["effect_current"]
                    and receipt["before_fingerprint"] == digest(board)
                    and receipt["after_fingerprint"] == p["expected_after_sha256"],
                    "STALE_SNAPSHOT",
                    "Fixture receipt no longer describes the board",
                )
            else:
                require(
                    digest(current["constraints"]) == target["constraint_fingerprint"],
                    "STALE_CONSTRAINTS",
                    "Fixture rules changed",
                )
                require(digest(current) == digest(board), "STALE_SNAPSHOT", "Fixture board changed")
            steps.append(record_read(p, action, "CAPTURED", digest(board), "base_and_rules"))
            action = "compile"
            if not receipt:
                after, _ = service._inspect_workspace(state, patch)
                require(
                    digest(after) == p["expected_after_sha256"], "PLAN_MISMATCH", "Fixture result differs"
                )
            steps.append(record_read(p, action, "COMPILED", digest(board), "plan_equivalence"))
            action = "apply_patch"
            if not receipt:
                receipt = service._apply_locked(state, patch)
            steps.append(dict(action=action, status=receipt["status"], receipt=receipt))
            steps.append(
                record_read(p, "reconcile_report", "REPORTED", digest(state["board"]), "final_fingerprint")
            )
        except EdaError as exc:
            failure = exc
            steps.append(dict(action=action, status="REJECTED", error=exc.as_dict()["error"]))
        journal = [
            dict(
                sequence=i,
                phase="OUTCOME",
                operation_id=patch["operation_id"],
                receipt_sha256=digest(event["receipt"]),
            )
            for i, event in enumerate(state["events"], 1)
            if event.get("receipt", {}).get("operation_id") == patch["operation_id"]
        ]
        history[p["job_id"]] = evidence_payload(
            job,
            "STOPPED" if failure else "COMPLETED",
            steps,
            journal,
            current if failure else board,
            state["board"],
        )
        evidence = publish(history[p["job_id"]], key, redact=redact)
        atomic_json(service.file, state)
        if failure and legacy_receipt:
            raise failure
        return receipt if legacy_receipt else evidence


class ExchangeService:
    def bundle_native_export(self, job_id, capture, patch, durability="none", connection_id=None):
        from .altium.native_edits import compile_with_after

        with exclusive(self.root):
            state = self._state() if self.file.exists() else empty_state(capture["board"])
            require(state["board"] == capture["board"], "STALE_SNAPSHOT", "Workspace and capture differ")
            ref = patch.get("plan_ref", {})
            require(
                connection_id is None or connection_id == ref.get("connection_id"),
                "OUT_OF_SCOPE",
                "Connection and patch differ",
            )
            options = self._inspection_options(state, patch)
            plan, after = compile_with_after(patch, capture, inspection=options)
            key = key_bytes(self.hmac_key)
            require(
                key is not None or not self.require_hmac, "HMAC_REQUIRED", "Export requires an operator key"
            )
            job = seal(
                "job.v1",
                make_job(
                    job_id,
                    capture["backend"],
                    target_for(capture),
                    patch,
                    after_state(after),
                    durability,
                    native_plan=plan,
                    **export_context(state, patch),
                ),
                key,
            )
            validate_job(job, key)
            return {"ok": True, "job": register(self, job)}

    def bundle_evidence_replay(self, evidence):
        from .qualification import replay

        key = key_bytes(self.hmac_key)
        if evidence.get("schema") == "eda-ai-agent.qualification.v1":
            return {"ok": True, "report": replay(evidence, key, self.require_hmac)}
        e = unseal("evidence.v1", evidence, key, self.require_hmac)
        path = exported_path(self, e["job_id"])
        require(path.is_file(), "JOB_MISMATCH", "No matching local export")
        job = read_json(path)
        p = validate_job(job, key, self.require_hmac)
        proof, checks = replay_evidence(job, e)
        if proof and p["backend"] == "fixture":
            self._replay_fixture(job, e)
        if proof and p["backend"] != "fixture":
            recompile_export(p, e["before"])
        return {
            "ok": True,
            "report": dict(job_id=e["job_id"], status=e["status"], proof=proof, reporting=checks),
        }

    def _replay_fixture(self, job, e):
        from .service import inspect_patch

        p = job["payload"]
        patch = job_patch(p)
        receipt = e["steps"][2]["receipt"]
        if "plan_ref" in patch and "plans" not in p:
            # Legacy planned exports kept their grant only on A. Import recorded
            # the exact verified transition before closing the connection.
            state = self._state()
            prior = state.get("imported_jobs", {}).get(e["job_id"])
            if prior is not None:
                transition = digest([job["sha256"], "verified", e["after"], receipt["checks"]])
                require(
                    prior in (transition, digest(e["steps"])),
                    "INVALID_EVIDENCE",
                    "Imported fixture transition differs",
                )
                return
            options = self._inspection_options(dict(state, board=e["before"]), patch)
        else:
            options = plan_options(self, e["before"], p)
        board, checks = inspect_patch(e["before"], patch, **options)
        require(
            board == e["after"] and checks == receipt["checks"],
            "INVALID_EVIDENCE",
            "Fixture replay differs",
        )

    def bundle_evidence_import(self, evidence):
        key = key_bytes(self.hmac_key)
        e = unseal("evidence.v1", evidence, key, self.require_hmac)
        with exclusive(self.root):
            path = exported_path(self, e["job_id"])
            require(path.is_file(), "JOB_MISMATCH", "No matching local export")
            job = read_json(path)
            p = validate_job(job, key, self.require_hmac)
            advancement = verify_evidence(job, e)
            result = dict(ok=True, job_id=e["job_id"], status=e["status"], advanced=False)
            if advancement is None:
                return result
            fixture = p["backend"] == "fixture"
            before, after = (e[k] if fixture else e[k]["board"] for k in ("before", "after"))
            state = self._state() if self.file.exists() else empty_state(before)
            imported = state.setdefault("imported_jobs", {})
            # Identify the applied transition by the verified data that A persists.
            # Report metadata can vary between presentations of the same proof.
            receipt = e["steps"][2]["receipt"]
            verified_receipts = [step["receipt"] for step in e["steps"]]
            proof = receipt["checks"] if fixture else verified_receipts
            transition = digest([job["sha256"], advancement, after, proof])
            if e["job_id"] in imported:
                require(
                    imported[e["job_id"]] in (transition, digest(e["steps"])),
                    "IDEMPOTENCY_CONFLICT",
                    "Recorded evidence differs",
                )
                return result
            require(
                state["board"] == before, "STALE_SNAPSHOT", "Workspace has advanced past the job baseline"
            )
            patch = job_patch(p)
            options = self._inspection_options(state, patch)
            if fixture:
                replay, checks = self._inspect_workspace(state, patch)
                require(
                    replay == after and checks == receipt.get("checks"),
                    "INVALID_EVIDENCE",
                    "Fixture replay differs",
                )
                self._apply_locked(state, patch)
            else:
                from .altium.native_edits import compile_with_after

                plan, predicted = compile_with_after(patch, e["before"], inspection=options)
                require(
                    plan == p["steps"][1]["payload"]["expected_plan"]
                    and after_state(predicted) == p["expected_after_sha256"],
                    "INVALID_EVIDENCE",
                    "Imported evidence differs from local compilation",
                )
                self._plan_applied(state, patch, receipt)
                state["board"] = after
                receipts = state.setdefault("native_receipts", {})
                for step in e["steps"]:
                    if "receipt" in step:
                        r = step["receipt"]
                        require(
                            r["operation_id"] not in receipts or receipts[r["operation_id"]] == r,
                            "IDEMPOTENCY_CONFLICT",
                            "Imported receipt ID already bound",
                        )
                        receipts[r["operation_id"]] = r
            if "plan_ref" in patch and advancement == "applied":
                ref = patch["plan_ref"]
                c = planning.by_id(state["plans"][ref["plan_id"]]["connections"], ref["connection_id"])
                c["last_failure"] = dict(
                    code="NATIVE_CHECKS_REQUIRED",
                    message="A10 has not verified the connection",
                    details=dict(receipt_id=receipt["operation_id"], checks=receipt["checks"]["checks"]),
                )
            if "plan_ref" in patch and advancement == "verified":
                ref = patch["plan_ref"]
                plan = state["plans"][ref["plan_id"]]
                c = planning.by_id(plan["connections"], ref["connection_id"])
                proof = receipt if fixture else e["steps"][3]["receipt"]
                c.update(status="verified", verification=proof["checks"])
                if proof["operation_id"] not in c["receipt_ids"]:
                    c["receipt_ids"].append(proof["operation_id"])
                for r in list(plan["reservations"]):
                    if r["owner"] == c["id"]:
                        planning.release(after, plan, r["id"])
            imported[e["job_id"]] = transition
            atomic_json(self.file, state)
            return {**result, "advanced": True}

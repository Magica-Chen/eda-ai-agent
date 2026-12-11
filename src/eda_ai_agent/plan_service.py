"""Workspace command handlers for connection plans. All mutations share the board/receipt lock."""

from . import planning as pl, repair
from .contracts import check_report, validate_receipt
from .errors import EdaError, require
from .geometry import collisions, connected_pad_pairs
from .model import validate_task
from .routing import propose
from .storage import atomic_json, digest, exclusive
from .support import kernel_board


class PlanningService:
    def plan_create(self, plan):
        with exclusive(self.root):
            state = self._state()
            result = pl.create(state, plan)
            atomic_json(self.file, state)
            return dict(ok=True, plan=result)

    def plan_status(self, plan_id):
        return dict(ok=True, plan=pl.plan_for(self._state(), plan_id))

    def plan_next(self, plan_id):
        state = self._state()
        plan = pl.plan_for(state, plan_id)
        pl.check_open(plan)
        active = pl.active_reservations(plan)
        pending = [pl.by_id(plan["connections"], i) for i in plan["order"]]
        pending = [c for c in pending if c["status"] in {"pending", "failed"}]
        budget = plan["budgets"]
        if pending and sum(len(c["attempts"]) for c in plan["connections"]) >= budget["max_total_attempts"]:
            raise pl.stalled(plan, "Total attempt budget exhausted")
        eligible = [c for c in pending if len(c["attempts"]) < budget["max_attempts_per_connection"]]
        c = next((c for c in eligible if c["status"] == "pending"), None)
        if not eligible and (pending or any(c["status"] == "blocked" for c in plan["connections"])):
            raise pl.stalled(plan, "No eligible pending connection")
        return dict(
            ok=True,
            plan_id=plan_id,
            connection=pl.connection_spec(c) if c else None,
            reservations=active,
            authorizations=[
                g
                for g in plan["authorizations"]
                if c
                and g["connection_id"] == c["id"]
                and g["expires_on_fingerprint_change"] == digest(state["board"])
            ],
        )

    def _plan_edit(self, plan_id, action, *args):
        with exclusive(self.root):
            state = self._state()
            plan = pl.plan_for(state, plan_id)
            action(state["board"], plan, *args)
            pl.validate_plan(state["board"], plan)
            atomic_json(self.file, state)
            return dict(ok=True, plan=plan)

    def plan_reserve(self, plan_id, reservation):
        return self._plan_edit(plan_id, pl.reserve, reservation)

    def plan_release(self, plan_id, reservation_id):
        return self._plan_edit(plan_id, pl.release, reservation_id)

    def plan_authorize(self, plan_id, authorization):
        return self._plan_edit(plan_id, pl.authorize, authorization)

    def _candidate_context(self, state, patch):
        from .model import check_patch_fields

        check_patch_fields(patch)
        require(
            isinstance(patch, dict) and "task" in patch and "operation_id" in patch,
            "INVALID_SCHEMA",
            "Expected a patch",
        )
        record = state.get("plan_candidates", {}).get(patch["operation_id"])
        if record:
            require(record["digest"] == digest(patch), "IDEMPOTENCY_CONFLICT", "Registered proposal changed")
        plan, c = pl.choose(
            state,
            patch["task"],
            record["plan_id"] if record else None,
            record["connection_id"] if record else None,
        )
        require(not plan or record, "OUT_OF_SCOPE", "Generate a proposal for the registered connection")
        grant = None
        if record:
            require(
                c["status"] == "proposed" and c["proposal_ids"][-1] == patch["operation_id"],
                "OUT_OF_SCOPE",
                "Proposal was superseded or the connection is closed",
            )
            grant = pl.grant_for(state["board"], plan, c, record["authorization_id"])
            require(
                patch["base_fingerprint"] == digest(state["board"]),
                "STALE_SNAPSHOT",
                "Re-read before replanning",
            )
            pl.scope_task(state["board"], patch["task"], grant)
        return record, plan, c, grant

    def _inspection_options(self, state, patch):
        record, plan, c, grant = self._candidate_context(state, patch)
        obs = pl.obstacles(state, plan, c, grant)
        if record:
            pl.check_open(plan)
            pl.check_cycle(plan, c["id"], record["victims"])
        context = (plan, c, grant, pl.repair_reservations(state, plan, grant)) if record else None
        return dict(reservations=obs, plan_context=context)

    def _inspect_workspace(self, state, patch):
        from .service import inspect_patch

        return inspect_patch(state["board"], patch, **self._inspection_options(state, patch))

    def _plan_proposal(
        self, task, plan_id, connection_id, authorization_id, options, *, repairing=False, object_ids=None
    ):
        from .service import inspect_patch

        with exclusive(self.root):
            state = self._state()
            board = state["board"]
            validate_task(board, task)
            plan, c = pl.choose(state, task, plan_id, connection_id)
            require(plan or authorization_id is None, "OUT_OF_SCOPE", "Grant needs a plan connection")
            grant = pl.grant_for(board, plan, c, authorization_id) if plan else None
            obs = pl.obstacles(state, plan, c, grant)
            if not plan:
                try:
                    patch = propose(board, task, **options, reservations=obs)
                except EdaError as exc:
                    raise pl.translate_failure(exc, obs)
                _, report = inspect_patch(board, patch, reservations=obs)
                return dict(ok=True, candidate=patch, checks=report, applied=False)
            applicable = pl.obstacles(state) if repairing else obs
            previous_failure = c.get("last_failure")
            ids = None
            if repairing:
                require(grant, "OUT_OF_SCOPE", "Repair needs a current grant")
                blockers = {b for b, _ in (previous_failure or {}).get("details", {}).get("blockers", [])}
                ids = (
                    sorted(object_ids)
                    if object_ids is not None
                    else sorted(
                        set(grant["object_ids"])
                        | {
                            i["id"]
                            for i in board["tracks"] + board["vias"]
                            if i["id"] in blockers and i["net"] in grant["nets"]
                        }
                    )
                )
            key = pl.attempt_key(board, plan, c, task, options, grant, applicable, ids)
            if repairing:
                require(
                    key in c["attempts"] or c["status"] == "failed",
                    "OUT_OF_SCOPE",
                    "Repair needs a failed attempt and its grant",
                )
            try:
                pl.begin_attempt(plan, c, key)
            except EdaError as exc:
                if exc.code == "PLAN_STALLED":
                    atomic_json(self.file, state)
                raise
            # Charge the attempt before search. A killed worker cannot spend the same request again.
            interrupted = dict(
                code="ATTEMPT_INTERRUPTED",
                message="No completed search outcome was recorded",
                details=dict(attempt_key=key),
            )
            c.update(status="failed", last_failure=interrupted)
            failures = state.setdefault("plan_failures", {})
            failures[key] = interrupted
            atomic_json(self.file, state)
            victims = []
            for_pair = pl.repair_reservations(state, plan, grant)
            try:
                pl.scope_task(board, task, grant)
                if repairing:
                    if not ids:
                        raise EdaError(
                            "OUT_OF_SCOPE",
                            "No blocking copper is authorized for removal",
                            needed_ids=sorted(blockers),
                            region=grant["region"],
                        )
                    require(
                        set(task["allow_delete_ids"]) <= set(ids),
                        "OUT_OF_SCOPE",
                        "Deletion requests differ",
                        needed_ids=task["allow_delete_ids"],
                    )
                    working, deletions = repair.remove_selected(board, task, grant, ids)
                    before = repair.topology(board, task)
                    lost = before - repair.topology(working, task)
                    victims = repair.affected_connections(
                        plan, c["id"], lost, ids, state.get("plan_owners", {}).get(plan["id"], {})
                    )
                    pl.check_cycle(plan, c["id"], victims)
                    patch = repair.generate(
                        board, task, plan, c, grant, working, deletions, before, lost, for_pair
                    )
                else:
                    # Planned rip-up always needs an operator grant and a bounded repair.
                    require(
                        not task["allow_delete_ids"],
                        "OUT_OF_SCOPE",
                        "Use an authorized repair for planned deletions",
                        needed_ids=task["allow_delete_ids"],
                    )
                    patch = propose(board, task, **options, reservations=obs)
                patch["operation_id"] = digest([plan["id"], key, patch["operation_id"]])
                patch["plan_ref"] = dict(plan_id=plan["id"], connection_id=c["id"])
                _, report = inspect_patch(
                    board, patch, reservations=obs, plan_context=(plan, c, grant, for_pair)
                )
            except EdaError as exc:
                failure = pl.translate_failure(exc, obs)
                failure.details["attempt_key"] = key
                if c["status"] != "blocked":
                    c["status"] = "blocked" if failure.code == "PLAN_STALLED" else "failed"
                c["last_failure"] = failure.as_dict()["error"]
                state.setdefault("plan_failures", {})[key] = c["last_failure"]
                atomic_json(self.file, state)
                if failure.code == "PLAN_STALLED":
                    raise pl.stalled(plan, str(failure)) from failure
                raise failure
            del failures[key]
            if previous_failure:
                c["last_failure"] = previous_failure
            else:
                del c["last_failure"]
            c["status"] = "proposed"
            ident = patch["operation_id"]
            c["proposal_ids"].append(ident)
            state.setdefault("plan_candidates", {})[ident] = dict(
                plan_id=plan["id"],
                connection_id=c["id"],
                authorization_id=authorization_id,
                digest=digest(patch),
                task=task,
                victims=victims,
                attempt_key=key,
            )
            atomic_json(self.file, state)
            return dict(ok=True, candidate=patch, checks=report, applied=False)

    def repair_propose(self, plan_id, connection_id, authorization_id, task, object_ids=None):
        return self._plan_proposal(
            task, plan_id, connection_id, authorization_id, {}, repairing=True, object_ids=object_ids
        )

    def _plan_applied(self, state, patch, receipt):
        rec = state.get("plan_candidates", {}).get(patch["operation_id"])
        if not rec:
            return
        plan = pl.plan_for(state, rec["plan_id"])
        c = pl.by_id(plan["connections"], rec["connection_id"])
        for other in rec["victims"]:
            edge = [c["id"], other]
            if edge not in plan["ripped_by"]:
                plan["ripped_by"].append(edge)
        owners = state.setdefault("plan_owners", {}).setdefault(plan["id"], {})
        for d in patch["deletions"]:
            owners.pop(d["id"], None)
        for obj in patch["add_tracks"] + patch["add_vias"]:
            owners[obj["id"]] = c["id"]
        for leg in patch.get("repair", {}).get("legs", [])[1:]:
            for neighbour in plan["connections"]:
                if {leg["source"], leg["target"]} == {neighbour["source"], neighbour["target"]}:
                    owners.update(dict.fromkeys(leg["object_ids"], neighbour["id"]))
        if receipt["operation_id"] not in c["receipt_ids"]:
            c["receipt_ids"].append(receipt["operation_id"])
        c["status"] = "applied"

    def plan_record(
        self,
        plan_id,
        connection_id,
        operation_id=None,
        attempt_key=None,
        skip_reason=None,
        capture=None,
        verification_id=None,
    ):
        with exclusive(self.root):
            state = self._state()
            board = state["board"]
            plan = pl.plan_for(state, plan_id)
            c = pl.by_id(plan["connections"], connection_id)
            require(
                sum(x is not None for x in (operation_id, attempt_key, skip_reason)) == 1,
                "INVALID_SCHEMA",
                "Choose one evidence reference",
            )
            require(
                (capture is None and verification_id is None) or (operation_id and capture is not None),
                "INVALID_SCHEMA",
                "Native evidence needs a patch operation and a capture",
            )
            if skip_reason is not None:
                require(
                    c["status"] not in {"applied", "verified"},
                    "OUT_OF_SCOPE",
                    "Cannot skip an applied connection",
                )
                c.update(status="skipped", skip_reason=skip_reason)
            elif attempt_key:
                require(
                    attempt_key in c["attempts"] and attempt_key in state.get("plan_failures", {}),
                    "NOT_FOUND",
                    "Failure was not recorded for this connection",
                )
            else:
                rec = state.get("plan_candidates", {}).get(operation_id)
                require(
                    rec and rec["plan_id"] == plan_id and rec["connection_id"] == connection_id,
                    "NOT_FOUND",
                    "Operation does not belong to this connection",
                )
                if capture is not None:
                    self._record_native(state, c, rec, operation_id, capture, verification_id)
                elif operation_id in state["receipts"]:
                    receipt = validate_receipt(state["receipts"][operation_id])
                    require(
                        not board.get("backend") or board["backend"] == "fixture",
                        "NATIVE_CHECKS_REQUIRED",
                        "Import the A10 capture and journaled receipt",
                    )
                    require(
                        c["status"] in {"applied", "verified"}
                        and operation_id in c["receipt_ids"]
                        and receipt["payload_fingerprint"] == rec["digest"]
                        and operation_id == c["receipt_ids"][-1]
                        and {
                            r["name"]
                            for r in receipt["checks"]["checks"]
                            if r["status"] == "PASS" and r["source_revision"] == receipt["after_fingerprint"]
                        }
                        >= {"geometry", "target_connectivity", "existing_connectivity"},
                        "STALE_SNAPSHOT",
                        "Receipt no longer describes the board",
                    )
                    modeled = kernel_board(board, rec.get("task"))
                    require(
                        not collisions(modeled)
                        and tuple(sorted([c["source"], c["target"]])) in connected_pad_pairs(modeled),
                        "VERIFICATION_FAILED",
                        "Current geometry or target connectivity failed",
                    )
                    c["verification"] = check_report(
                        dict(geometry="PASS", target_connectivity="PASS", native_drc="NOT_RUN"), digest(board)
                    )
                    c["status"] = "verified"
            if c["status"] in pl.FINISHED:
                for r in list(plan["reservations"]):
                    if r["owner"] == c["id"]:
                        pl.release(board, plan, r["id"])
            atomic_json(self.file, state)
            return dict(ok=True, plan=plan)

    def _record_native(self, state, c, rec, operation_id, capture, verification_id):
        from .altium.journal import DocumentJournal
        from .altium.normalize import normalize_capture

        require(
            normalize_capture(capture["raw_geometry"]) == capture,
            "CAPTURE_INCONSISTENT",
            "Capture differs from raw evidence",
        )
        board = state["board"]
        require(
            board.get("native_setup") and capture["board"]["board_id"] == board["board_id"],
            "WRONG_BOARD",
            "Native evidence requires its normalized board",
        )
        journal = DocumentJournal(self.root, board["board_id"], resolve=lambda p: p)
        with journal.locked():
            events = journal.operations().get(operation_id, [])
            require(
                events and events[0]["action"] == "patch" and digest(events[0]["patch"]) == rec["digest"],
                "NATIVE_CHECKS_REQUIRED",
                "Missing matching Machine B patch journal",
            )
            require(
                c["status"] in {"proposed", "applied", "verified"} and c["proposal_ids"][-1] == operation_id,
                "OUT_OF_SCOPE",
                "Native proposal was superseded or blocked",
            )
            require(
                any(e["phase"] == "READBACK_VERIFIED" for e in events),
                "NATIVE_CHECKS_REQUIRED",
                "No journaled native readback",
            )

            def outcome(stream, ident):
                require(
                    stream and stream[-1]["phase"] == "OUTCOME",
                    "NATIVE_CHECKS_REQUIRED",
                    "Missing journal outcome",
                )
                result = stream[-1]["result"]
                receipt = validate_receipt(result["receipt"])
                require(
                    receipt["payload_fingerprint"] == stream[0]["payload"]
                    and receipt["operation_id"] == ident
                    and receipt["backend"] in ("native", "contract_fake")
                    and receipt["status"]
                    in ("ACCEPTED", "READBACK_VERIFIED", "NATIVE_CHECKED", "REOPEN_VERIFIED"),
                    "NATIVE_CHECKS_REQUIRED",
                    "Receipt does not establish a native edit",
                )
                return result, receipt

            result, receipt = outcome(events, operation_id)
            proof_stream = events
            proof = receipt
            if c["status"] == "verified" and verification_id is None:
                verification_id = rec.get("native_verification_id")
            if verification_id:
                proof_stream = journal.operations().get(verification_id, [])
                result, proof = outcome(proof_stream, verification_id)
                require(
                    proof_stream[0]["action"] == "verify"
                    and result["verification"].get("patch_operation_id") == operation_id,
                    "NATIVE_CHECKS_REQUIRED",
                    "Diagnostic verified a different patch",
                )
            require(
                proof.get("after_fingerprint") == capture["fingerprint"]
                and not any(
                    e["sequence"] > proof_stream[-1]["sequence"]
                    and e["phase"] in ("SENT", "RESTORE_REQUEST", "RESTORED", "REOPEN_VERIFIED")
                    for e in journal.events
                ),
                "NATIVE_CHECKS_REQUIRED",
                "Receipt no longer describes this capture",
            )
            require(
                digest(board) in (digest(events[0]["baseline"]["board"]), digest(capture["board"])),
                "STALE_SNAPSHOT",
                "Plan has advanced beyond this receipt",
            )
            if (
                c["status"] == "verified"
                and operation_id in c["receipt_ids"]
                and (verification_id is None or verification_id in c["receipt_ids"])
                and any(
                    row["name"] == "target_connectivity"
                    and row["status"] == "PASS"
                    and row["source_revision"].startswith(capture["fingerprint"] + ":")
                    for row in c["verification"]["checks"]
                )
            ):
                return
            self._plan_applied(state, events[0]["patch"], receipt)
            state["board"] = capture["board"]
            checks = proof.get("checks", {}).get("checks", [])
            passed = {
                r["name"]
                for r in checks
                if r["status"] == "PASS" and r["source_revision"].startswith(capture["fingerprint"] + ":")
            }
            if verification_id and verification_id not in c["receipt_ids"]:
                c["receipt_ids"].append(verification_id)
            if (
                proof["status"] in ("ACCEPTED", "NATIVE_CHECKED", "REOPEN_VERIFIED")
                and {"target_connectivity", "protected_geometry", "native_readback"} <= passed
                and not any(r["status"] == "FAIL" for r in checks)
            ):
                c["verification"] = proof["checks"]
                c["status"] = "verified"
                rec["native_verification_id"] = verification_id
                if c.get("last_failure", {}).get("code") == "NATIVE_CHECKS_REQUIRED":
                    del c["last_failure"]
            else:
                c["last_failure"] = dict(
                    code="NATIVE_CHECKS_REQUIRED",
                    message="A10 has not verified the connection",
                    details=dict(receipt_id=proof["operation_id"], checks=checks),
                )

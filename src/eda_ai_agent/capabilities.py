"""The command registry used by the service, CLI, MCP transports and Skill."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from . import __version__
from .contracts import schema, tool_schema
from .model import check_board_fields, check_bundle_fields, check_patch_fields, check_task_fields
from .native import native_args
from .routing import check_proposal_args
from .service import Service, check_decision_args
from .altium.native_executor import MachineBExecutor


@dataclass(frozen=True)
class Command:
    name: str
    family: str
    input_id: str
    output_id: str
    effect: str
    handler: Callable = Service.unavailable
    description: str = ""
    preconditions: tuple = ()
    state: str = "implemented"
    features: tuple = ()
    interfaces: tuple = ("cli", "service", "mcp")
    tool_alias: str = ""
    cli_aliases: tuple = ()
    output_field: str = ""
    native_host: bool = False
    check_args: Callable | None = None

    @property
    def read_only(self):
        return self.effect in ("read", "plan")

    @property
    def tool_name(self):
        return "eda_" + (self.tool_alias or self.name.replace(".", "_"))

    def cli_flag(self, field):
        return "--" + dict(self.cli_aliases).get(field, field.replace("_", "-"))

    def cli_usage(self):
        args = schema(self.input_id)
        parts = [self.name.replace(".", " ")]
        for key, spec in args["properties"].items():
            kind = "FILE" if "$ref" in spec or spec.get("type") in ("array", "object") else key.upper()
            flag = f"{self.cli_flag(key)} {kind}"
            parts.append(flag if key in args["required"] else f"[{flag}]")
        if self.output_field:
            parts.append("[--out FILE]")
        return " ".join(parts)

    def tool(self):
        return {
            "name": self.tool_name, "description": self.description, "inputSchema": tool_schema(self.input_id),
            "annotations": {"readOnlyHint": self.read_only, "destructiveHint": not self.read_only,
                            "openWorldHint": self.native_host},
        }


def reserved(name, family, inputs, outputs, effect, precondition, state="unsupported", features=()):
    return Command(name, family, inputs, outputs, effect, preconditions=(precondition,), state=state,
                   features=features, interfaces=())


COMMANDS = (
    Command("capabilities", "session", "empty.v1", "capabilities.v1", "read", Service.capabilities,
            "Inspect command availability, policy and validation status."),
    Command("init", "project", "init-args.v1", "initialized.v1", "fixture_write", Service.init,
            "Initialize the configured workspace with an inline fixture board.", ("new_workspace",),
            check_args=check_board_fields),
    Command("upgrade", "workflow", "legacy-input.v1", "upgrade-result.v1", "plan", Service.upgrade,
            "Upgrade a legacy document using its original board when needed.", ("original_v1_document",),
            cli_aliases=(("document", "input"),), output_field="document"),
    Command("snapshot", "pcb", "empty.v1", "snapshot-result.v1", "read", Service.snapshot,
            "Read the fixture board and its fingerprint.", ("fixture_workspace",), features=("snapshot",)),
    Command("decision", "workflow", "decision.v1", "decision-result.v1", "fixture_write", Service.decision,
            "Record a design decision.", ("fixture_workspace",), features=("decision_log",), tool_alias="decision_record",
            check_args=check_decision_args),
    Command("route.propose", "route", "propose-args.v1", "propose-result.v1", "fixture_write", Service.propose,
            "Generate a bounded local routing candidate.", ("supported_geometry", "supported_constraints"),
            "partial", ("local_astar", "local_dijkstra"), output_field="candidate", check_args=lambda task, plan_id=None, connection_id=None, authorization_id=None, **options: check_proposal_args(task, **options)),
    Command("plan.create", "workflow", "plan-create.v1", "plan-result.v1", "fixture_write", Service.plan_create,
            "Create a bounded connection plan."),
    Command("plan.status", "workflow", "plan-id.v1", "plan-result.v1", "read", Service.plan_status,
            "Read the durable plan."),
    Command("plan.next", "workflow", "plan-id.v1", "plan-next.v1", "read", Service.plan_next,
            "Select the next pending connection."),
    Command("plan.reserve", "workflow", "plan-reserve.v1", "plan-result.v1", "fixture_write", Service.plan_reserve,
            "Reserve copper space for a connection."),
    Command("plan.release", "workflow", "plan-release.v1", "plan-result.v1", "fixture_write", Service.plan_release,
            "Release a named reservation."),
    Command("plan.authorize", "workflow", "plan-authorize.v1", "plan-result.v1", "fixture_write", Service.plan_authorize,
            "Record an operator-granted neighbourhood and budgets."),
    Command("plan.record", "workflow", "plan-record.v1", "plan-result.v1", "fixture_write", Service.plan_record,
            "Link a proposal, receipt or failure to its connection."),
    Command("route.repair_propose", "route", "repair-args.v1", "propose-result.v1", "fixture_write", Service.repair_propose,
            "Propose and inspect a bounded repair for fixture execution. Native compound repair is deferred.",
            ("failed_connection", "current_operator_grant", "fixture_execution"), "partial", output_field="candidate",
            check_args=lambda task, **scope: check_task_fields(task)),
    Command("route.preview", "route", "patch-args.v1", "preview-result.v1", "plan", Service.preview,
            "Check a fixture patch before applying it.", ("current_board_and_rules",),
            features=("patch_preview",), tool_alias="patch_preview", check_args=check_patch_fields),
    Command("route.apply", "edit", "patch-args.v1", "receipt.v1", "fixture_write", Service.apply,
            "Apply a checked patch to the fixture and record a receipt.", ("current_board_and_rules", "authorized_edits"),
            "partial", ("patch_apply",), tool_alias="patch_apply", check_args=check_patch_fields),
    Command("verify", "check", "empty.v1", "verify-result.v1", "read", Service.verify,
            "Check modeled geometry and pad connectivity.", ("fixture_workspace", "supported_geometry"),
            "partial", ("verify_subset",)),
    Command("checkpoint.create", "project", "empty.v1", "checkpoint.v1", "fixture_write", Service.checkpoint,
            "Create a fixture checkpoint.", ("fixture_workspace",), features=("checkpoint",)),
    Command("checkpoint.restore", "project", "restore.v1", "initialized.v1", "fixture_write", Service.restore,
            "Restore a checkpoint against the current board fingerprint.", ("current_fingerprint", "checkpoint"),
            features=("restore",), cli_aliases=(("checkpoint_id", "id"), ("expected_fingerprint", "expect"))),
    Command("history", "workflow", "empty.v1", "history.v1", "read", Service.history,
            "Read fixture decision and mutation history.", ("fixture_workspace",)),
    Command("bundle.native_export", "workflow", "native-export.v1", "job-result.v1", "plan", Service.bundle_native_export,
            "Compile and register an offline Machine B job.", ("current_capture", "bounded_patch"), "partial", output_field="job",
            check_args=lambda patch, **args: check_patch_fields(patch)),
    Command("bundle.evidence_import", "workflow", "evidence-import.v1", "evidence-import-result.v1", "fixture_write", Service.bundle_evidence_import,
            "Verify returned evidence against the exported job and record checked results.", ("matching_export",), "partial"),
    Command("bundle.evidence_replay", "check", "evidence-replay.v1", "evidence-replay-result.v1", "read",
            Service.bundle_evidence_replay, "Replay qualification observations or evidence from an exported job."),
    Command("bundle.export", "workflow", "patch-args.v1", "bundle-result.v1", "plan", Service.bundle_export,
            "Prepare a fixture replay bundle.", ("verified_patch",), output_field="bundle", check_args=check_patch_fields),
    Command("bundle.run", "workflow", "bundle-args.v1", "receipt.v1", "fixture_write", Service.run_bundle,
            "Replay a verified bundle in the configured fixture workspace.", ("matching_runtime", "verified_bundle"),
            features=("replay_bundle",), cli_aliases=(("bundle", "file"),), check_args=check_bundle_fields),
    Command("native.session", "pcb", "empty.v1", "native-session-result.v1", "read", Service.native_session,
            "Inspect the pinned Altium session.", ("pinned_host", "expected_board"), "partial",
            output_field="session", native_host=True),
    Command("native.capture", "pcb", "empty.v1", "capture-result.v1", "read", Service.native_capture,
            "Read the configured PCB as board.v2 with native rules, coverage and fingerprints.", ("pinned_host", "expected_board"), "partial",
            output_field="capture", native_host=True),
    Command("native.preview", "route", "waypoint-args.v1", "native-preview.v1", "plan", Service.native_preview,
            "Deprecated waypoint probe. Returns NATIVE_PROBE_DEPRECATED on a configured host.", ("pinned_host", "current_capture"), "partial",
            native_host=True, check_args=native_args),
    Command("native.apply", "edit", "waypoint-args.v1", "native-probe-receipt.v1", "native_write",
            description="Gated native write. Requires the Machine B executor.",
            preconditions=("pinned_host", "acknowledged_test_board", "current_capture"), state="planned"),
    Command("native.drc", "check", "native-ack-op.v1", "native-edit-result.v1", "native_write",
            MachineBExecutor.native_drc, "Archive a batch DRC report and check required rules.",
            ("document_journal",), "partial", native_host=True),
    Command("native.verify", "check", "native-verify.v1", "native-edit-result.v1", "native_write",
            MachineBExecutor.native_verify, "Verify the current board against a journaled patch.",
            ("document_journal", "verified_patch_readback"), "partial", native_host=True),
    Command("edit.native_compile", "edit", "native-edit-args.v1", "native-plan-result.v1", "plan", Service.native_compile,
            "Compile scoped copper edits against a supplied native capture.", ("current_capture",), "partial",
            output_field="plan", check_args=lambda patch,capture: check_patch_fields(patch)),
    Command("edit.native_patch", "edit", "native-edit-args.v1", "native-edit-result.v1", "native_write",
            MachineBExecutor.native_patch, "Apply a guarded patch through the Machine B executor.",
            ("qualified_native_adapter", "current_capture"), "partial", features=("native_patch_transaction",), native_host=True),
    Command("native.reconcile", "project", "native-op.v1", "native-edit-result.v1", "native_write",
            MachineBExecutor.native_reconcile, "Compare the observed board to the journaled patch.", ("document_journal",), "partial", native_host=True),
    Command("native.restore", "project", "native-ack-op.v1", "native-edit-result.v1", "native_write",
            MachineBExecutor.native_restore, "Restore a verified native checkpoint.", ("document_journal",), "partial", native_host=True),
    Command("native.resolve", "project", "native-resolve.v1", "native-edit-result.v1", "native_write",
            MachineBExecutor.native_resolve, "Record an operator resolution for the outstanding operation.", ("document_journal",), "partial", native_host=True),
    Command("native.save", "project", "native-ack-op.v1", "native-edit-result.v1", "native_write",
            MachineBExecutor.native_save, "Save the bound board and verify disk evidence.", ("document_journal",), "partial", native_host=True),
    Command("native.reopen", "project", "native-ack-op.v1", "native-edit-result.v1", "native_write",
            MachineBExecutor.native_reopen, "Reopen the saved board and verify a fresh capture.", ("document_journal",), "partial", native_host=True),
    reserved("route.autoroute", "route", "route-request.v1", "patch.v2", "native_write", "outside_agent_only", features=("whole_board_autoroute",)),
    reserved("pcb.normalize", "pcb", "native-capture.v1", "board.v2", "read", "pinned_host", "planned", ("standalone_native_capture_import",)),
    reserved("route.shove", "route", "task.v2", "patch.v2", "plan", "qualified_solver", features=("push_and_shove",)),
    reserved("route.diff_pair", "route", "task.v2", "patch.v2", "plan", "qualified_solver", features=("differential_pair",)),
    reserved("route.length_tune", "route", "task.v2", "patch.v2", "plan", "qualified_solver", features=("length_tuning",)),
    reserved("check.polygon_connectivity", "check", "board.v2", "check-report.v1", "read", "qualified_geometry", features=("polygon_connectivity",)),
    reserved("place.move", "place", "placement.v1", "receipt.v1", "native_write", "qualified_placement"),
    reserved("schematic.edit", "schematic", "schematic-edit.v1", "receipt.v1", "native_write", "qualified_schematic", features=("schematic_mutations",)),
    reserved("library.edit", "library", "library-edit.v1", "receipt.v1", "native_write", "qualified_library", features=("library_mutations",)),
    reserved("copper.pours", "copper", "pour-edit.v1", "receipt.v1", "native_write", "qualified_pours"),
    reserved("export.manufacturing", "export", "export-request.v1", "export-result.v1", "plan", "qualified_export", features=("manufacturing_export",)),
    reserved("relay.submit", "relay", "bundle.v1", "receipt.v1", "native_write", "authenticated_relay"),
)


def visible(interface):
    return [c for c in COMMANDS if interface in c.interfaces]


def registry():
    commands, supported = [], []
    unavailable_features = ["route.alternatives", "native_compound_repair"]
    for c in COMMANDS:
        row = {
            "name": c.name, "family": c.family, "input_schema": "eda-ai-agent." + c.input_id,
            "output_schema": "eda-ai-agent." + c.output_id, "effect_class": c.effect, "read_only": c.read_only,
            "preconditions": list(c.preconditions), "implementation_state": c.state,
            "interfaces": list(c.interfaces), "native_validation_state": "NOT_RUN",
        }
        if "mcp" in c.interfaces:
            row["mcp_tool"] = c.tool_name
        commands.append(row)
        if c.state in ("planned", "unsupported") or c.effect == "native_write":
            unavailable_features.extend(c.features or [c.name])
        elif not c.native_host:
            supported.extend(c.features or [c.name])
    return {"ok": True, "project": "eda-ai-agent", "editor": "Altium-only", "version": __version__, "backend": "fixture",
            "policy": "agent_only", "native_altium_validated": False, "commands": commands,
            "supported": supported, "not_supported": unavailable_features}

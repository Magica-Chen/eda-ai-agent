"""Command registry shared by CLI and MCP discovery."""
from . import __version__

CLI = ("cli",)
SERVICE_CLI = ("cli", "service")
MCP_SERVICE_CLI = ("cli", "service", "mcp")

# Schema IDs identify the command payload/result or the domain contract it carries.
# Preconditions describe the operation even where that operation is deferred.
COMMANDS = (
    ("capabilities","session","empty.v1","capabilities.v1","read",(),"implemented",(),MCP_SERVICE_CLI),
    ("init","project","board.v2","initialized.v1","fixture_write",("new_workspace",),"implemented",(),SERVICE_CLI),
    ("upgrade","workflow","legacy-input.v1","upgraded-document.v1","plan",("original_v1_document",),"implemented",(),CLI),
    ("snapshot","pcb","empty.v1","board.v2","read",("fixture_workspace",),"implemented",('snapshot',),MCP_SERVICE_CLI),
    ("decision","workflow","decision.v1","event.v1","fixture_write",("fixture_workspace",),"implemented",('decision_log',),MCP_SERVICE_CLI),
    ("route.propose","route","task.v2","patch.v2","plan",("supported_geometry","supported_constraints"),"partial",('local_astar', 'local_dijkstra'),MCP_SERVICE_CLI),
    ("route.preview","route","patch.v2","check-report.v1","plan",("current_board_and_rules",),"implemented",('patch_preview',),MCP_SERVICE_CLI),
    ("route.apply","edit","patch.v2","receipt.v1","fixture_write",("current_board_and_rules","authorized_edits"),"partial",('patch_apply',),MCP_SERVICE_CLI),
    ("verify","check","empty.v1","check-report.v1","read",("fixture_workspace","supported_geometry"),"partial",('verify_subset',),MCP_SERVICE_CLI),
    ("checkpoint.create","project","empty.v1","checkpoint.v1","fixture_write",("fixture_workspace",),"implemented",('checkpoint',),MCP_SERVICE_CLI),
    ("checkpoint.restore","project","restore.v1","initialized.v1","fixture_write",("current_fingerprint","checkpoint"),"implemented",('restore',),MCP_SERVICE_CLI),
    ("history","workflow","empty.v1","history.v1","read",("fixture_workspace",),"implemented",(),MCP_SERVICE_CLI),
    ("bundle.export","workflow","patch.v2","bundle.v1","plan",("verified_patch",),"implemented",(),SERVICE_CLI),
    ("bundle.run","workflow","bundle.v1","receipt.v1","fixture_write",("matching_runtime","verified_bundle"),"implemented",('replay_bundle',),SERVICE_CLI),
    ("native.capture","pcb","capture-request.v1","native-capture.v1","read",("pinned_host","expected_board"),"partial",(),CLI),
    ("native.preview","route","native-waypoints.v1","native-preview.v1","plan",("pinned_host","current_capture"),"partial",(),CLI),
    ("native.apply","edit","native-waypoints.v1","native-probe-receipt.v1","native_write",("pinned_host","acknowledged_test_board","current_capture"),"partial",(),CLI),
    ("native.drc","check","drc-request.v1","check-report.v1","native_write",("qualified_native_adapter",),"planned",(),()),
    ("route.autoroute","route","route-request.v1","patch.v2","native_write",("outside_agent_only",),"unsupported",('whole_board_autoroute',),()),
    ("pcb.normalize","pcb","native-capture.v1","board.v2","read",("pinned_host",),"planned",("native_snapshot_normalization",),()),
    ("edit.native_patch","edit","patch.v2","receipt.v1","native_write",("qualified_native_adapter",),"planned",("native_patch_transaction",),()),
    ("route.shove","route","task.v2","patch.v2","plan",("qualified_solver",),"unsupported",("push_and_shove",),()),
    ("route.diff_pair","route","task.v2","patch.v2","plan",("qualified_solver",),"unsupported",("differential_pair",),()),
    ("route.length_tune","route","task.v2","patch.v2","plan",("qualified_solver",),"unsupported",("length_tuning",),()),
    ("check.polygon_connectivity","check","board.v2","check-report.v1","read",("qualified_geometry",),"unsupported",("polygon_connectivity",),()),
    ("place.move","place","placement.v1","receipt.v1","native_write",("qualified_placement",),"unsupported",(),()),
    ("schematic.edit","schematic","schematic-edit.v1","receipt.v1","native_write",("qualified_schematic",),"unsupported",('schematic_mutations',),()),
    ("library.edit","library","library-edit.v1","receipt.v1","native_write",("qualified_library",),"unsupported",('library_mutations',),()),
    ("copper.pours","copper","pour-edit.v1","receipt.v1","native_write",("qualified_pours",),"unsupported",(),()),
    ("export.manufacturing","export","export-request.v1","export-result.v1","plan",("qualified_export",),"unsupported",('manufacturing_export',),()),
    ("relay.submit","relay","bundle.v1","receipt.v1","native_write",("authenticated_relay",),"unsupported",(),()),
)


def registry():
    commands = []
    supported, unavailable = [], []
    for name, family, inputs, outputs, effect, preconditions, state, features, interfaces in COMMANDS:
        commands.append({
            "name": name, "family": family, "input_schema": "eda-ai-agent." + inputs,
            "output_schema": "eda-ai-agent." + outputs, "effect_class": effect,
            "preconditions": list(preconditions), "implementation_state": state,
            "interfaces": list(interfaces),
            "native_validation_state": "NOT_RUN",
        })
        if "service" in interfaces:
            supported.extend(features or [name])
        elif not interfaces:
            unavailable.extend(features or [name])
    return {"project": "eda-ai-agent", "version": __version__, "backend": "fixture",
            "policy": "agent_only", "native_altium_validated": False,
            "commands": commands, "supported": supported, "not_supported": unavailable}

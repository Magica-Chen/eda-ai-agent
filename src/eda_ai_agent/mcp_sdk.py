"""Optional official MCP Python SDK v2 adapter.

Not exercised in the supplied environment (SDK is not installed). The default
legacy stdio adapter has independent subprocess tests. Qualify this adapter with
the installed client/SDK pair before making it the release default.
"""
from __future__ import annotations
from .errors import EdaError


def serve(service):
    try:
        from mcp.server import MCPServer
    except ImportError as exc:
        raise EdaError("DEPENDENCY_MISSING", 'Install the optional extra: pip install ".[mcp-sdk]"') from exc
    server = MCPServer("eda-ai-agent")

    @server.tool()
    def eda_capabilities() -> dict:
        """List supported operations and validation status."""
        return service.capabilities()

    @server.tool()
    def eda_snapshot() -> dict:
        """Read current fixture state, never an implicit live Altium snapshot."""
        return service.snapshot()

    @server.tool()
    def eda_decision_record(summary: str, task_id: str = "") -> dict:
        """Record an externally useful design decision summary."""
        return service.decision(summary, task_id)

    @server.tool()
    def eda_route_propose(task: dict, algorithm: str = "astar", max_expansions: int = 50000) -> dict:
        """Generate a candidate for one connection; do not apply it."""
        return service.propose(task, algorithm, max_expansions)

    @server.tool()
    def eda_patch_preview(patch: dict) -> dict:
        """Check a scoped candidate patch."""
        return service.preview(patch)

    @server.tool()
    def eda_patch_apply(patch: dict) -> dict:
        """Apply an idempotent fixture patch; not a native Altium transaction."""
        return service.apply(patch)

    @server.tool()
    def eda_verify() -> dict:
        """Return supported geometry checks and explicit unverified checks."""
        return service.verify()

    @server.tool()
    def eda_checkpoint_create() -> dict:
        """Create a fixture checkpoint."""
        return service.checkpoint()

    @server.tool()
    def eda_checkpoint_restore(checkpoint_id: str, expected_fingerprint: str) -> dict:
        """Restore a fixture checkpoint after checking its precondition."""
        return service.restore(checkpoint_id, expected_fingerprint)

    @server.tool()
    def eda_history() -> dict:
        """Read operation receipts and public decisions."""
        return service.history()

    server.run(transport="stdio")

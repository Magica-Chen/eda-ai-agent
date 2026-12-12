# eda-ai-agent

eda-ai-agent is an Altium-only tool. It gives a host AI a CLI, a Skill and MCP tools for routing individual PCB connections. The host chooses a connection, layers, corridor and mutation budget. The runtime searches for a local route, checks its geometry and records the result of each bounded edit.

**Release 0.2.0a1.** Machine A runs the fixture and contract-fake workflows. Machine B runs the native executor with the Python bridge and DelphiScript project included in this release. Live Altium qualification and interactive Claude Code/Codex sessions are **NOT_RUN**. A fake qualification campaign reports simulated passing checks as `UNKNOWN` and release acceptance as `BLOCKED`. The validation report records the actual OS, SDK, test count and clean wheel installation. [Capability matrix](docs/CAPABILITY_MATRIX.md) · [Validation report](docs/machine-a-validation.json) · [Artifact hashes](ARTIFACT_MANIFEST.json)

## Quick start on Machine A

Use Python 3.11 or newer. Run the commands below from the checkout or extracted sdist with the published wheel in `dist/`. If you have only the source, use `python -m pip install .` for the installation step.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --no-index --no-deps dist/eda_ai_agent-0.2.0a1-py3-none-any.whl
eda-ai-agent --version
eda-ai-agent capabilities
```

The following commands connect the two SIGNAL pads on the supplied synthetic board. The workspace stores the edit and its checkpoint. Check `unconnected_pad_pairs`, `violations` and the individual verification statuses in the final response.

```bash
eda-ai-agent --workspace work/demo init --board examples/board.json
eda-ai-agent --workspace work/demo route propose --task examples/task.json --out work/patch.json
eda-ai-agent --workspace work/demo route preview --patch work/patch.json
eda-ai-agent --workspace work/demo route apply --patch work/patch.json
eda-ai-agent --workspace work/demo verify
```

A successful fixture apply returns `APPLIED_UNVERIFIED`. The check report identifies the modeled geometry and connectivity results. Altium DRC is `NOT_RUN`. [Operator guide and CLI reference](docs/OPERATOR_GUIDE.md)

## Connect a host agent

Keep the release source or sdist alongside the wheel for the Skill, examples and operator scripts. Set the MCP command to the installed executable in the environment you want the host to use. Replace the workspace placeholder with the absolute path to your planning workspace.

| Host | Skill discovery | Stdio server configuration |
|---|---|---|
| Claude Code | Copy `skills/eda-ai-agent/` to `.claude/skills/eda-ai-agent/` in the host project. | Merge the example's `mcpServers` entry into the project's `.mcp.json`. [Example](config/mcp.example.json) · [MCP documentation](https://code.claude.com/docs/en/mcp) · [Skill locations](https://code.claude.com/docs/en/skills) |
| Codex | Copy the Skill to `.agents/skills/eda-ai-agent/` in the host project. | Merge the example table into `~/.codex/config.toml`. [Example](config/codex-mcp.example.toml) · [MCP documentation](https://developers.openai.com/codex/mcp/) · [Skill locations](https://developers.openai.com/codex/skills/) |

Start a new host session and ask it to call `eda_capabilities` and `eda_snapshot` before proposing an edit. The built-in `mcp` transport uses stdio and protocol 2025-11-25. For the official SDK v2 transport, install `python -m pip install ".[mcp-sdk]"` from source and change the last argument to `mcp-sdk`. [Skill workflow](skills/eda-ai-agent/SKILL.md)

## Transfer a job to Machine B

On A, export the scoped patch with `bundle native_export`. On B, the operator runs the Machine B module’s `job run` command with the canonical disposable board path and persistent state directory. Return the evidence to the issuing A workspace for replay or import. Use an operator-local HMAC key when authenticated transfer is required. [Offline exchange](docs/JOB_BUNDLES.md)

Start with the Machine B handover for the transfer checklist, hash verification and the gate before the first write. The campaign procedure gives the offline install commands, case inputs and acceptance criteria. [Machine B handover](docs/MACHINE_B_HANDOVER.md) · [Machine B qualification procedure](docs/MACHINE_B_VALIDATION.md)

## Build and verify the release

From the source checkout, install the build and test tools. Include the SDK extra for the full SDK gate.

On a release checkout, run `python scripts/release_manifest.py --check-source` to verify the saved source hashes before generating new build evidence.

```bash
python -m pip install "setuptools>=77" wheel ".[test,mcp-sdk]"
python scripts/validate_machine_a.py --require-sdk
python scripts/release_manifest.py
python scripts/release_manifest.py --check
```

To build and run just the clean-install smoke, use `python scripts/build_release.py`. It writes the sdist and universal wheel to `dist/` and the result to `docs/wheel-smoke.json`. The manifest pins their SHA-256 hashes, source files, schema versions and bridge provenance. CI publishes the archives and their matching reports together. [Release smoke](docs/wheel-smoke.json) · [Dependency inventory](THIRD_PARTY_NOTICES.md) · [License](LICENSE)

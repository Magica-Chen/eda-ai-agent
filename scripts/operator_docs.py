"""Refresh the command tables and refusal-code index from the running package."""

import argparse
import ast
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from eda_ai_agent import cli, machine_b
from eda_ai_agent.capabilities import COMMANDS, visible


def options(parser):
    result = []
    for arg in parser._actions:
        if (
            isinstance(arg, (argparse._SubParsersAction, argparse._HelpAction))
            or arg.help == argparse.SUPPRESS
        ):
            continue
        if not arg.option_strings:
            result.append(arg.dest.upper())
            continue
        value = arg.option_strings[0]
        if arg.nargs != 0:
            value += " " + (arg.metavar or arg.dest.upper())
        result.append(value if arg.required else "[" + value + "]")
    return " ".join(result)


def leaves(parser):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for child in action.choices.values():
                yield from leaves(child)
            return
    yield parser


def refusal_index():
    codes = {}
    for source in sorted((ROOT / "src/eda_ai_agent").rglob("*.py")):

        def record(expr, message=None):
            values = [expr.body, expr.orelse] if isinstance(expr, ast.IfExp) else [expr]
            for value in values:
                code = getattr(value, "value", None)
                if isinstance(code, str) and re.fullmatch("[A-Z][A-Z0-9_]+", code):
                    description = getattr(message, "value", None)
                    if isinstance(description, str) or code not in codes:
                        codes[code] = (description if isinstance(description, str) else "", source)

        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                index = {"require": 1, "EdaError": 0, "top_fields": 2}.get(getattr(node.func, "id", None))
                if index is not None and len(node.args) > index:
                    record(node.args[index], next(iter(node.args[index + 1 :]), None))
                keywords = {kw.arg: kw.value for kw in node.keywords}
                if "code" in keywords:
                    record(keywords["code"], keywords.get("message"))
            elif isinstance(node, ast.Dict):
                fields = {
                    key.value: val
                    for key, val in zip(node.keys, node.values)
                    if isinstance(key, ast.Constant)
                }
                if "code" in fields:
                    record(fields["code"], fields.get("message"))
            elif isinstance(node, ast.Assign) and any(
                getattr(t, "id", "") == "mapped" for t in node.targets
            ):
                record(node.value)
    return ["| Code | Example diagnostic | Source |", "|---|---|---|"] + [
        f"| `{code}` | {message.replace('|', '/')} | [{source.stem}](../{source.relative_to(ROOT).as_posix()}) |"
        for code, (message, source) in sorted(codes.items())
    ]


def command_reference():
    lines = [
        "### Machine A",
        "",
        f"Global options are `{options(cli.parser())}`.",
        "",
        "| CLI command | MCP tool |",
        "|---|---|",
    ]
    lines.extend(f"| `{c.cli_usage()}` | `{c.tool_name}` |" for c in visible("cli"))
    lines += [
        "",
        "Start a stdio server with `mcp` or `mcp-sdk` after the global options.",
        "Each command also accepts an inline argument object through `--args`.",
        "",
        "### Machine B",
        "",
        f"Global options are `{options(machine_b.parser())}`.",
        "",
        "Run `python -m eda_ai_agent.machine_b` followed by the relevant command and flags.",
        "",
    ]
    for leaf in leaves(machine_b.parser()):
        subcommand = leaf.prog.removeprefix("python -m eda_ai_agent.machine_b ")
        lines.append(f"- `{subcommand} {options(leaf)}`")
    return lines + [
        "",
        "### Refusal-code index",
        "",
        "The index lists locally generated codes. A code can have several diagnostics. "
        "Native error envelopes also preserve the upstream cause.",
        "",
        *refusal_index(),
    ]


def capability_rows():
    lines = ["| Command | Implementation | Tested on A | Native Altium |", "|---|---|---|---|"]
    for c in COMMANDS:
        tested = "Registry discovery"
        if c.state in ("implemented", "partial"):
            tested = "Offline contract"
        if c.name in ("native.preview", "native.apply"):
            tested = "Refusal"
        lines.append(f"| `{c.name}` | {c.state} | {tested} | NOT_RUN |")
    return lines


def rendered(path, lines):
    before, marker, rest = path.read_text(encoding="utf-8").partition("<!-- generated -->")
    _, end, after = rest.partition("<!-- end generated -->")
    if not marker or not end:
        raise ValueError(f"Missing generated region in {path.name}")
    return before + marker + "\n\n" + "\n".join(lines) + "\n\n" + end + after


if __name__ == "__main__":
    for name, rows in (("OPERATOR_GUIDE", command_reference()), ("CAPABILITY_MATRIX", capability_rows())):
        path = ROOT / "docs" / (name + ".md")
        path.write_text(rendered(path, rows), encoding="utf-8")

"""Parse operator examples with the published CLI parsers, without running a command."""

from pathlib import Path
import re
import shlex

import pytest

from eda_ai_agent import cli, machine_b
from eda_ai_agent.errors import EdaError


ROOT = Path(__file__).resolve().parents[1]
SOURCES = (
    "README.md", "docs/OPERATOR_GUIDE.md", "docs/MACHINE_B_VALIDATION.md",
    "docs/MACHINE_B_HANDOVER.md", "docs/JOB_BUNDLES.md", "scripts/validate_machine_b.ps1",
)


def examples(source, powershell=False):
    blocks = [source] if powershell else re.split(r"(?m)^\s*(?:```|~~~)[^\n]*$", source)
    for index, block in enumerate(blocks):
        if powershell or index % 2:
            # Join shell continuations only inside code, after removing Markdown fences.
            yield from re.sub(r"[\\`][ \t]*\r?\n[ \t]*", " ", block).splitlines()
        else:
            yield from re.findall(r"`([^`]+)`", block)


def invocations(example):
    if "eda-ai-agent" not in example and "eda_ai_agent" not in example:
        return
    lexer = shlex.shlex(example, posix=True, punctuation_chars=";&|<>")
    lexer.whitespace_split = True
    lexer.escape = ""  # Preserve Windows path separators.
    tokens = list(lexer)
    start = 0
    for index, token in enumerate(tokens + [";"]):
        if token not in {";", "&", "&&", "|", "||", ">", ">>", "<"}:
            continue
        parts = tokens[start:index]
        start = index + 1
        if not parts:
            continue
        program = parts[0].replace("\\", "/").split("/")[-1].lower()
        if program in {"eda-ai-agent", "eda-ai-agent.exe"}:
            yield cli.parser, parts[1:]
        elif parts[1:2] == ["-m"] and len(parts) >= 3:
            if parts[2] == "eda_ai_agent.machine_b":
                yield machine_b.parser, parts[3:]
            elif parts[2] == "eda_ai_agent":
                yield cli.parser, parts[3:]


@pytest.mark.parametrize("filename", SOURCES)
def test_operator_commands_parse(filename):
    source = (ROOT / filename).read_text(encoding="utf-8")
    commands = [(parser, args) for example in examples(source, filename.endswith(".ps1"))
                for parser, args in invocations(example)]
    assert commands, f"No operator command examples found in {filename}"
    for parser, args in commands:
        try:
            parser().parse_args(args)
        except SystemExit as exc:
            assert exc.code == 0, (filename, args)  # --help and --version exit during parsing.
        except EdaError as exc:
            pytest.fail(f"{filename}: {args}: {exc.message}")


def test_command_extractor_handles_both_shells_and_inline_examples():
    source = (
        "Try `eda-ai-agent capabilities`.\n"
        "```sh\neda-ai-agent route propose \\\n --task 'two words.json'\n```\n"
        "```powershell\n& $python -m eda_ai_agent.machine_b qualify `\n"
        " --board 'C:\\Test boards\\a.PcbDoc' | Out-File result.json\n```"
    )
    assert [(p, args) for line in examples(source) for p, args in invocations(line)] == [
        (cli.parser, ["capabilities"]),
        (cli.parser, ["route", "propose", "--task", "two words.json"]),
        (machine_b.parser, ["qualify", "--board", r"C:\Test boards\a.PcbDoc"]),
    ]

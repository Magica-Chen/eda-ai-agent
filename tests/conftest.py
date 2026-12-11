import json
import sys
from functools import cache
from pathlib import Path
import pytest
from eda_ai_agent.service import Service

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def board():
    return json.loads((ROOT / "examples/board.json").read_text())


@pytest.fixture
def task():
    return json.loads((ROOT / "examples/task.json").read_text())


@pytest.fixture
def service(tmp_path, board):
    s = Service(tmp_path / "workspace")
    s.init(board)
    return s


@cache
def matrix_entries():
    from collections import defaultdict
    from eda_ai_agent.capabilities import COMMANDS

    scripts = str(ROOT / "scripts")
    sys.path.insert(0, scripts)
    try:
        from test_matrix import matrix
    finally:
        sys.path.remove(scripts)
    entries = defaultdict(set)
    for command, (_, selectors) in matrix().items():
        for column, selector in enumerate(selectors):
            if not selector.startswith("N/A"):
                entries[selector].add((command, column))
    handlers = {c.handler.__code__: c.name for c in COMMANDS if c.state in ("implemented", "partial")}
    return entries, handlers


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    """Trace the test body, excluding fixture setup, for each published selector."""
    entries, handlers = matrix_entries()
    node = item.nodeid
    expected = entries.get(node, set()) | entries.get(node.partition("[")[0], set())
    if not expected:
        yield
        return
    seen = set()
    previous = sys.getprofile()

    def observe(frame, event, arg):
        if previous is not None:
            previous(frame, event, arg)
        if event == "call":
            if frame.f_code in handlers:
                seen.update((handlers[frame.f_code], column) for column in range(3))
            elif frame.f_code is Service.execute.__code__:
                # Input validation and Machine A policy can refuse before invoking the handler.
                seen.add((frame.f_locals["command"].name, 1))
            if expected <= seen:
                sys.setprofile(previous)

    sys.setprofile(observe)
    try:
        outcome = yield
    finally:
        sys.setprofile(previous)
    if outcome.excinfo is None and expected - seen:
        outcome.force_exception(
            AssertionError(f"{node} never entered matrix commands {sorted(expected - seen)}")
        )

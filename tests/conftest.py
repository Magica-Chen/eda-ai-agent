import json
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

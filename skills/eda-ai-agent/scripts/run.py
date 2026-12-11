#!/usr/bin/env python3
"""Run the separately installed runtime using this Python interpreter."""
import importlib.util
import subprocess
import sys

if importlib.util.find_spec("eda_ai_agent") is None:
    print("Install the eda-ai-agent Python project in this environment first.", file=sys.stderr)
    raise SystemExit(2)
raise SystemExit(subprocess.run([sys.executable, "-m", "eda_ai_agent", *sys.argv[1:]], shell=False).returncode)

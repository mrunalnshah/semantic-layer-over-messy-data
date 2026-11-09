"""Runs promptfoo with this project's Python, the same way on every OS.

promptfoo is a Node tool that starts Python to run our provider and scorer. Started by
hand, it goes wrong in two ways: it can pick a Python that lacks our packages, and on
Windows `uv run npx` can't start npx at all (npx is a .cmd script there, not a program).
This file handles both, so there is one command everywhere. Run from the project root:
    uv run python eval/run_promptfoo.py eval    # score every question
    uv run python eval/run_promptfoo.py view    # browse the results (Ctrl+C stops it)
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

CONFIG = Path(__file__).with_name("promptfooconfig.yaml")


def run_promptfoo(args: list[str]) -> int:
    """Runs `promptfoo <args>` through npx and returns its exit code.

    For `eval`, adds our config and --no-cache, because a cached output would hide code
    changes. Exits with a message if Node.js isn't installed.
    """
    npx = shutil.which("npx")  # unlike uv, this also finds npx.cmd on Windows
    if npx is None:
        sys.exit("npx not found: install Node.js 20+ from https://nodejs.org, then open a new terminal.")
    if args[:1] == ["eval"]:
        args = [*args, "-c", str(CONFIG), "--no-cache"]
    env = {**os.environ, "PROMPTFOO_PYTHON": sys.executable}  # this venv, which has our packages
    try:
        # --yes skips npx's install prompt, which would otherwise hang CI.
        return subprocess.call([npx, "--yes", "promptfoo@latest", *args], env=env)
    except KeyboardInterrupt:  # Ctrl+C is how `view` normally stops; no traceback for that
        return 130


if __name__ == "__main__":
    sys.exit(run_promptfoo(sys.argv[1:]))
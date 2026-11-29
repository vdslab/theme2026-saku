#!/bin/sh
set -eu

cd "$(git rev-parse --show-toplevel)"
project_python=./theme2026-saku/bin/python

git diff --check
git diff --cached --check

"$project_python" - <<'PY'
import importlib.util
import os
import subprocess
import sys

staged = subprocess.check_output(
    ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"]
)
files = [
    os.fsdecode(path)
    for path in staged.split(b"\0")
    if path.endswith(b".py")
]
ruff_available = importlib.util.find_spec("ruff") is not None
for path in files:
    source = subprocess.check_output(["git", "show", f":{path}"])
    compile(source, path, "exec")
    if ruff_available:
        subprocess.run(
            [
                sys.executable, "-m", "ruff", "check",
                "--select", "E9,F63,F7,F82", "--stdin-filename", path, "-",
            ],
            input=source,
            check=True,
        )
if files:
    print(f"Python syntax check passed for {len(files)} staged file(s).", flush=True)
    if not ruff_available:
        print("Ruff is not installed in the project environment; skipping lint.", flush=True)
else:
    print("No staged Python files to check.", flush=True)
PY

export PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg PYTHONPATH=src
export MPLCONFIGDIR="${MPLCONFIGDIR:-/private/tmp/torus-layout-mpl}"
exec "$project_python" -m pytest src experiments/tests -q -p no:cacheprovider

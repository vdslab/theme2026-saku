#!/usr/bin/env bash
set -euo pipefail

repo_root="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
cd "$repo_root"
project_python=./theme2026-saku/bin/python

if ! "$project_python" -c 'import ruff'; then
    printf '%s\n' 'Ruff を導入してください。 ./theme2026-saku/bin/python -m pip install ruff' >&2
    exit 1
fi

git ls-files -z -- '*.py' '*.pyi' |
    xargs -0 "$project_python" -m ruff format --target-version py313 "$@" --

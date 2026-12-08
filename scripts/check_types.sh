#!/usr/bin/env bash
set -euo pipefail

repo_root="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
cd "$repo_root"
project_python=./theme2026-saku/bin/python

if ! "$project_python" -c 'import pyright'; then
    printf '%s\n' 'Pyright を導入してください。 ./theme2026-saku/bin/python -m pip install pyright' >&2
    exit 1
fi

status=0
printf '%s\n' '全体の型検査 (basic)'
git ls-files -z -- '*.py' '*.pyi' |
    xargs -0 "$project_python" -m pyright --project pyrightconfig.json --pythonpath "$project_python" || status=1

printf '\n%s\n' 'トーラス実装の型検査 (strict)'
"$project_python" -m pyright --project src/torus_layout --pythonpath "$project_python" || status=1
exit "$status"

# レイヤー数探索の検証と再実行

数値・対応比較・未確認ケースの追試結果は [esaの実験記録](https://vdslab.esa.io/posts/9310) に集約した。
探索モデルは [定式化](torus_formulation.md)、最小性の前提は [正当性の証明](layer_count_search_correctness.md) を参照する。

## 保存済みの条件

| 出力 | 入力構成 |
| --- | --- |
| [初回](../output/torus_layer_search_20261126/) | 12・24・48・72・100頂点、DAG・random・SCC連結・WSの各5 seed |
| [20頂点刻み](../output/torus_layer_search_steps20_20261126/) | 20・40・60・80・100頂点、4系列の各5 seed |
| [閉路あり](../output/torus_layer_search_no_dag_20261126/) | 20・40・60・80・100頂点、random・SCC連結各5 seed、WS各10 seed |

入力を両方式と独立照合で共有する。小規模では全層数を列挙し、大きい入力では上限と直前層の独立求解で確認する。
時間切れの実行可能解と最適性証明は区別する。計測条件・求解ログは各保存先を参照する。

## 再実行

リポジトリルートから、未作成の出力先を指定する。

```sh
PYTHONPATH=src ./theme2026-saku/bin/python experiments/audit_layer_count_search.py --output output/torus_layer_search_rerun --time-limit 1
./theme2026-saku/bin/python experiments/summarize_layer_count_search.py output/torus_layer_search_rerun
```

[実行設定とソースハッシュ](../output/torus_layer_search_20261126/settings.json) · [求解ごとのステータス・解数・目的下界](../output/torus_layer_search_20261126/calls.jsonl) · [全入力の試行結果](../output/torus_layer_search_20261126/results.jsonl) · [対応差CSV](../output/torus_layer_search_20261126/paired.csv) · [サイズ・系列別の全表](../output/torus_layer_search_20261126/tables.md)

補足の100層求解を再現するコマンド。冒頭の設定から上限だけ10秒に変更する。

```sh
PYTHONPATH=src:experiments ./theme2026-saku/bin/python - <<'PY'
from unittest.mock import patch

from torus_layout.layering import minimize_wraps as model
from torus_layout.layering.lib.solver import use_local_license
from torus_study.inputs import generate

case = generate("watts_strogatz", 100, 2, 701)
original = model.optimize

def optimize(problem):
    problem.Params.TimeLimit = 10
    problem.Params.Threads = 1
    problem.Params.Seed = 0
    problem.Params.MIPGap = 0
    original(problem)
    print(problem.Status, problem.SolCount, problem.ObjBound, problem.Runtime)

with use_local_license(), patch.object(model, "optimize", optimize):
    result = model.solve_fixed_layers(list(case.graph.nodes), list(set(case.graph.edges)), 100)
    print(result.torus_count)
PY
```

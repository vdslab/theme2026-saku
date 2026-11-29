# Gurobi の使い方と実験時の扱い

依存が見つからないときは、リポジトリルートでプロジェクトの仮想環境を確認する。

```sh
./theme2026-saku/bin/python -c 'import gurobipy; print(gurobipy.__version__)'
./theme2026-saku/bin/python -m pip show gurobipy
```

import の成功とライセンスでの求解成功は別。通常の描画 CLI と `run_torus_study.py` はルートの `.env` にある WLS 設定を使う。ローカルライセンスを使う場合は `--local-license` を付ける。`run_torus_validation.py` はローカルが既定で、WLS を使う場合は `--wls` を付ける。Python API では `use_local_license()` を使って求解のスコープを明示する。接続失敗時の無言の切替は行わない。 [.env の読み込みと環境生成](../src/torus_layout/layering/lib/solver.py)

`.env` の値は読み上げ・コピー・共有・コミットしない。診断には使用したライセンス種別、エラーの種類、モデルの変数・制約数、実験の設定を記録する。ローカルライセンスのサイズ制限、WLS の接続・認可エラー、ソルバーの時間制限、外側の実行上限は区別する。小規模の求解まで確認する例は次のとおり。

```sh
MPLBACKEND=Agg PYTHONPATH=src ./theme2026-saku/bin/python -m torus_layout \
  --graph cyclic --nodes 8 --seed 42 --local-license --no-show \
  --output-dir output/gurobi_local_smoke
```

比較では、手法の性能を良く見せる目的で Gurobi のパラメータを調整しない。時間上限、スレッド数、ソルバーの乱数種など、再現と公平な比較に必要な設定は共通化して記録する。許容誤差や定式化を変更する場合は、従来設定との差と制約の成立を別に検証する。

目的値を報告するときは、終了ステータス、実行可能解の有無、取得できた下界やギャップを確認する。時間切れの実行可能解を最適解と表記しない。階層数探索など後段で最適性を使う処理では、その主張が依存する各求解の状態まで確認する。 [層数探索の正当性](layer_count_search_correctness.md) · [既存の追試と求解状態](torus_layer_search_20261126.md)

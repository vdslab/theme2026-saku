# 階層割当の実行時間

- 比較対象は現行の最小折返し辺数・最小層数探索と既定の `diff_square` 層調整。
- 頂点数を 20・40・80 とし、平均出次数を 2 に固定した系列で規模の影響を調べる。40 頂点で平均出次数を 1.5・2・3・4 とした系列で辺数の影響を調べる。重複条件は一度だけ計測する。
- 同じ頂点数・辺数で、有向非巡回グラフ、閉路＋前向き弦、5 頂点 SCC の鎖、閉路＋ランダム有向弦を比較する。乱数種 701〜705 は各生成条件で 1 回ずつ使う。
- Gurobi は 1 スレッド、Seed 0、MIPGap 0、各 solve の上限は 0.5 秒。探索中も層調整でも時間制限に達した時点で打ち切る。探索で infeasible は通常の分岐として扱う。完走した入力では制約と折返し辺数を検証する。
- 逐次実行。ライセンス認証済みの環境を共有し、モデル構築・求解・解読・モデル破棄を含む壁時計時間を記録する。環境初期化、入力生成・検証・保存・描画の時間は除く。ステージ別壁時計と solve ごとの時間・状態も保存する。
- 全体図に全入力をプロットし、完走と打ち切りを区別する。完走時間の中央値、完走数、ステージ別結果で解釈する。グラフ描画処理は計測対象外。

```sh
MPLBACKEND=Agg MPLCONFIGDIR=/private/tmp/torus-layout-mpl PYTHONPATH=src \
  ./theme2026-saku/bin/python experiments/benchmark_layer_assignment_runtime.py \
  --output output/layer_assignment_runtime_20261203
```

既定は WLS。ローカルライセンスでは `--local-license` を指定する。疎通確認用の `--smoke` は 20 頂点・40 辺、各構造で種 701 のみ。出力先は実行ごとに新規作成する。

## 求解時間上限を5秒にした追試

初回の0.5秒は、120件を短時間で一巡させるための試験上限。個々の求解上限を10倍の5秒に延ばし、同じ120入力・同じ探索と層調整・同じWLS環境で計測する。入力の辺リストの同一性を確認し、完走率、探索と層調整の打ち切り数、回復した個別入力の実行時間を比較する。出力は別ディレクトリに保存する。

```sh
MPLBACKEND=Agg MPLCONFIGDIR=/private/tmp/torus-layout-mpl PYTHONPATH=src \
  ./theme2026-saku/bin/python experiments/benchmark_layer_assignment_runtime.py \
  --solve-limit 5 --compare-with output/layer_assignment_runtime_20261203 \
  --output output/layer_assignment_runtime_5s_20261203
```

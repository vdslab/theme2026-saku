# 論文用工程アブレーション（新既定仕様版）

新既定パイプライン仕様（二分探索 → `diff`＋warm start → Global Sifting 5ラウンド → 同時境界 DP `joint` → 分割なし Block BK）について、各工程の寄与とトレードオフを同一ベンチマーク上で定量評価する。

## 1. 入力

1. **主アブレーション（40件）**: 統一合成ベンチマーク（`exp/paper-synthetic-benchmark`）から抽出した 5族（`ws_ring`, `ws_random`, `scc_chain`, `random`, `dag`）× 2サイズ（20, 50頂点）× 密度 `2n` × 4シード（`1001..1004`）。`experiments/paper_ablation_inputs.jsonl` に保存。
2. **小規模厳密照合（10件）**: 5族 × 12頂点 × 密度 `2n` × 2シード（`3001, 3002`）。二分探索と昇順全探索 `L=1..n` を照合する。

## 2. 比較条件（8条件）

- `full`: 完全版（二分探索 → `diff`＋warm start → Global Sifting 5R → `joint` → 分割なし Block BK）
- `fixed_layers`: Step 1 を固定層数 `ceil(sqrt(2n))` に変更（Step 2 以降は共通）
- `no_balance`: Step 2 の `diff` 再最適化を省略し、Step 1 探索解をそのまま使用
- `diff_square`: Step 2 を `diff_square`（warm start あり）に変更
- `no_warm_start`: Step 2 の `diff` で warm start を無効化
- `no_sifting`: `full` の階層割当・ダミー分割を共有し、`rounds=0`（円形重心初期順のみ）
- `no_dp`: `full` の階層割当・ダミー分割・Sifting 後を共有し、`optimize_seams=False, unwind_levels=True`（UNWIND のみ）
- `standard_bk`: `full` の埋め込みを共有し、座標割当のみ通常 BK（`brandes_koepf`）に変更

## 3. 計算予算・指標・再実行

- **環境・予算**: Gurobi 13.0.0 WLS、1スレッド、Seed 0、MIPGap 0、1モデル 10秒、ケース上限 120秒、逐次実行。
- **出力先**: `output/paper_pipeline_ablation_20261208/`

```sh
PYTHONHASHSEED=0 PYTHONPATH=src:experiments MPLBACKEND=Agg MPLCONFIGDIR=/tmp/torus-layout-mpl \
  ./theme2026-saku/bin/python experiments/run_paper_pipeline_ablation.py \
  --output output/paper_pipeline_ablation_20261208
```

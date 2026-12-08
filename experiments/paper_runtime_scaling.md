# 論文用スケーラビリティ・工程別時間計測

並列実行による負荷競合を排した単一プロセス・1スレッド・逐次実行により、新既定パイプライン仕様（二分探索 → `diff`＋warm start → Global Sifting 5R → 同時境界 DP `joint` → 分割なし Block BK）の工程別壁時計時間・完走率・ダミー数・ピークメモリ（RSS）を計測し、適用可能規模とボトルネック構造を明らかにする。

## 1. 入力構成（計 104 件）

4構造：`ws_ring`（p=0.15）、`scc_chain`（5頂点SCC連鎖）、`random`（一般ランダム有向・閉路あり）、`dag`（対照DAG）。
- 疎（`E = 2n`）：`n = 20, 40, 60, 80, 100` × 4構造 × 3シード（`4001..4003`）= 60件、および `n = 200` × 4構造 × 2シード（`4001, 4002`）= 8件。
- 密（`E = 4n`）：`n = 20, 40, 60` × 4構造 × 3シード（`4001..4003`）= 36件。

## 2. 計測仕様と計算予算

- **環境・予算**: Gurobi 13.0.0 WLS、1スレッド、Seed 0、MIPGap 0、1モデル上限 10秒、トーラス1ケース上限 90秒、`dot` 上限 60秒、放射型上限 90秒。単一プロセス逐次実行。
- **工程分解**:
  - `search_seconds`: Step 1 二分探索
  - `balance_seconds`: Step 2 `diff`＋warm start
  - `subdivision_seconds`: ダミー挿入
  - `sifting_seconds`: 交差削減のうち境界最適化を除く時間（初期化＋Global Sifting）
  - `seam_dp_seconds`: 境界最適化（`_process_boundaries`）
  - `coordinate_seconds`: 分割なし Block BK
- **出力先**: `output/paper_runtime_scaling_20261208/`

```sh
PYTHONHASHSEED=0 PYTHONPATH=src:experiments MPLBACKEND=Agg MPLCONFIGDIR=/tmp/torus-layout-mpl \
  ./theme2026-saku/bin/python experiments/run_paper_runtime_scaling.py \
  --output output/paper_runtime_scaling_20261208
```

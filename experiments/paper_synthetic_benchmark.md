# 論文用統一合成ベンチマーク（4手法横並び比較）

新既定のトーラス階層描画（二分探索 → `diff`＋warm start → Global Sifting 5ラウンド → 同時境界 DP `joint` → 分割なし Block BK）について、同一の統制合成ベンチマーク上で **トーラス (`torus`) / 円筒 (`cylinder`) / Graphviz `dot` / 放射型 (`radial`)** の4手法を横並びで比較する。

## 1. 問いと仮説

1. **方向の一貫性と周期性の役割**: 1方向周期（円筒）および2方向周期（トーラス）は、有向閉路を含む入力で逆行元辺数 0 を保てるか。また、第2の周期方向（上下境界の巻き数）を許すことで、円筒より幾何交差がどれだけ減り、その代償として上下境界通過がどれだけ増えるか。
2. **既存法とのトレードオフ**: 既存法（Graphviz `dot`・放射型）と比べ、どのグラフ構造（円環方向 WS / ランダム方向 WS / SCC 連鎖 / 一般ランダム / DAG 対照）において、交差数・折れ数・正規化辺長・使用層数・計算時間が優位または不利になるか。
3. **閉路長と周辺辺の向きの切り分け**: 全頂点を通る同一のハミルトン有向閉路と同一の無向骨格を固定した対照群において、残りの辺の向き（円環方向 vs ランダム方向）だけでトーラスの交差優位が変化するか。

## 2. 入力構成（計 132 件）

すべて単純弱連結有向グラフ（自己ループ・平行辺なし）。生成後に頂点ラベルと入力辺順を乱数でシャッフルし、4手法に同一の `Graph(nodes, edges)` を渡す。

1. **主比較（100 件）**: 5族 × 2サイズ（`n = 20, 50`）× 2密度（`E = 2n, 4n`）× 5シード（`1001..1005`）
   - `ws_ring`: `nx.connected_watts_strogatz_graph(n, 2 * density, 0.15)` の各辺を円環の短い時計回り方向に向ける（DAG になる骨格は再生成）。
   - `ws_random`: `ws_ring` と同一の無向骨格を使い、各辺をランダムに向き付ける（有向閉路を1つ以上含む向きを採用）。
   - `scc_chain`: 5頂点ブロック（20頂点は4ブロック、50頂点は10ブロック）内を有向閉路にし、ブロック間は前方接続、残りの辺をブロック内または前方へランダム追加。
   - `random`: ランダムな木で弱連結を確保し、残りの辺をランダムに追加（有向閉路を1つ以上含むものを採用）。
   - `dag`: 対照群。頂点番号の昇順にのみ辺を張った弱連結 DAG。
2. **閉路固定・向き操作対照（32 件 = 16 ペア）**: 2サイズ（`20, 50`）× 2密度（`2n, 4n`）× 4シード（`2001..2004`）× 2向き（`cycle_ring`, `cycle_random`）
   - 全頂点を通る有向ハミルトン閉路 `(0 -> 1 -> ... -> n-1 -> 0)` を固定し、残りの近傍辺（張り替え率 `0.15`）の向きだけを円環方向（`cycle_ring`）またはランダム方向（`cycle_random`）に変える。

## 3. 比較手法と計算予算

- `torus`: 新既定の `run_pipeline(graph)`（`diff`＋warm start、Global Sifting 5R、`joint`、分割なし Block BK）。
- `cylinder`: `torus` と同一の階層割当・ダミー分割を共有し、上下巻き数 0 固定の Global Sifting 5R、`unwind_levels=False`、`optimize_seams=False`、分割なし Block BK。`y_seam_edges == 0` を検証する。
- `dot`: Graphviz `dot -Grankdir=LR -Gsplines=polyline -Tjson`（上限 60 秒）。
- `radial`: リポジトリ内の Bachmaier 型放射描画（Eades–Lin–Smyth 閉路除去 + Network Simplex + 放射 Sifting + 放射座標）。
- **計算予算**: Gurobi 13.0.0 WLS、1スレッド、Seed 0、MIPGap 0、1モデル上限 10 秒。ケース上限 180 秒。逐次実行。

## 4. 評価指標と出力

- `status`, `solver_optimal`（Step 1・Step 2 の最適確定）, `seam_method_used`
- `geometric_crossings`, `crossing_edge_pairs`, `overlapping_edge_pairs`
- `reverse_direction_edges`, `reverse_direction_fraction`
- `bends`, `length_per_frame_diagonal`, `mean_length_per_frame_diagonal`
- `used_layers`（元頂点が入った層数；`dot` は一意な x 座標数、`radial` は `layers`）, `model_layers`, `dummy_nodes`
- `x_seam_edges`, `x_seam_fraction`, `y_seam_edges`, `y_seam_fraction`, `y_seam_events`
- `fundamental_area`, `layout_seconds`
- 代表図（4枚）:
  - `compare_ws_ring.png`: `ws_ring` (20頂点・2n) 代表例の4手法比較
  - `compare_ws_orientation.png`: 同一骨格 `ws_ring` vs `ws_random` (20頂点・2n) の `torus` vs `dot` 比較
  - `compare_scc_chain.png`: `scc_chain` (20頂点・2n) 代表例の4手法比較
  - `summary_crossings_tradeoff.png`: 5族別交差差と閉路固定対照の傾き図

## 5. 再実行手順

```sh
PYTHONHASHSEED=0 PYTHONPATH=src MPLBACKEND=Agg MPLCONFIGDIR=/tmp/torus-layout-mpl \
  ./theme2026-saku/bin/python experiments/run_paper_synthetic_benchmark.py \
  --output output/paper_synthetic_benchmark_20261208
```

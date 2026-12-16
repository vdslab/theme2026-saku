# 提案手法（現行既定トーラス階層描画）のグラフ適性に関する大規模実験（上限 $n=300$）

現行の確立済みトーラス階層描画（`PipelineConfig()` の既定値：`find_minimum_configuration` → `diff` + warm start → `paper-54` Global Sifting 5ラウンド → `joint` 同時境界 DP + UNWIND + `legacy` フォールバック → `brandes_koepf_blocks_unsplit` 分割なし Block BK）が、どのようなグラフ構造・規模（ノード数上限 $n=300$）に対して適性を持つか／持たないかを、Graphviz `dot`（`-Grankdir=LR -Gsplines=polyline`）および Bachmaier 型放射描画 `radial` との同一入力・同一評価器での大量比較によって検証する。

## 1. 問いと仮説

1. **RQ1（仮説①：長いループの折り返しによるレイヤー数短縮）**:
   - 長い有向閉路を持つグラフにおいて、閉路が左右境界を複数回またぐ（折れ曲がる／周回する）ことや、複数閉路が同一層帯に重畳配置されることで、実際にレイヤー数が短縮される条件と短縮されない条件（単一単純閉路 $T^*=1$ vs $T^* \ge 2$ で折り返し余地がある場合 vs 複数閉路の直列連鎖）を切り分ける。
   - `planted_cycle_wraps`（埋め込み閉路辺のうち $t_e=1$ になった本数）、層数圧縮比（`torus_used_layers / dot_used_layers`）、閉路折畳み比（`torus_used_layers / planted_cycle_max_len`）を計測する。
2. **RQ2（仮説②：複数ループの直線化による辺長の是正）**:
   - 並列・直列（等長/異長）・格子・環状など複数のループを持つグラフにおいて、逆行辺が消えてループが周期方向に直線化されることで、辺長・辺長の歪み・折れがどれだけ是正されるかを検証する。
   - 層数変化に伴う対角長スケーリングの錯覚を避けるため、(a) 対角長正規化辺長、(b) 層ピッチ基準辺長（`dot` は実測ランク間隔中央値、`torus` は層ピッチ 1.0、`radial` は半径間隔 1.0）、(c) 辺長均一性（CV、Max/Median 比、p95/p50 比）、(d) 折れ数・直線辺率を併記する。
3. **RQ3（総合的なグラフ適性マップと $n \le 300$ の限界）**:
   - 13 の統制グラフ族＋因果スイープ＋ローカル実グラフの約 700 グラフ（$n \le 300$）を横断し、構造特徴量（MFAS 率 $T^*/|E|$、密度 $|E|/n$、最大 SCC 比率、縮約 DAG 深さ、相互辺率、クラスタ係数、サイズ $n$）と品質差・計算時間・完走率の関係から適性領域と不適領域を定量化する。

## 2. 入力構成（すべて弱連結・単純有向グラフ、$n \le 300$）

自己ループ・平行辺なし。生成後に頂点 ID と入力辺順を決定論的にシャッフルし、`dag` 以外は有向閉路 $\ge 1$ を保証する。

### 13 グラフ族

1. `long_cycle_sparse`: 長さ $\mathrm{round}(0.75n)$ の単一長閉路＋残り頂点の接続＋疎な追加辺（`low`: $m \approx 1.3n$, `mid`: $m \approx 1.8n$）。
2. `long_cycle_chords`: 長さ $n$ のハミルトン閉路に、局所的な短い逆向き弦・小閉路（`low`: 2本, `mid`: $\max(4, n//10)$ 本）および前方弦を追加。
3. `parallel_cycles`: $k \in \{3, 5\}$ 個の閉路が共通のハブ/橋渡し構造で並列配置されたグラフ（`low`: $k=3$, `mid`: $k=5$）。
4. `scc_chain_equal`: 等長ブロック（サイズ揃い）の閉路を直列に前方接続＋ブロック内/前方追加辺（周期整合型）。
5. `scc_chain_mixed`: 異長ブロック（長さが不揃い・互いに素を含む）を直列に前方接続（周期不整合型）。
6. `cyclic_multi`: `generate_cyclic_graph` ベース（`low`: 3閉路・疎, `mid`: 5閉路・中密度）。
7. `mixed_cycle_dag`: `generate_mixed_graph` ベース（`low`: 閉路部 0.5, `mid`: 閉路部 0.8）。
8. `torus_grid`: $r \times c \approx n$ の有向2次元トーラス格子（`low`: 完全格子, `mid`: 10% 辺摂動/欠損版）。
9. `ws_ring`: `nx.connected_watts_strogatz_graph(n, k, 0.10)`（`low`: $k=4$, `mid`: $k=6$）の各辺を円環の短い時計回り方向に統一向き付け。
10. `ws_random`: `ws_ring` と同一の無向骨格（`skeleton_id` 共有）に対し辺方向をランダム化（閉路ありを採用）。
11. `feedback_layered`: 階層骨格に後段→前段フィードバック辺を追加（`low`: 5層・12%, `mid`: 8層・25%）。
12. `general_random`: 弱連結ランダム有向グラフ（`low`: $m \approx 1.5n$, `mid`: $m \approx 2.5n$）。
13. `dag`: 弱連結 DAG 対照群（`low`: $m \approx 1.5n$, `mid`: $m \approx 2.5n$）。

### 4 つの Tier

- **Tier A（主比較スイープ）**: 13 族 × $n \in \{16, 30, 50, 80, 120\}$ × 2 変種（`low`, `mid`）× 4 シード = 520 グラフ。
- **Tier B（大規模 $n \le 300$ スケーリング）**: 13 族 × $n \in \{180, 240, 300\}$ × `low` × 2 シード ＋ 代表 6 族（`ws_ring`, `ws_random`, `scc_chain_equal`, `long_cycle_chords`, `parallel_cycles`, `general_random`）× `mid` × 1 シード = 96 グラフ。
- **Tier C（仮説①②の集中因果スイープ）**:
  - `sweep_fold_feedback`: $n=60$ の長さ 60 閉路に対し、逆向きショートカット/小閉路本数 $f \in \{0, 1, 2, 3, 5, 8, 12\}$ × 4 シード = 28 グラフ。
  - `sweep_chain_count`: 固定長 12 の閉路を $k \in \{1, 2, 3, 4, 6, 8, 12, 16, 25\}$ 個直列接続（$n = 12 \dots 300$）× 3 シード = 27 グラフ。
  - `sweep_period_mismatch`: 4 閉路の直列/並列構成で「等長 `(12,12,12,12)`」「倍数 `(6,12,18,12)`」「互いに素 `(7,11,13,17)`」「極端非対称 `(4,4,4,36)`」× 直列/並列 2 種 × 4 シード = 32 グラフ。
- **Tier D（ローカル実グラフ検証）**:
  - `output/torus_experiment_20261120/benchmark_sources/raw/att/*.graphml`（最大 10 件、閉路あり含む適格グラフ）、`tmp/tfl_input.jsonl`（存在すれば）、`output/comparison_gallery/saved.json` の 12 グラフ。

## 3. 比較条件と固定パラメータ

- `torus`: `PipelineConfig()` 現行既定（`diff` + warm start, `paper-54` 5R, `joint` + UNWIND + `legacy` フォールバック, `brandes_koepf_blocks_unsplit`）。
- `dot`: Graphviz `dot -Grankdir=LR -Gsplines=polyline -Tjson`（上限 30 秒）。
- `radial`: Bachmaier 型放射描画（$n \le 120$ で実行、上限 30 秒）。
- **ソルバー条件**: Gurobi 13.0.0 WLS（テスト時のみ `--local-license`）、`Threads=1`, `Seed=0`, `MIPGap=0`、1 モデル上限 5.0 秒（$n \ge 180$ は 8.0 秒）、1 ケース上限 60.0 秒（$n \ge 180$ は 120.0 秒）、並列数 `--jobs 4`。

## 4. 評価指標と判定基準

- 不変条件検証: 完了した全 `torus` ケースで `reverse_direction_edges == 0`、`assignment_violations == 0`、`unit_span_violations == 0` を確認する。
- 主比較: 逆行元辺数、占有層数（`used_layers`）、層ピッチ基準辺長（`mean_length_in_layer_pitch`, `max_length_in_layer_pitch`）、辺長均一性（`edge_length_cv`, `edge_length_max_over_median`）、対角長正規化辺長、折れ数（`bends`, `bends_per_edge`, `straight_edge_fraction`）、幾何交差数（`geometric_crossings`, `crossings_per_edge`）、境界通過率（`x_seam_fraction`, `y_seam_fraction`）、計算時間と完走率・最適証明率。
- 統計: 同一入力での対応比・差の中央値、bootstrap 95% 信頼区間、Win/Tie/Loss 件数、全完走ペアと最適証明済みペアの両方を報告する。

## 5. 手動再実行手順

```sh
export PYTHONPATH=src MPLBACKEND=Agg MPLCONFIGDIR=/private/tmp/torus-layout-mpl

# 1. 単体テスト
./theme2026-saku/bin/python -m pytest experiments/tests/test_graph_suitability_300.py -q

# 2. 本計測（Gurobi WLS 使用）
./theme2026-saku/bin/python experiments/run_graph_suitability_300.py \
  --output output/graph_suitability_300_20261214 --jobs 4

# 3. 統計集計
./theme2026-saku/bin/python experiments/analyze_graph_suitability_300.py \
  output/graph_suitability_300_20261214

# 4. 分析図・代表比較図の生成
./theme2026-saku/bin/python experiments/plot_graph_suitability_300.py \
  output/graph_suitability_300_20261214
```

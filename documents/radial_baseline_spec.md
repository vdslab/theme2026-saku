# 放射型ベースライン（`src/radial_layout/`）の実装仕様

## 1. 位置づけと設計方針

本リポジトリの放射型階層描画ベースライン（`src/radial_layout/`）は、**Bachmaier (2007)** の放射型杉山フレームワーク（[原論文 §III–§V](https://doi.org/10.1109/TVCG.2007.1000)）を土台としつつ、原論文で任意または開放されている工程（水平階層割当・多層交差削減・閉路除去）に**標準的かつ強力な最新手法**を組み合わせた比較基準である。

- **ベースラインを不利にしない設計**: 原論文の既定例である最長経路法（`longest-path`）や 2 層往復 sifting（`sifting`）ではなく、総辺長（ダミー数）最小の **Network Simplex 法**（Gansner et al., 1993）と、全層ブロック同時移動の **Global Block Sifting**（Bachmaier et al., 2010/2011）を既定に採用している。
- **検証済み範囲**: 著者公開 Fig. 1(b) 入力に対する回帰検証（`src/radial_layout/tests/test_fig1_reference.py`）および原論文仕様適合テスト（`src/radial_layout/tests/test_paper_conformance.py`, `test_bachmaier_2007.py`）で挙動を検証している。

---

## 2. 実験での呼び出し経路と採用パラメータ一覧

論文比較実験（`experiments/torus_study/framework.py::radial_baseline`、`experiments/run_paper_synthetic_benchmark.py`、`experiments/run_real_graph_four_methods.py`、`experiments/run_paper_runtime_scaling.py`、`experiments/run_paper_scaling_supplement.py`）ではすべて同一の呼び出し経路・既定パラメータを使用している。

| 工程 | 呼び出し関数（実装ファイル） | 採用手法・パラメータ |
| --- | --- | --- |
| 1. 閉路除去 | `layout_common.cycle_removal.remove_cycles` (`src/layout_common/cycle_removal.py`) | Eades–Lin–Smyth 貪欲フィードバック辺集合法（入力順タイブレーク）。反転辺は描画・評価時に元の向きへ戻す |
| 2. 階層割当 | `radial_layout.layer_assignment.assign_layers` (`src/radial_layout/layer_assignment.py`) | `method="network-simplex"`（Gansner et al., 1993 Network Simplex + 総辺長不変の放射密度均等化 + 連結成分最外周揃え） |
| 3. ダミー挿入 | `layout_common.hierarchy.insert_dummy_nodes` (`src/layout_common/hierarchy.py`) | 複数層をまたぐ辺の各中間層へ `DummyNode` を挿入し proper hierarchy 化 |
| 4. 交差削減 | `radial_layout.crossing_reduction.reduce_crossings` (`src/radial_layout/crossing_reduction.py`) | `method="global-sifting"`, `rounds=10` (`constants.DEFAULT_ROUNDS`), `angle_difference="geometric"`, `initial_winding=None`, `exclude_center_spokes=False` |
| 5. 座標割当 | `radial_layout.coordinate_assignment.assign_coordinates` (`src/radial_layout/coordinate_assignment.py`) | `method="brandes-koepf"`, `layer_gap=1.0` (`constants.DEFAULT_LAYER_GAP`), `start_angle=0.0` (`constants.DEFAULT_START_ANGLE`) |
| 6. 螺旋配線・計測 | `_sampling_steps`, `_sample_chain` (`src/radial_layout/drawing.py`) + `radial_drawing_metrics` (`experiments/torus_study/framework.py`) | `quality=24` (`constants.CURVE_SAMPLES_PER_TURN`), 式 (4)(5) 準拠螺旋サンプリング、1 度超折れ判定・幾何交差・逆行辺計測 |

> [!NOTE]
> `radial_layout` 単体の CLI（`python -m radial_layout`）には比較実験用の切替オプション（`--layering longest-path / coffman-graham`, `--crossing sifting / cartesian-barycenter / cartesian-median`, `--angle-difference printed`, `--exclude-center-spokes`, `--coordinates brandes-koepf-overview`）もあるが、論文の 4 手法比較実験はすべて上記表の既定構成で統一している。

---

## 3. 各工程のアルゴリズム詳細（コード突合）

### 工程 1: 閉路除去（`src/layout_common/cycle_removal.py::remove_cycles`）
- **アルゴリズム**: Eades–Lin–Smyth ヒューリスティック。残余部分グラフからシンク（出次数 0）、ソース（入次数 0）、および `out_degree - in_degree` 最大の頂点（同点は入力頂点インデックス昇順で決定）を順次取り除き、線形順序 `left + reversed(right)` を構成する。
- **反転処理**: 線形順序に逆行する辺を `reversed_edges` として一時反転し、DAG を生成する。`radial_baseline` では多重辺の重複を除いた `layout_edges = tuple(dict.fromkeys(acyclic.edges))` を後続工程へ渡し、最終的な幾何経路生成時に `reversed_edges` に属する辺の点列を反転して元の向きへ復元し、**逆行元辺数（`reverse_direction_edges`）** として計上する。

### 工程 2: 階層割当（`src/radial_layout/layer_assignment.py::assign_layers`）
- **既定アルゴリズム（`network-simplex`）**:
  1. 弱連結成分ごとに Gansner et al. (1993) の Network Simplex 法（`_network_simplex_component`）で総辺長 $\sum_{(u,v)} (r(v) - r(u))$（＝ダミー頂点数）を最小化する。
  2. 総辺長を増やさない（緊密辺を保ったまま移動可能なスラックの範囲で）外周寄り・各層の頂点密度が均等になるよう再配置する（zero-cost radial density balancing）。
  3. 複数連結成分がある場合は最外周ランクを揃えたうえで、最小ランクが 0 になるよう正規化する。
- **その他実装済み方式（CLI 用）**: `longest-path`（シンクからの最長経路長で外周から割り当て）、`coffman-graham`（第 $i$ 層に最大 $W \cdot i$ 頂点、`DEFAULT_LAYER_WIDTH=2`）。

### 工程 3: ダミー頂点挿入（`src/layout_common/hierarchy.py::insert_dummy_nodes`）
- 階層差 $\ge 2$ の各辺 $(u, v)$ を、各中間層に `DummyNode` を 1 つずつ配置した隣接層間辺の鎖（chain）に分割し、proper hierarchy を構築する。

### 工程 4: 交差削減（`src/radial_layout/crossing_reduction.py::reduce_crossings`）
- **既定アルゴリズム（`global-sifting`）**:
  1. **初期配置**: `cartesian-barycenter`（Bachmaier 2007 §IV-B のデカルト重心法＋初期巻き数割当）で初期順序・初期巻き数を構築する。
  2. **Global Block Sifting（`rounds=10`）**: 内部区間が 0 交差かつ総交差 $> 0$ の場合、各実頂点と各最大ダミー鎖を 1 ブロックとして全体順序上で同時に移動させる `_global_radial_sifting`（Bachmaier et al., 2011 §3.1・§5.4）を最大 10 ラウンド実行する（ブロック前後関係に閉路がある場合は層内正規化位置の平均から初期ブロック順を構築）。
  3. **2 層フォールバック**: 層数 $\le 2$ または `initial_winding` 指定時は Bachmaier (2007) §IV-A / Algorithm 1 の 2 層 `sifting` を用いる。
  4. **重み付けと角度平衡化**: 内部区間同士の交差には §V-A1 に従い探索対象区間数 `len(swept_edges)` の重みを付与する。各層境界では **Algorithm 2**（`balance_level_rotation`）によりレベル回転を行い、式 (4) の幾何的符号規約 $\alpha_v - \alpha_u + 2\pi \psi(e)$（`angle_difference="geometric"`）のもとで平均角度幅を最小化する（回転量は `floor(r + 0.5)` 相当）。単一頂点層に接続する辺の巻き数は 0 に固定する。

### 工程 5: 座標割当（`src/radial_layout/coordinate_assignment.py` + `brandes_koepf.py`）
- **Algorithm 3 と合法レイ回転（`_draw_embedding`）**:
  1. 内部区間（ダミー間辺）の共通巻きを各層で解除（`unwind`）し、すべての内部区間の巻き数を 0 に揃える。
  2. 内側の層から順に、全内部区間の巻きを 0 に保てる合法なレイ回転（`_select_valid_ray_rotation`）を探索し、入辺・出辺の非内部区間巻き数合計 $\sum |\psi|$ と平均角度幅が最小となる回転を選択する。直前の回転で巻きが変化した次層は Algorithm 2 で再平衡化する。
  3. 最内層が単一頂点（`len(order[first]) == 1`）の場合、中心 $(0, 0)$（半径 `0`）に配置し、接続する辺の巻き数を 0 にして直線で描く。
- **Brandes–Köpf 法と極座標変換（`assign_within_layer_coordinates`）**:
  - 巻き数 0 の辺集合に対し 4 方向 Brandes–Köpf 法（タイプ 1 衝突回避・クラス間シフト訂正 [arXiv:2008.01252](https://arxiv.org/abs/2008.01252) 反映済み）を適用して 1 次元座標を求める。このとき第 $l$ 層の半径は $r_l = \text{gap} \cdot (l - \text{first} + \delta)$（中心頂点ありなら $\delta=0$、なければ $\delta=0.5$、既定 `gap=1.0`）、層内最小分離は $\text{gap} / r_l$（Bachmaier 2007 §5.4 の弧長均等分離）を用いる。
  - 全層の水平スパン `period = max(global_span, level_span)` で $[0, 2\pi)$ に正規化し、極座標 $(r_l, \theta_v)$ と直交座標 $(r_l \cos\theta_v, r_l \sin\theta_v)$ を算出する。
  - 座標決定後、交差数を増やさず短縮できる非内部区間のみ $\pm 1$ 周の巻き数短縮（`tighten_band_windings`, `max_abs_winding=1`）を行う。

### 工程 6: 螺旋配線と共通幾何評価（`src/radial_layout/drawing.py` + `experiments/torus_study/framework.py`）
- **螺旋サンプリング（`_sampling_steps`, `_sample_chain`）**:
  - 各辺区間 $(u, v)$ を極座標上の線形補間（アルキメデス螺旋：半径 $r(t)$ と角度 $\theta(t) = \theta_u + t(\theta_v - \theta_u + 2\pi\psi(u,v))$）として折れ線近似する。
  - 分割数は式 (5) に基づく $\lceil \frac{r_{\text{out}}}{r_{\text{out}} - r_{\text{in}}} \cdot \frac{|\Delta\theta|}{2\pi} \cdot q \rceil$（既定 `quality = 24`）と、各弦が半径方向に単調外向きになる下限 $\lfloor \frac{r_{\text{out}}}{r_{\text{out}} - r_{\text{in}}} \cdot \frac{\Delta\theta^2}{2} \rfloor + 1$ の最大値を取る。
  - 同一層帯内で角度順が交差し得る区間ペアを連結成分でまとめ、同じ分割数（半径刻み）を共有させることで偽交差を防ぐ。
- **共通評価器（`framework.py::radial_drawing_metrics`）**:
  - トーラス描画・`dot` と同一の幾何交差判定器（`crossing_metrics`）で折れ線中心線間の幾何交差数を計測する。
  - 折れ数（`bends`）はダミー頂点前後での螺旋接線角 $\arctan(r \cdot \Delta\theta / \Delta r)$ の差が $1^\circ$ を超える箇所をカウントする。
- **相互辺の可視化分離（`create_radial_figure` / `draw_radial_graph` / `draw_radial_axes`）**:
  - 閉路除去後に同一の `layout_edge` を共有する相互辺 `(u, v)`・`(v, u)` は、図の可視化描画時に `offset_parallel_polyline` によって中心線から両側へ滑らかにオフセットして分離描画する。一方、比較実験の幾何評価（`radial_baseline` / `radial_drawing_metrics`）は引き続き式 (4) の解析中心線と多重度重み付けで計測する。

---

## 4. 公正な比較根拠のまとめ

1. **最新強ベースライン構成**: 単なる原論文の最小例（`longest-path` + 2 層 `sifting`）ではなく、`Network Simplex` + `Global Block Sifting` + 訂正済み `Brandes–Köpf` を採用しているため、交差数・総辺長・折れ数すべてにおいて放射型側に不利が生じない。
2. **同一幾何評価器**: トーラス・円筒・`dot`・放射型のすべてを、共通の中心線ベース幾何交差・1 度超折れ数・元辺逆行数の定義（`experiments/torus_study/framework.py`）で計測している。
3. **同一入力・前処理規約**: 全手法で同一の元グラフ（多重辺・自己ループの扱いも統一）を入力とし、閉路除去で一時反転した辺を最終評価時に元方向へ戻した上で逆行元辺数を計上している。

# Bachmaier ら（2008 / 2011 / 2012）の循環階層（円筒）描画

閉路を除去せずに層方向を周期化する Recurrent Hierarchies（円筒描画）の原論文実装です。
`src/radial_layout/` および `src/torus_layout/` と独立したパッケージとして実装しています。

## 各工程のアルゴリズム

1. **循環階層割当（`layer_assignment.py`）** — Bachmaier et al. (2008) *Cyclic Leveling of Directed Graphs*
   - 既定は `se-mst`（`mst-min-avg` 初期化＋力学的調整 Algorithm 3、多点開始 `min(|V|, 30)` 回）。
   - 既定の層数・容量は原論文 §5 にならい `k = ω = ceil(sqrt(2|V|))`（`|V| <= 1` は `k = ω = 1`）。
   - 同一層辺 `l(u) == l(v)` は原論文どおりスパン `k` として扱う。
2. **ダミー頂点挿入（`subdivision.py`）**
   - 循環スパン `s_e > 1` の辺を `s_e - 1` 個のダミー頂点で隣接層間セグメントへ分割し、proper cyclic `k`-level graph を構成する。
3. **交差削減（`crossing_reduction.py`）** — Bachmaier et al. (2011) *Global k-Level Crossing Reduction*
   - 既定は `global-sifting`（巻き数 0 固定、既定 `rounds = 5`）。各元頂点と長辺の最大ダミー鎖をブロックとして全層共通順序上で移動させる。
4. **循環座標割当（`coordinate_assignment.py`）** — Bachmaier et al. (2012) *Drawing Recurrent Hierarchies*
   - Algorithms 1–8 をフル実装（`buildCyclicBlockGraph` → `normalize` → SCC 分解 → `cutSCC` → `compactBlocks` → `skew` → 大域 `compact` → 4 方向ラン単純平均 `balance`）。
5. **描画（`drawing.py`）**
   - `torus_layout` / Graphviz `dot` と揃えて **左→右の 2D 展開図（Intermediate Drawing）** として描画する。右端→左端の折返し辺は境界で分割して表示し、`--tile-surroundings` で左右の周期コピーを表示できる。

## 実行例

```sh
PYTHONPATH=src MPLBACKEND=Agg ./theme2026-saku/bin/python -m cylindrical_layout \
  --graph ws --size 20 --seed 0 --tile-surroundings \
  --save tmp/cylindrical-ws.png --no-show
```

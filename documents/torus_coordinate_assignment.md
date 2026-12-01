# トーラス階層描画の座標割当

## 選択できる手法

座標割当は、交差削減後の層・層内順序・巻き数を入力とする。
[assign_coordinates](../src/torus_layout/coordinates/api.py) と CLI の `--coordinate-method` から選択する。

| method | 処理 |
| --- | --- |
| `brandes_koepf_blocks_unsplit`（既定） | ダミー列を分割しないブロックBK。ブロック間制約から周期を決め、整列を保って配置する |
| `brandes_koepf_blocks` | 巻き数や順序制約と両立しないブロックを分割して配置する |
| `brandes_koepf` | 4方向のBK配置を統合し、周期的な最小間隔制約へ射影する |
| `torus_qp` | 固定した周期・順序・巻き数で二乗変位を最小化する凸QP |
| `torus_lp` | 同じ制約で絶対変位を最小化するLP |

最小間隔 $g$（`min_gap`）は正で、既定値1。
通常BK・QP・LPの周期は $H=\max(1,\max_\ell|L_\ell|)g$。
ブロックBKは整列と周期順序制約を満たすために周期を広げる場合がある。
分割なしブロックで制約が循環する場合はエラーになる。
描画には戻り値 `CoordinateResult.period` を使う。

## QP・LPの共通制約

層方向を $x$、層内方向を $y$、層数を $K$ とする。
細分化後の辺 $e=(u,v)$ の変位は

```math
d_e=y_v-y_u+H\psi_e,\qquad h_e=x_v-x_u+Kt_e.
```

$\psi_e$ は上下方向の整数巻き数、$t_e$ は左右方向の境界通過フラグで、いずれも固定する。
単位スパンへ細分化した辺では境界上も $h_e=1$ になる。
各層の切開順序 $v_0,\ldots,v_{n-1}$ に対して

```math
y_{v_{i+1}}-y_{v_i}\ge g,\qquad y_{v_{n-1}}-y_{v_0}\le H-g
```

を課す。後者は最後から先頭への周期間隔を守る。
描画領域は [vertical_bounds](../src/torus_layout/domain.py) に従い、
最大層サイズ $m$ に対して下端 $a=-H/(2\max(1,m))$、上端 $a+H$。
境界上の点を避ける数値的余白 $\epsilon$ を取り、全頂点を $a+\epsilon\le y_v\le a+H-\epsilon$ に置く。

## 目的関数

`torus_qp` は

```math
\min_y\sum_e w_e d_e^2+\beta\sum_{(u,d,v)}(d_{dv}-d_{ud})^2
```

を最小化する。`torus_lp` は

```math
\min_y\sum_e w_e|d_e|+\beta\sum_{(u,d,v)}|d_{dv}-d_{ud}|
```

を最小化する。絶対値は補助変数と線形制約で表す。
第二項は入次数・出次数がともに1のダミー頂点 $d$ のみが対象。
`bend_weight`（$\beta$）の既定値は0で、有効にする場合は単位水平スパンが必要である。
辺重みは `SubdividedGraph.weights` を使い、細分化された各セグメントに元辺の重みが伝わる。

これは縦方向の変位の最小化であり、ユークリッド辺長 $\sqrt{h_e^2+d_e^2}$ の総和や、
描画全体の交差数を直接最小化するものではない。
周期・順序・巻き数を固定した問題について、Gurobi が `OPTIMAL` を返した場合だけ座標を返す。
重みと曲がり罰則は有限かつ非負でなければならない。ライセンス・求解の失敗は呼び出し元へ返す。

巻き数合計1、周期1の閉路では変位の合計が1なので、全辺を同時に水平にはできない。
重みが $(1,2,4)$ のときの最適目的値はQPで $4/7$、LPで1。
この解析解や周期間隔・境界条件は [座標最適化テスト](../src/torus_layout/tests/test_coordinate_optimization.py) で検証する。

実装は [optimization.py](../src/torus_layout/coordinates/optimization.py)、
比較の入口は [実験ガイド](../experiments/README.md) を参照する。

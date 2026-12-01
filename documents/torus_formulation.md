# トーラス階層割当の数理計画定式化

## 固定した層数での制約

自己ループを含まない有向グラフ $G=(V,A)$ に対し、層数 $L$ を固定して求解する。
辺 $e=(u,v)$ の最小階層差を正整数 $\lambda_e$（既定値1）とする。
整数変数 $y_v\in\{0,\ldots,L-1\}$ は層番号、二値変数 $t_e$ は左右境界をまたぐかを表す。

```math
\begin{aligned}
y_u-y_v &\le L t_e,\\
y_u-y_v &\ge \lambda_e-L(1-t_e),\\
y_v-y_u &\ge \lambda_e-Lt_e.
\end{aligned}
```

$\lambda_e>0$ なので、$t_e=1$ と $y_u>y_v$ は同値になる。
辺の周期スパンは $s_e=y_v-y_u+Lt_e$。
既定の $\lambda_e=1$ では $1\le s_e\le L-1$ であり、境界をまたぐ辺も元の向きに正のスパンで進む。
一般の $\lambda_e$ では、変数の上下限も合わせて $\lambda_e\le s_e\le L-\lambda_e$ となる。

実装は [共通制約](../src/torus_layout/layering/lib/model.py)。重複辺は階層割当の入口でまとめる。

## 折返し辺数と層数の探索

[固定層数での求解](../src/torus_layout/layering/minimize_wraps.py) は $\min\sum_e t_e$ を解く。
折返し辺数は辺重みを掛けない本数である。

[探索](../src/torus_layout/layering/search.py) は、まず
$L_{\mathrm{upper}}=\max(1,|V|\max_e\lambda_e)$ で目標本数を求める。
次に、その本数以下を達成する最小の層数を二分探索する。
層数・スパン・折返し辺数を重み付きで一括最小化する方式ではない。

最小性の議論は各候補を最適に求解できた場合に限る。時間制限下では得られた実行可能解の本数を使い、
解を得られなかった候補は不採用として探索するため、最適性は保証されない。
詳細は [探索の正当性](layer_count_search_correctness.md) と [Gurobi](gurobi.md) を参照する。

## 層数と本数を固定した配分

[balance_layers](../src/torus_layout/layering/router.py) は、上の制約に $\sum_e t_e=T$ を加え、
層数 $L$ と折返し辺数 $T$ を保って配置を調整する。個々の辺の $t_e$ は固定しない。
辺重み $w_e$ と最小階層差 $\lambda_e$ の既定値はともに1。

| method | 目的・処理 |
| --- | --- |
| `diff` | $\min\sum_e w_e s_e$ |
| `diff_square`（既定） | $\min\sum_e w_e s_e^2$ |
| `qp` | 二乗和目的で $y$ を連続緩和し、取得時に整数へ丸める。$t$ は二値のまま |
| `barycenter` | `diff` の結果から重心による調整を行うヒューリスティック |

`qp` の丸め後の制約充足や、`barycenter` の大域最適性を一般には保証しない。
探索 API の `w` は折返し辺数の重みには使われず、配分工程の重みに使う。
階層配分の `qp` と [座標割当の `torus_qp`](torus_coordinate_assignment.md) は別の工程である。

## API の入口

```python
from torus_layout import Graph
from torus_layout.layering import assign_layers

graph = Graph((0, 1, 2), ((0, 1), (1, 2), (2, 0)))
result = assign_layers(graph, method="diff_square")
if result is not None:
    search, assignment = result
    layer_count = search.layer_count
```

Gurobi の設定は [Gurobi](gurobi.md)、CLI と工程の接続は
[トーラス実装ガイド](../src/torus_layout/README.md) を参照する。

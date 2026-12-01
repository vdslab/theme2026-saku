# 実験のDAG共通処理

非周期DAGの前処理と、放射型の比較実験で利用する処理を置く。
GurobiやMatplotlib、各描画パッケージをimportしない。

| 処理 | 用途 |
| --- | --- |
| `cycle_removal` | 有向辺を反転してDAGを作り、元の方向をメタデータに保持する |
| `dag.topological_adjacency` | 頂点順・辺の重複を保ったトポロジカル走査 |
| `dag.longest_path_layers` | 各頂点を始点からの最長距離に割り当てる。巻き数上下界・固定階層実験で利用する |
| `hierarchy` | 長辺を分割し、元辺ごとの連続経路を保持する |

放射型の公開パイプラインは `radial_layout` にあり、通常の階層描画は実験からGraphviz dotを利用する。
トーラスの循環階層・整数ダミーID・境界フラグは `torus_layout` が扱う。
グラフ生成は `generator` を使い、比較時には一度生成した頂点と有向辺を各方式へ共通入力として渡す。

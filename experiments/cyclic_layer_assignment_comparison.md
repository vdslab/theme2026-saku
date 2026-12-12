# 閉路ありグラフの階層割当比較

ローカル `main` の `57dbfcee` を基準に、同一の閉路あり有向グラフで、DAG 化してから割り当てる場合と、元の向きで直接割り当てる場合の階層数・時間を比較する。相互辺や複数の閉路を含むと提案法に少ない階層で収まる例があると予想する。単純有向サイクルは、折返しが1本なら全辺が少なくとも1層進むため、両方式とも頂点数と同じ階層数になると予想する。DAG 法は辺のスパンを、提案法は折返し辺数、周期の階層数、総スパンの順に最小化する。

- Gansner。共通実装の Eades–Lin–Smyth 法で辺を反転し、放射型ベースラインと同様、同方向に重なった辺を1本にまとめる。既存の Network Simplex に渡す。時間は階層割当と、DAG 化込みの値を記録する。
- Graphviz。Gansner と同じ DAG を `dot -Grankdir=LR -Gsplines=polyline -Tplain` に入力する。全頂点の x 座標から実階層を取得する。時間には DAG 化、起動、階層割当、交差削減、座標計算、辺経路と出力が含まれる。階層割当の速度比較は Gansner と提案手法の時間で行い、dot のパイプライン時間も参考として示す。文献は [Gansner ら 1993](https://graphviz.org/documentation/TSE93.pdf) と [Graphviz plain 出力仕様](https://graphviz.org/docs/outputs/plain/)。
- 提案手法。元のグラフを `assign_layers` に渡し、既定の `diff` と探索解からの warm start を使用する。共有するローカル Gurobi 環境の初期化を除き、モデル生成・求解・結果取得・破棄を含む検索と層調整の壁時計を記録する。1スレッド、Seed 0、MIPGap 0。各 solve 最大5秒、各ケースの壁時計上限30秒。探索の INFEASIBLE は有効な判定とする。最適性が未確認の solve があれば停止し、探索完了後に層調整で停止した場合は確定済み階層数を保存する。
- 入力は単純有向サイクル（12・20・40・80・160頂点）、前向き弦付きサイクル、5頂点 SCC の鎖、ランダム弦付きサイクル、双方向辺で構成した環と弦。後者4系列は共通の頂点数・辺数（20/40、40/80、80/160、40/160）と各3シード（701〜703）。弦がない双方向環はシードで変わらないため、各規模で先頭シードの1件を使う。アーカイブから Sampson 修道院、UKfaculty、マカク、TfL 鉄道の有向グラフを追加する。頂点の内部 ID を入力順の連番とし、同方向の多重辺と自己ループを除く。閉路があり弱連結であることを確認し、SCC・相互辺数・密度を記録する。実データは同系列の標本を含む。
- 主要指標は元頂点の占有階層数。階層の最大幅、提案法の最小周期、DAG 法で反転した元辺数と提案法で折り返した元辺数を保存する。制約を全入力で確認し、同一グラフで完了した組について階層差（既存 − 提案）、短縮・同数・増加の件数、壁時計の倍率を出す。層調整停止時の最小周期は占有階層数の比較と分けて扱う。
- 逐次に計測し、両 DAG 法は同一条件3回の中央値、提案法は各入力1回。生成・検証・結果保存・作図を計測外に置く。代表入力は保存した割当を用いた3方式の完成図で、階層数・元の矢印・境界の接続を確認する。

## 再実行

リポジトリルートで実行する。Graphviz の `dot` を PATH に置く。実行ごとに未使用の出力先を指定する。疎通確認用の `--smoke` は各合成系列の最小条件と実データ各系列の先頭のみを使用する。

```sh
PYTHONHASHSEED=0 PYTHONPATH=src MPLBACKEND=Agg MPLCONFIGDIR=/private/tmp/torus-layout-mpl \
  ./theme2026-saku/bin/python experiments/compare_cyclic_layer_assignment.py \
  --output output/cyclic_layer_assignment_rerun
```

## 成果物

- `settings.json` と `inputs.jsonl` にソース・計測条件、入力の辺リストと構造を保存する。
- `trials.jsonl` に個々の計測、頂点ごとの階層、求解ごとの終了状態と取得できた目的値・下界を保存する。
- `paired.csv` に同じ入力の3方式を並べ、`summary.csv` に構造別の完走数・階層差・時間を集計する。
- `paired_layers.png` と `layer_counts_and_runtime.png` は比較図。`representative_drawings.png` と `drawings/` は保存した階層に基づく完成図。

## 時間上限なしの追試と辺の長さ

前回と同じ59入力と3方式を使い、求解と1ケースの時間上限を外す。Gurobiのライセンス・スレッド数・Seed・MIPGap、各方式の反復数、入力順、最適性の判定は前回と同じ。入力リストを前回の `inputs.jsonl` と照合する。前回の未完走4件で最小階層数が確定するか、階層の短縮と辺の短縮が同時に起こるかを調べる。

辺の単位は隣接階層1個分。同じ元の有向辺を各方式で1回ずつ評価する。相互辺は両方向をそれぞれ含める。

- 端点の絶対階層差は3方式で `abs(rank[v] - rank[u])`。提案法では境界の切り方で変わるので、実際の進行階層数も別に集計する。
- 進行階層数はDAG法で絶対差、提案法で `rank[v] - rank[u] + L * wrap[u,v]`。ここで `L` は周期の階層数、`wrap` は割当時の折返しフラグ。この値は境界を1回またぐ辺の階層方向の進行を数える。
- `edge_spans.csv` に、元の各辺の両端の階層、絶対階層差、進行階層数、提案法の折返しフラグを記録する。`paired.csv` と `summary.csv` にグラフ内平均・最大、入力ごとの平均差の中央値、短縮・同値・増加の件数を保存する。`edge_span_comparison.png` に両方の定義による平均差を示す。

```sh
PYTHONHASHSEED=0 PYTHONPATH=src MPLBACKEND=Agg MPLCONFIGDIR=/private/tmp/torus-layout-mpl \
  ./theme2026-saku/bin/python experiments/compare_cyclic_layer_assignment.py \
  --no-time-limits --output output/cyclic_layer_assignment_unlimited_rerun
```

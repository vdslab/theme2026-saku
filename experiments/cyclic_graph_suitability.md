# 有向閉路を持つ入力に対するトーラス階層描画の適性

トーラス描画に適した入力と、その適性を示す評価指標を調べる。方向の一貫性と引き換えに生じる境界通過、交差、層数、辺長、実行時間を、同じ有向グラフを描いた Graphviz dot とリポジトリ内の Bachmaier 型放射描画で比較する。

## 入力

| 生成族 | 構造 |
| --- | --- |
| 一般ランダム | ランダムな木に有向辺を加える。閉路を持つ弱連結入力に限定する |
| SCC 連鎖 | 内部に有向閉路を持つ 2 または 6 ブロックを作る。ブロック間は前方のみに接続する |
| 長い閉路を埋め込んだランダム | 頂点の 60%、85%、または 100% を通る有向閉路を置き、残りの頂点とランダムな辺を加える |
| 円環方向 WS | Watts–Strogatz の各無向辺を円環の短い時計回り方向に向ける |
| ランダム方向 WS | 同一の WS 骨格と頂点ラベルで、独立に辺方向を選ぶ。閉路が生じる向きを採用する |

全入力は弱連結、自己ループ・平行辺なし、少なくとも 1 個の有向閉路あり。辺数は 2n または 4n。頂点ラベルと辺順を乱数で入れ替える。WS は p=0, 0.05, 0.15, 0.35, 0.7 を巡回させる。円環方向 WS が DAG になる骨格は再生成する。選び直し回数を保存する。

探索は 20・50・100 頂点で各 10 シード、追試は 20・50 頂点で未使用の各 5 シード、規模比較は 200・350・500 頂点で各 2 シード。20・50 頂点の全生成族から事前指定の 2 シード・疎な入力で工程アブレーションを行う。12 頂点で全生成族の二分探索と昇順探索を照合する。探索と追試、規模比較のパラメータとシードを保存する。

入力ごとに SCC サイズ、相互辺、無向クラスタ係数、発見できた最長の単純有向閉路を記録する。閉路長は存在を確認できた下界で、SCC サイズは上界。埋め込み時の既知の閉路も下界に含める。WS の同一骨格ペアで、向きを変えたとき提案手法と各対照法の差がどれだけ動くかを測る。

## 指標と判定

- 元辺中心線の幾何交差、交差辺対、重なり辺対。元の全辺を保持することと、階層進行方向に逆らう元辺の数を調べる。dot の同順位も併記する。
- 実際に元頂点が入る層数を比較する。トーラスではモデル層数と元頂点の占有層数を別に保存する。dot では左から右の配置座標で異なる列を数える。
- 元辺のネイティブ座標上の長さと、比較可能な無次元量として表示領域の対角長あたりの平均辺長を測る。トーラスは基本領域、対照法は中心線の外接矩形。トーラスの境界通過は左右・上下、元辺数・延べ回数を保存する。
- 時間は単ケースの配置計算壁時計で、評価、作図、入力生成を含まない。Graphviz の起動と JSON 出力は含む。並行数、求解時間、打ち切り、最終ステータスを記録する。
- 同一入力での差の中央値、勝・同・負、対応件数、95% bootstrap 区間を示す。主比較は層探索と階層割当を確定できた完成図。未証明でも妥当な完成図は参考値に含める。完走率・失敗は全対象を分母とする。尺度を統合した順位は作らない。
- 仮説候補は、円環方向 WS で左右境界通過のコストが小さいこと、同一骨格のランダム方向化でこの効果が弱まること、交差・層数・辺長のいずれかで対照法と競合できること。追試は同じ指標と比較方向で確認する。

## 手法と求解

トーラスは階層数二分探索、固定階層数・周回数での二乗スパン最小化（既定の `diff_square`。線形制約と二次目的を持つ整数計画）、Global Sifting（5ラウンド上限）、同時境界 DP、分割なし Block BK。既定の境界フォールバックを記録する。探索候補と階層割当を計測し、打ち切り時のみ同じモデルの時間上限を延長して再求解する。ソルバーの種は 0、1 モデル 1 スレッド。候補の根拠を監査し、未確定の判定を通った描画は参考値として保存する。上限層数のモデルは適格入力に構成的な実行可能解があるため、そこでの実行不能はモデルまたは実装を調査する。エラーは Gurobi の番号と発生工程を記録し、環境・ライセンス、求解、実装、外部プロセスの打ち切りを区別する。

アブレーションは探索で選んだ割当、移動なし sifting、DPなしで UNWIND を維持、同じ埋め込みでの通常 BK を比較する。線形探索は小規模で層数・周回数の照合に使う。

小規模スモークの後に本実行し、中央値に近い WS、同一骨格の向き違い、交差の不利が大きいケースを代表図にする。図は元の矢印、端点、境界の連続を直接確認する。

## 追加の対照実験

同一 WS 骨格の向き違いでは、確認できる有向閉路の長さも変わる。そこで、円環の隣接辺で作る長さ n の有向閉路を両条件に固定する。近傍の残りの無向辺だけを確率 0.1 または 0.3 で張り替え、同じ骨格の上でその残りの辺を円環方向に揃える条件とランダムに向ける条件を比較する。20・50 頂点、各 2 密度、各 4 シードの16ペア。全入力で最長閉路長と最大 SCC はともに n と確定する。交差・辺長・境界通過の対応差を見る。

## 再実行

リポジトリルートで環境変数を設定してから実行する。出力先には新規ディレクトリを使う。同じ設定とソースで再実行すると完了マーカーがある試行を再利用する。

```sh
export PYTHONPATH=src MPLBACKEND=Agg MPLCONFIGDIR=/private/tmp/torus-layout-mpl
./theme2026-saku/bin/python experiments/run_cyclic_graph_suitability.py \
  output/cyclic_suitability_replay --cohort explore confirm scale oracle \
  --jobs 8 --solve-seconds 6 --extend-seconds 30 --case-seconds 360
./theme2026-saku/bin/python experiments/run_cyclic_graph_cycle_control.py \
  output/cyclic_suitability_replay/cycle_control --jobs 2
./theme2026-saku/bin/python experiments/summarize_cyclic_graph_suitability.py \
  output/cyclic_suitability_replay
./theme2026-saku/bin/python experiments/summarize_cyclic_graph_suitability.py \
  output/cyclic_suitability_replay/cycle_control
./theme2026-saku/bin/python experiments/plot_cyclic_graph_suitability.py \
  output/cyclic_suitability_replay
```

`inputs.jsonl` に各入力と閉路の証拠、`rows.jsonl` にケースごとの結果、`solver.jsonl` に個別モデルと再求解の記録がある。`paired.csv` は対応ペア、`winners.csv` は3手法の指標別最小値、`ws_orientation.csv` は同一骨格の差の差。比較時は、交差を計測できた件数と求解を確定できた件数を `completion.csv` で確認する。実行中の部分集計は `--partial`。レポートには実行ログと、実数値と照合した代表図を添える。

長時間での再計測は、50頂点・辺数4nで暫定解なしの時間切れが先に確認された4生成族の代表と、500頂点・辺数2nの円環方向WS 2入力を対象にした。主比較の結果を保ち、高い上限でどこまで解けるかを別表で示す。

```sh
./theme2026-saku/bin/python experiments/run_cyclic_graph_suitability.py \
  output/cyclic_suitability_replay/long_budget --cohort explore scale --methods torus \
  --jobs 1 --solve-seconds 20 --extend-seconds 150 --case-seconds 900 \
  --case-id explore-random-50-4-1 --case-id explore-planted_cycle-50-4-2 \
  --case-id explore-ws_random-50-4-3 --case-id explore-scc_chain-50-4-6 \
  --case-id scale-ws_ring-500-2-200 --case-id scale-ws_ring-500-2-201
```

張り替えあり500頂点の長時間試行で worker 上限に達した後、モデル単位の上限を同じにして worker だけを延長した再試行も記録する。

```sh
./theme2026-saku/bin/python experiments/run_cyclic_graph_suitability.py \
  output/cyclic_suitability_replay/wall_budget --cohort scale --methods torus \
  --jobs 1 --solve-seconds 20 --extend-seconds 150 --case-seconds 2400 \
  --case-id scale-ws_ring-500-2-201
```

SCC連鎖350頂点で階層割当が `INFEASIBLE` を返したケースは、元の探索履歴から固定層数・周回数を取り出し、線形の実行可能性、元の二次目的、前処理無効、検証済み割当を固定した二次モデルを照合する。診断の設定は本比較に適用しない。

```sh
./theme2026-saku/bin/python experiments/diagnose_cyclic_graph_infeasibility.py \
  output/cyclic_suitability_replay scale-scc_chain-350-4-200 \
  output/cyclic_suitability_replay/infeasibility_diagnostic.jsonl
./theme2026-saku/bin/python experiments/diagnose_cyclic_graph_infeasibility.py \
  output/cyclic_suitability_replay scale-scc_chain-350-4-200 \
  output/cyclic_suitability_replay/infeasibility_witness.jsonl --recover-wrap-witness
```

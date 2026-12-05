# 円筒とトーラスの完成図比較

## 問いと入力

階層方向を周期化したまま、層内方向も周期化すると、完成図の幾何交差と境界通過がどう変わるかを測る。24入力は [先行の別シード集合](https://vdslab.esa.io/posts/9371) の confirm から、円環方向WS、ランダム方向WS、SCC連鎖の各族で20・50頂点、2n・4n辺、seed 100・101を抽出する。入力の成否や交差数による追加選別は行わない。先行の出力に保存された階層と折返し辺を再利用する。層割当が保存されていない場合は既定の階層割当を再実行し、制約検査を満たす解を使う。最適性の確定状況を記録する。

実データは Transport for London の公開APIが返す Circle線と Hammersmith & City線の outbound 停車順を用いる。Circle線は Hammersmith から Edgware Road を経て同駅に戻る方向を含む。両路線について通常運行の停車列の隣接対を有向辺とし、同一の停車ID間の同方向辺は1本にまとめる。両方向の運行や乗換辺を追加しない。Circle線の Edgware Road 発着の閉路を図で強調し、2線の停車順が分岐する駅と最初の行先を記録する。2026年12月6日に取得。出典は [Circle線](https://api.tfl.gov.uk/Line/circle/Route/Sequence/outbound) と [Hammersmith & City線](https://api.tfl.gov.uk/Line/hammersmith-city/Route/Sequence/outbound)。図は停車順グラフを示す。Powered by TfL Open Data. [データ利用条件](https://tfl.gov.uk/corporate/terms-and-conditions/transport-data-service)

## 比較条件と指標

- 円筒とトーラスは階層割当・分割グラフ・円形重心初期化・Global Sifting の5周上限・分割なしBlock BKを共有する。円筒は上下方向の巻き数を0に固定して sifting を行う。上下の切れ目と共通巻きの調整は適用しない。左右境界の接続は保持する。この円筒条件は既存実装の自由度を制限した対照であり、Bachmaierらの実装を再現するものではない。
- トーラスは同時境界DPと既定の legacy 再試行を含む現行パイプラインを通す。TfLには Graphviz dot の左から右の折れ線指定も追加する。
- 完走ペアで元辺の中心線の幾何交差（横断イベント）、上下・左右別の通過元辺数、延べ通過回数、折れ、面積、配置時間を比較する。正の階層進行は単位スパンおよび最終のリフト上で検査する。円筒の上下通過が0で、ペアの左右をまたぐ同一元辺が保存されることを検査する。埋め込み交差も控える。TfLでは注目する閉路上に限定した逆進と境界通過も集計する。
- 層割当再計算は Gurobi WLS・1モデル1スレッド・種0、モデルごとに60秒。円筒・トーラスは座標と幾何評価を含め各300秒の壁時計上限。dotは30秒。結果表には未完走と停止工程を残す。円筒・トーラスの比較時間は共有した前段を除く。比較順は交互にする。
- 完走の分母は各入力族の8件。幾何交差の減少・同数・増加、差の中央値、追加された上下通過の割合、legacyへの切替件数を示す。入力族をまたいだ単一平均で一般化しない。図として全完走ペアの分布、符号別で絶対差が中位の例、実データの3方式、規模別の完走状況を出す。表示枠の周辺に周期方向の続きだけを示す。実データは同じ閉路と駅番号を使う。

## 再実行

リポジトリルートで実行する。保存済みの入力と共有割当を使えば、描画比較をソルバーなしで再生できる。計測時間は再実行環境に依存する。

```sh
MPLBACKEND=Agg MPLCONFIGDIR=/private/tmp/torus-layout-mpl PYTHONPATH=src PYTHONHASHSEED=0 \
  ./theme2026-saku/bin/python experiments/run_cylinder_torus_comparison.py \
  output/cylinder_torus_comparison_20261206/inputs.jsonl \
  output/cylinder_torus_replay --assignments output/cylinder_torus_comparison_20261206/assignments.jsonl
```

新しい入力ファイルを抽出する場合は、先行実験コミット `5ee4795f` の
`output/cyclic_graph_suitability_20261205/{inputs,rows}.jsonl` と、上記TfL APIの2応答を
取得し、順にファイルパスを渡す。API応答のSHA-256は今回の `inputs.jsonl` の実データ行にある。
今後取得する停車列は運行変更によって変わりうる。

```sh
./theme2026-saku/bin/python experiments/prepare_cylinder_torus_inputs.py \
  /private/tmp/prior_inputs.jsonl /private/tmp/prior_rows.jsonl \
  /private/tmp/tfl-circle.json /private/tmp/tfl-hammersmith-city.json \
  /private/tmp/cylinder-torus-inputs.jsonl \
  --scale-output /private/tmp/cylinder-torus-archived-scaling.csv
```

`archived_scaling.csv` は旧465入力の全試行を規模・入力集合・構造・辺密度で集計した表。
`last_stage` は旧ワーカーが最後に記録した工程で、工程終了直後の打ち切りを含む。
新規比較の完走は `results.csv` に、完成ペアの差は `paired.csv` に、先行測定のトーラスと
同じ割当を使った場合の幾何交差差は `archived_delta_crossings` に残す。

層調整で暫定解なしとなった1件は `--warm-start` を使い、同じ階層探索が得た実行可能割当を
二乗スパンモデルの初期解に渡した。補足試行を再計算するには、WLSを使用できる環境で実行する。

```sh
MPLBACKEND=Agg MPLCONFIGDIR=/private/tmp/torus-layout-mpl PYTHONPATH=src PYTHONHASHSEED=0 \
  ./theme2026-saku/bin/python experiments/run_cylinder_torus_comparison.py \
  output/cylinder_torus_comparison_20261206/inputs.jsonl \
  output/cylinder_torus_warm_replay --workers 1 --case confirm-scc_chain-50-4-100 --warm-start
```

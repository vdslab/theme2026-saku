# 実データのトーラス階層描画適性

- 問い。元の向きを保った閉路ありの実データで、境界を含めて構造を追える完成図がどのくらい得られるか。疎で、循環が少数の部分に収まる入力ほど、階層方向をそろえながら交差を抑えやすいと予想する。
- 入力。階層描画の定番 AT&T／North と Graphviz Gallery、実世界の有向ネットワークを複数収録する Netzschleuder、食物網の AquaNet を照合する。North の既取得標本は先行試験とつなぐ対照。同一アーカイブの時点違い・同一系列は独立標本とみなさない。Graphviz の実測由来の例、系譜、システムモデルを分ける。無向の Rome 版、合成の RandDAG、email-Eu-core は対象外。
- 前処理。多重辺は同じ向きの1本にまとめ、自己ループを除去し、最大弱連結成分を採用する。同点は元ID順。重み・符号・表示属性は配布元で参照できる。描画は無重みとする。成分選択以外に辺の間引き、方向反転、頂点抽出を行わない。WCC の元頂点保持率と除去件数を記録する。入力順を確定し、図中は 0 始まりの匿名 ID を使う。Netzschleuder のダウンロードはカタログ時点で 6–75 頂点、max(220, 4n) 辺以下の有向グラフに限る。
- 事前選別。実用的な完成図の探索として、前処理後 6–65 頂点、105 辺以下、m/n ≤ 3 を候補にする。これは描画不可の理論判定ではない。入力実態・走査対象数・除外理由を残す。全件の生データ配布条件は異なるので、取得元・入力名・SHA-256 を保存し、可能なものは参照先から再取得する。
- 比較。提案手法は現行の既定パイプライン。比較は同一入力で Graphviz dot（左右方向、折れ線）。ローカル Gurobi、1スレッド、seed 0、各求解 8 秒、1ケース壁時計 65 秒。探索サブ問題の終了状態を記録し、未確定を最適と扱わない。dot の実行には 8 秒の上限。別条件の再試行は別記録にする。
- 指標。入力の n/m・密度・最大SCC・相互辺数・無向投影のコア数、層数・折返し元辺・ダミー・層幅、埋め込み交差、完成図の横断交差・接触・重複・曲がり・長さ、左右／上下の境界の元辺本数・分割線分本数・通過回数、方向逆行、実行時間とステータスを保存する。生の長さは座標単位が手法間で異なるので、比較には枠対角長で割った値を使う。交差/辺は混み具合を表す指標で、理論上の下限や視認性尺度ではない。
- 判定。図版候補の一次条件は、完走、完成図の交差/元辺 ≤ 0.75、重複辺対/元辺 ≤ 0.05、いずれかの境界を通る元辺の割合 ≤ 0.35。閉路ありと DAG を分ける。前者では dot の逆行・同層辺も併記する。画像で対向辺の接続、ラベル、局所的な重なりを確認して代表例を決める。基準外・座標失敗・タイムアウトも集計に残す。

## 再実行

リポジトリルートで次を実行する。Graphviz の `dot` が PATH に必要。Gurobi はローカルライセンスを使用する。出力先に新しい実行 ID を指定する。

```sh
export PYTHONPATH=src MPLBACKEND=Agg MPLCONFIGDIR=/private/tmp/torus-layout-mpl
./theme2026-saku/bin/python experiments/fetch_real_graph_benchmarks.py \
  --cache /private/tmp/saku-real-sources
./theme2026-saku/bin/python experiments/run_real_graph_benchmarks.py \
  --cache /private/tmp/saku-real-sources \
  --output output/real_graph_benchmarks_rerun --jobs 4
./theme2026-saku/bin/python experiments/plot_real_graph_benchmarks.py \
  output/real_graph_benchmarks_rerun
```

公開配布元への接続が必要なのは取得コマンドのみ。取得済み North と Sampson はリポジトリの先行実験から読み込む。元データと頂点対応表は配布元を参照する。結果の読み方は次の通り。

- `candidates.jsonl` は配布元・選別理由・ハッシュとトポロジーの要約。
- `scores.csv` は全実行ケースの入力・提案手法・dot 指標。境界の `edges` は元辺、`segments` は分割線分、`events` は通過回数。
- `cases/` は同じ ID で照合できる両方の PNG と求解トレース。dot の頂点ラベルの接頭辞 `n` はトーラスの数値ラベルに対応する。トーラス図の薄い灰色は隣接タイル。
- `settings.json` は実行の上限、版、ライセンス。Gurobi の 2 は OPTIMAL、3 は INFEASIBLE。層数探索では実行不能な層数を試す。

## 2026-12-08 更新：新既定仕様（`diff`＋warm start）での4手法比較（83件）

- **比較対象**: 上記の公開実グラフ 82 件に TfL ロンドン地下鉄停車順グラフ（`tfl-circle-hammersmith-city-outbound`、47頂点・47辺）を加えた計 **83件**（閉路あり 44件・DAG 39件）に対し、新既定の `torus`（`diff`＋warm start、Global Sifting 5R、`joint`、分割なし Block BK）、`cylinder`（`torus` と同一階層で上下巻き数 0 固定）、`dot`、`radial` の4手法を逐次実行で比較する。
- **計算予算**: Gurobi 13.0.0 WLS、1スレッド、Seed 0、MIPGap 0、1モデル 10秒、ケース上限 120秒。
- **出力先**: `output/real_graph_benchmarks_20261208/`。

```sh
PYTHONHASHSEED=0 PYTHONPATH=src:experiments MPLBACKEND=Agg MPLCONFIGDIR=/tmp/torus-layout-mpl \
  ./theme2026-saku/bin/python experiments/run_real_graph_four_methods.py \
  --cache /private/tmp/saku-real-sources \
  --output output/real_graph_benchmarks_20261208
```

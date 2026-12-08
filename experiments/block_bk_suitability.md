# トーラス階層描画における Block BK の適性

## 問いと入力

分割なし Block BK はダミー列に共通の層内座標を与える。円環方向の進行と境界処理を維持したまま、ダミー間の整列が元辺全体の直線性を改善するか、折れが端へ集中するか、面積・時間・完走率にどう影響するかを調べる。

- 主対象は、前回の有向閉路グラフの実験から階層割当を復元できる285入力。一般ランダム、SCC連鎖、長い有向閉路を埋め込んだランダム、円環方向WS、ランダム方向WSの5族、12・20・50頂点、辺数は頂点数の2倍または4倍。前回の求解保証も記録する。前回のコードと結果はコミット `5ee4795f8573fbafb55d2e4aaf0a490d591ece31` から読む。
- 公開データは工程アブレーションの Sampson 3時点、UKfaculty と macaque の誘導部分グラフ各4件を再利用する。同一ネットワークの部分グラフや時点の依存を考慮し、生成入力とは別に示す。
- 大規模の補足は、前回の100頂点で完走した疎な各生成族から1件ずつ、200頂点で規則的な円環方向WSと張り替えありの円環方向WS各1件、350・500頂点の規則的な円環方向WS各1件。ケース ID は実行コードに固定する。保存されていない階層割当を事前に求解し、2方式に同じ割当を使う。100頂点以上の結果は大規模全体の代表値として集計しない。

## 比較条件

通常BKはリポジトリの4方向の Brandes–Köpf 配置と周期間隔の補正（`brandes_koepf`）。Block BK は既定の分割なし（`brandes_koepf_blocks_unsplit`）。同じグラフ、同じ階層割当、ダミー挿入、Global Sifting の出力を共有する。

1. **共通の joint 埋め込み。** 同時境界DPの同じ層内順序と巻き数を両方式に渡す。配置できなかったケースを残す。分割なしが層内順序制約の循環で失敗したとき、同じ埋め込みで分割ありのBlock BKを補助的に試す。
2. **共通の採用埋め込み。** 分割なしBlock BKの通常の経路で採用した埋め込みに、通常BKも適用する。joint が成立したケースでは比較1の計測を再利用する。従来の境界処理へ切り替えたケースでは、その影響を含めずに座標法の差を読める。
3. **通常のパイプライン。** 通常BKは joint。Block BKは joint と、通常パイプラインと同じ条件での legacy への切り替えを許す。最終図の比較と完走率を示す。Global Sifting は決定的なので候補間で再利用し、座標工程と共有前処理の時間を個別に記録する。通常のパイプラインと出力を照合する。

## 指標と判断

- 主指標は、ダミーを含む元辺の1度超の折れ数、長辺1本あたり累積折れ角、長辺ごとの最大折れ角の90パーセンタイル、45度以上の折れ数、長辺の経路長 / リフト上の端点間直線距離。長辺はダミーを1頂点以上持つ元辺。先頭・末尾のダミーと内部ダミーの折れを別に数える。ダミー間の水平率は手法の動作確認にも用いる。
- 交差・交差辺対・重なり辺対、左右・上下の境界を通る元辺数、最小間隔1での全元辺長、枠の対角長で正規化した平均辺長、基本領域面積・周期・縦横比、座標工程の時間、配置エラーを記録する。座標は層順序・最小周期間隔・描画領域と元辺方向を検査する。
- 入力ごとの対応差と変化方向、95% bootstrap 区間を報告する。グラフ族・頂点数の内訳とダミー列の長さによる内訳を示す。実グラフの3ネットワークは個別に扱う。p=0の円環WSの同じ骨格はbootstrapでひとまとめにする。絶対差と面積・辺長の比、角度と面積の同時改善件数を併記する。実用上の面積上限は指定がないので、20%、50%、100%の拡大範囲で何件が該当するかを示し、いずれかを採用の必須条件にはしない。
- 折れ数の改善が累積角・鋭い折れ・直線性でも確認でき、交差や境界通過への影響が小さく、配置が安定する条件で採用を支持できるかを見る。面積と辺長が増える場合は用途に応じた結論にする。読解時間や正答率は評価対象外。
- 典型的な折れ削減例と、端の折れや面積の増加が目立つ例を、同じ単位長・境界帯付きで比較する。従来境界への切り替えの代表も確認する。

1 workerあたりの壁時計上限は360秒。主比較の座標工程は各方式の壁時計を5回計測し中央値を使う。大規模の階層割当のみWLS、1スレッド、種0、各モデル30秒を上限とする。計測の途中で失敗してもそれまでの結果を残し、完走率の分母に含める。

## 縦周期を揃えた対照

通常BKの周期上限をBlock BKと同じ値にし、周期を広げるだけで角度の改善がどこまで得られるかを確認する。探索組の20頂点、5生成族、辺数2n・4n、シード0・1の20件を先に選ぶ。全条件で同じ層内順序・巻き数を使う。既定周期の通常BK、周期を揃えた通常BK、Block BKの3条件で折れ数・累積折れ角・辺長・制約成立を確認する。通常パイプラインには手を加えない。

## 再実行

リポジトリルートで次を実行する。出力先は未作成ディレクトリを指定する。前回の Git コミットがローカルにある場合は生成設定と保存済み階層割当をそこから読む。

```sh
export PYTHONPATH=src PYTHONHASHSEED=0 MPLBACKEND=Agg MPLCONFIGDIR=/private/tmp/torus-layout-mpl
./theme2026-saku/bin/python experiments/run_block_bk_study.py output/block_bk_replay --phase main --jobs 7
./theme2026-saku/bin/python experiments/run_block_bk_study.py output/block_bk_replay_large_inputs --phase prepare --jobs 3
./theme2026-saku/bin/python experiments/run_block_bk_study.py output/block_bk_replay_large --phase large \
  --prepared output/block_bk_replay_large_inputs --jobs 3
./theme2026-saku/bin/python experiments/run_block_bk_period_probe.py output/block_bk_replay/inputs.jsonl \
  output/block_bk_replay_period --jobs 3
./theme2026-saku/bin/python experiments/summarize_block_bk_study.py output/block_bk_replay --large output/block_bk_replay_large
./theme2026-saku/bin/python experiments/plot_block_bk_study.py output/block_bk_replay
```

`records.jsonl` に各埋め込み・方式の計測値、`paired.csv` にケースごとの対応差、`summary.csv` に集計、`tradeoffs.csv` に成立件数と面積条件ごとの改善件数を保存する。大規模の階層割当の再取得結果は `_large_inputs`、大規模での作図比較は `_large`、周期を揃えた対照は `_period` に置く。

階層割当込みの `inputs.jsonl` を指定すると、以前のコミットやGurobiを使わずに座標比較を再実行できる。

```sh
./theme2026-saku/bin/python experiments/run_block_bk_study.py output/block_bk_replay \
  --input-manifest output/block_bk_suitability_20261205/inputs.jsonl --jobs 7
./theme2026-saku/bin/python experiments/run_block_bk_study.py output/block_bk_replay_large \
  --phase large --input-manifest output/block_bk_suitability_20261205_large/inputs.jsonl --jobs 3
```

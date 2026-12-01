# Graphviz dotを基準とする階層描画比較

通常の階層描画はGraphviz dotを用い、トーラスと放射型の対応差をdot基準で集計する。
`framework` グループはdotを既定で実行し、実行ファイルが見つからない場合は入力生成前にエラーを返す。
実行ファイルは `--dot` で指定でき、設定にバージョンを記録する。

## 変更方針と検証条件

- 自作平面描画とその比較条件を除き、トーラス・放射型・dotの比較に揃える。
- DAGの始点からの最長距離による層割当は、巻き数上下界と固定階層実験用の共通処理とする。
- 元の有向辺と重複辺をdotの経路に保持し、トーラスとの差を同じ入力上で計測する。
- トーラス・放射型・dotの計算結果は固定入力で照合し、境界接続と矢印は画像でも確認する。

## 確認結果

Graphvizは `dot - graphviz version 16.1.1 (20261108.1752)`。
[コミット前検査](check_before_commit.log) は **1,480 passed**。Python構文検査も通過した。
Ruffは環境に未導入のため規定どおり省略した。残る実験55入口のimportも確認済み。
全体比較はDAGとrandomの6頂点入力に5条件ずつ、計10行が正常終了した。
記録した方式は `torus`・`radial`・`dot`・円筒対照・境界処理なし対照。
`torus`・`radial`・`dot` の `baseline` はすべて `dot` である。
DAG層割当と巻き数の追試も各4行が正常終了した。

`framework/`・`dag/`・`winding/` に入力・測定行・設定を保存した。
重複する集計CSVは保存せず、測定行から再生成する。
`framework_report.html` はdotとの対応差と完走数を表示する比較セクション、
`examples/` は同じ入力のトーラス・放射型・dotを並べた図である。

## 描画の回帰確認

8頂点、cyclic、2閉路、追加辺確率0.1、seed 3・42。
トーラスの設定は既定値、求解はローカルGurobiを使った。
`before/` と `after/` は、時間を除く指標とPNGの寸法・画素が完全に一致した。
基準のソースはコミット `f23c6401682d3a33e1a6704353b7ee424066ddb2`。
画像を開き、トーラスの対向境界の接続、放射型の長辺、dotの矢印と接続先を確認した。

| seed | トーラスの幾何交差 | 放射型の幾何交差 | dotの幾何交差 |
| --- | --- | --- | --- |
| 3 | 0 | 0 | 0 |
| 42 | 0 | 0 | 1 |

![seed 3](after/seed_3.png)

![seed 42](after/seed_42.png)

## 再実行

```sh
PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg MPLCONFIGDIR=/private/tmp/torus-layout-mpl PYTHONPATH=src:experiments \
  ./theme2026-saku/bin/python output/dot_baseline_20261201/verify.py output/new_dot_check

./theme2026-saku/bin/python experiments/run_torus_study.py framework \
  --profile quick --limit 2 --sizes 6 --densities 2 --seed-count 1 \
  --local-license --output output/new_framework_check

./theme2026-saku/bin/python experiments/run_torus_validation.py dag_large \
  --limit 1 --output output/new_dag_check
```

これは構成変更の動作確認であり、手法間の品質の一般的な優劣を示す実験ではない。

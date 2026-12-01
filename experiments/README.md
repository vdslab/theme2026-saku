# 実験スクリプト

## 現行の入口

リポジトリルートで `./theme2026-saku/bin/python` を使う。
実験計画は [experiment_plan.md](../documents/experiment_plan.md)、
追試の条件は [experiment_validation.md](../documents/experiment_validation.md) を参照する。

| 入口 | 用途 |
| --- | --- |
| `run_torus_study.py` | トーラスとGraphviz dot・放射型・外部ツールの比較 |
| `run_torus_validation.py` | 境界・座標・探索・規模・公開入力の追試 |
| `torus_study/` | 入力、共通評価器、工程別の検証 |
| `audit_*`・`check_*`・`oracle_*` | 監査、独立した列挙との照合 |
| `compare_*`・`evaluate_*` | 個別の現行方式の比較 |
| `report_*`・`summarize_*`・`plot_*` | 保存済みデータの集計と図の再生成 |

```sh
./theme2026-saku/bin/python experiments/run_torus_study.py coordinates \
  --profile quick --limit 1 --local-license --output output/new_coordinate_check
./theme2026-saku/bin/python experiments/run_torus_validation.py --help
```

出力先には新しいディレクトリを指定する。`framework` グループはGraphviz dotを既定で実行し、
トーラス・放射型の比較基準をdotに揃える。`--dot` で実行ファイルを指定できる。
実行ファイルが見つからない場合は、実験を開始する前にエラーを返す。

## 条件と検証

座標比較の基準は `bk_blocks_unsplit`、通常BKは `bk_no_smooth` として記録する。
座標比較は変位のL1・二乗和、ダミー頂点での曲がり二乗和、最大変位、被覆上の総辺長も記録する。
これらは辺重みを掛けない指標で、`coordinate_l1`・`coordinate_l2`・`coordinate_bend2`・
`coordinate_max_displacement`・`coordinate_lifted_length` に保存する。
曲がり罰則付きQPは `qp_bend_1` として同じ入力・埋め込みで比較する。
設定は `settings.json`、入力は `inputs.jsonl`、測定結果は `rows.jsonl` に保存する。

生成器の再現性は `src/generator/tests/fixtures/seeded_graphs.json` の45入力、
ダミー挿入は `src/torus_layout/tests/fixtures/subdivision_cases.json` の6ケースで確認する。

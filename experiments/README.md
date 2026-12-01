# 実験スクリプト

## 現行の入口

リポジトリルートで `./theme2026-saku/bin/python` を使う。
実験計画は [experiment_plan.md](../documents/experiment_plan.md)、
追試の条件は [experiment_validation.md](../documents/experiment_validation.md) を参照する。

| 入口 | 用途 |
| --- | --- |
| `run_torus_study.py` | 現行工程と杉山・放射型・外部ツールの比較 |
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

出力先には新しいディレクトリを指定する。現行の `seam_method="legacy"` は
現行パッケージ内の切れ目DPを指し、旧トーラス実装とは独立している。

## 廃止した実験

2026-12-01に旧トーラス実装を撤去した。以下の旧版専用スクリプトも廃止した。

- `benchmark_step2_by_node_count.py`
- `evaluate_layer_count_search.py`、`evaluate_crossing_reduction.py`、`evaluate_framework_crossings.py`
- `evaluate_node_front_back_balance.py`、`evaluate_three_node_path_balance.py`
- `evaluate_rotation_geometry.py`、`evaluate_pipeline_runtime.py`
- `evaluate_torus_framework_ablation.py`、`generate_framework_ablation_drawings.py`
- `evaluate_torus_sweep_direction.py`、`evaluate_torus_sweep_ws100.py`
- `plot_experiment_results.py` と `plot_pipeline_runtime_{by_edges,dotplot,log,representative_stacked}.py`

保存済みの `output/` と `logs/` はそのまま維持する。
旧コードと旧条件を再現するときは
[削除前コミット 52f41042](https://github.com/vdslab/theme2026-saku/tree/52f410429a0c097128def3fb13bd643f724157e8)
のコード・依存環境・入力・設定を使う。集計スクリプトは保存済み旧データの読み込みを引き続きサポートする。

新規実行では旧ダミー挿入との速度比較と旧座標平滑化を実施しない。
`run_torus_study.py` の設定版は `4`。座標比較の基準は `bk_blocks_unsplit`、
通常BKは `bk_no_smooth` のまま区別する。追試の `bk_k4`・`bk_k10` は廃止し、
交差監査の通常BKは `bk_no_smooth` と記録する。旧方式のラベルで現行結果を代用しない。
ダミー挿入の追試は `indexed_current` と `explicit_empty_layers` を記録し、
単位スパン・連続経路・ダミー数を検証する。

生成入力の順序は `src/generator/tests/fixtures/seeded_graphs.json` の45入力で、
旧版移行時のダミー挿入は `src/torus_layout/tests/fixtures/subdivision_cases.json` の6ケースで確認する。

# 実験の再実行と結果の索引

計測値・結果の解釈・実施時点の制約は [esaの実験記録](https://vdslab.esa.io/posts/9310) に集約した。
入力・設定・求解状態・測定値・代表図は `output/` に保存する。
現在の手法は [研究概要](research_overview.md)、比較時の注意は [研究上の判断](research_history.md) を参照する。

## 比較条件

- 同じ元頂点・有向辺をトーラス、Graphviz dot、放射型へ渡す。
- 階層割当、sifting、境界処理、座標割当を個別に比較する場合は、他の工程を固定する。
- 埋め込み交差と幾何交差、通過線分と通過元辺・回数、総辺長と周期を分けて測る。
- 時間切れ・実行不能・ライセンス上限を分母に残し、最適性が確認された結果と暫定解を区別する。
- 公開データの部分グラフを、独立なネットワークの反復として数えない。

## 再実行と再開

リポジトリルートでプロジェクトのPythonを使い、出力先には未作成のディレクトリを指定する。
通常のライセンス設定は [Gurobi](gurobi.md)、比較条件と画像確認は [研究開発の進め方](research_workflow.md) に従う。

```sh
PYTHONPATH=src ./theme2026-saku/bin/python experiments/run_torus_study.py framework --profile quick --limit 2 --local-license --output output/new_framework
PYTHONPATH=src ./theme2026-saku/bin/python experiments/run_torus_study.py coordinates --profile quick --limit 2 --local-license --output output/new_coordinates
PYTHONPATH=src ./theme2026-saku/bin/python experiments/run_torus_validation.py --help
```

追試は `run_torus_validation.py GROUP --output NEW_DIRECTORY` で実行する。
入力選定・時間上限・再開条件は記録記事と保存先の `settings.json`・入力一覧を確認する。
固定階層や代替求解の実験を、既定パイプラインの完走結果と混同しない。
個別の再実行コマンドと計測条件は [esaの原文記録](https://vdslab.esa.io/posts/9310) を参照する。

## 保存済みの結果

- [torus_budget_holdout_20261126](../output/torus_budget_holdout_20261126/)
- [torus_budget_sweep_20261126](../output/torus_budget_sweep_20261126/)
- [torus_cached_long_20261126](../output/torus_cached_long_20261126/)
- [torus_check_limits_replay_20261126](../output/torus_check_limits_replay_20261126/)
- [torus_complete_20261120](../output/torus_complete_20261120/)
- [torus_dag_large_reuse_20261126](../output/torus_dag_large_reuse_20261126/)
- [torus_dag_square_cut_20261126](../output/torus_dag_square_cut_20261126/)
- [torus_delta_1000_20261126](../output/torus_delta_1000_20261126/)
- [torus_fixed_rank_rounds_20261126](../output/torus_fixed_rank_rounds_20261126/)
- [torus_fixed_rank_scaling_20261126](../output/torus_fixed_rank_scaling_20261126/)
- [torus_fixed_rank_sparse_20261126](../output/torus_fixed_rank_sparse_20261126/)
- [torus_fixed_rank_width_20261126](../output/torus_fixed_rank_width_20261126/)
- [torus_fixed_rank_width_geometry_20261126](../output/torus_fixed_rank_width_geometry_20261126/)
- [torus_fixed_rank_width_reverse_20261126](../output/torus_fixed_rank_width_reverse_20261126/)
- [torus_fixed_rank_width_variation_20261126](../output/torus_fixed_rank_width_variation_20261126/)
- [torus_goal_20261126](../output/torus_goal_20261126/)
- [torus_holdout_20261126](../output/torus_holdout_20261126/)
- [torus_incremental_large_20261126](../output/torus_incremental_large_20261126/)
- [torus_joint_stress_oracle_20261126](../output/torus_joint_stress_oracle_20261126/)
- [torus_large_budgeted_scoring_20261126](../output/torus_large_budgeted_scoring_20261126/)
- [torus_large_cached_scoring_20261126](../output/torus_large_cached_scoring_20261126/)
- [torus_large_geometry_20261126](../output/torus_large_geometry_20261126/)
- [torus_large_geometry_extended_20261126](../output/torus_large_geometry_extended_20261126/)
- [torus_large_graphviz_20261126](../output/torus_large_graphviz_20261126/)
- [torus_large_integer_scoring_20261126](../output/torus_large_integer_scoring_20261126/)
- [torus_large_local_winding_20261126](../output/torus_large_local_winding_20261126/)
- [torus_large_profile_20261126](../output/torus_large_profile_20261126/)
- [torus_large_vector_scoring_20261126](../output/torus_large_vector_scoring_20261126/)
- [torus_native_large_20261126](../output/torus_native_large_20261126/)
- [torus_public_restarts_20261126](../output/torus_public_restarts_20261126/)
- [torus_scc_compact_20261126](../output/torus_scc_compact_20261126/)
- [torus_scc_large_20261126](../output/torus_scc_large_20261126/)
- [torus_scc_square_cut_20261126](../output/torus_scc_square_cut_20261126/)
- [torus_scc_square_scaled_20261126](../output/torus_scc_square_scaled_20261126/)
- [torus_sifting_winding_oracle_20261126](../output/torus_sifting_winding_oracle_20261126/)
- [torus_square_20261126](../output/torus_square_20261126/)
- [torus_square_diagnosis_20261126](../output/torus_square_diagnosis_20261126/)
- [torus_square_holdout_20261126](../output/torus_square_holdout_20261126/)
- [torus_square_pipeline_20261126](../output/torus_square_pipeline_20261126/)
- [torus_square_pipeline_traced_20261126](../output/torus_square_pipeline_traced_20261126/)
- [torus_square_sifting_serial_20261126](../output/torus_square_sifting_serial_20261126/)
- [torus_winding_ablation_checked_20261126](../output/torus_winding_ablation_checked_20261126/)
- [torus_wrap_bounds_refine_20261126](../output/torus_wrap_bounds_refine_20261126/)
- [torus_wrap_bounds_short_cycles_20261126](../output/torus_wrap_bounds_short_cycles_20261126/)

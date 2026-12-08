# 論文用追加実験計画（2026-12-09）

既存実験（#9371〜#9419）を補完し、PacificVis 2027 VisNotes（最大6ページ）に必要な定量根拠を揃えるための逐次実行実験群。
すべての実験は単一プロセス・1スレッド・逐次実行（1ケース提案手法上限 300 秒、最大 500 頂点・適性範囲内）で計測する。

## 追加実験一覧

1. **追加実験 A (`run_paper_scaling_supplement.py` → `output/paper_scaling_supplement_20261209/`)**
   - **A1（欠損補完）**: `output/paper_runtime_scaling_20261208/inputs.jsonl` で WLS 一時名前解決エラーにより失敗した `n=100, E=2n` の 4 件（`random-100-2-4002`, `dag-100-2-4002`, `ws_ring-100-2-4003`, `scc_chain-100-2-4003`）を同一条件（1モデル10秒上限）で再実行し、104 件の完全マージ表を作成。
   - **A2（適性疎グラフ最大500頂点限界）**: 円環方向 Watts–Strogatz（`k=4`, `E=2n`）の再配線率 `p=0.0, 0.05, 0.15` について、`n=100, 150, 200, 350, 500`（`p=0.15` は `n=100, 150, 200`、全シード300秒上限到達時は以降サイズ打切り）× 2シード（`5001, 5002`）を逐次計測。工程別時間・ダミー数・RSS・`dot`/`radial` 比較を取得。

2. **追加実験 B (`run_paper_layering_supplement.py` → `output/paper_layering_supplement_20261209/`)**
   - **B1（階層バランス5条件）**: `experiments/paper_ablation_inputs.jsonl`（40件）で Step 1 探索結果 `(L, T)` と探索解を固定し、`no_balance`, `diff`（既定・warm start）, `diff_square`（warm start）, `qp`, `barycenter` を比較。制約充足・スパン指標・ダミー数・時間・共通後段の完成図品質を記録。
   - **B2（層数 `L` vs 折返し `T(L)` トレードオフ曲線）**: 小規模代表 8 件（4族 × 12頂点 × `2n` × 2シード）で `L=2..12` 全候補の `T(L)` と後段完成図指標を計測。

3. **追加実験 C (`run_paper_crossing_ablation.py` → `output/paper_crossing_ablation_20261209/`)**
   - `experiments/paper_ablation_inputs.jsonl`（40件）の新既定 `SubdividedGraph` を共有。
   - **C1（初期化比較）**: 入力順 vs 円形重心順（初期交差・5R後交差・時間）。
   - **C2（Global Sifting ラウンド収束）**: `rounds ∈ {0, 1, 2, 3, 5, 10}` の埋め込み交差・時間・完成図指標。
   - **C3（後処理段階分解）**: Sifting 5R 直後から `sifting_only`, `+algo2`, `+unwind`, `+legacy_dp`, `+joint_dp` の 5 条件で上下境界通過・交差保存・時間・Block BK 成立率を比較。

4. **追加実験 D (`run_paper_coordinates_comparison.py` → `output/paper_coordinates_comparison_20261209/`)**
   - `experiments/paper_ablation_inputs.jsonl`（40件）の新既定埋め込みを固定し、`uniform`, `brandes_koepf`, `brandes_koepf_blocks`, `brandes_koepf_blocks_unsplit`, `torus_lp`, `torus_lp_bend`（`bend_weight=1.0`）, `torus_qp` の 7 方式を横並び比較。折れ数・累積折れ角・鋭角折れ・水平率・総延長・面積・時間を計測。

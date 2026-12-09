# 論文実験の再現性・実行環境・確定コミット整合確認

## 1. 実行環境とソフトウェア版

論文用の主要ベンチマーク・追加実験・統計解析・整合確認はすべて、同一のローカル計算機上で **単一プロセス・1 スレッド逐次実行**（Gurobi `Threads=1`, `Seed=0`, `MIPGap=0`, `TimeLimit=10.0s`）により実施した。

| 項目 | 値・設定 |
| --- | --- |
| **OS** | macOS 27.2.1 (Build `26B131`, `macOS-27.2.1-arm64-arm-64bit-Mach-O`) |
| **CPU** | Apple M3 Pro（物理 11 コア / 論理 11 コア） |
| **メモリ (RAM)** | 18.0 GiB (`19,327,352,832` bytes) |
| **Python** | CPython `3.13.0` (`./theme2026-saku/bin/python`) |
| **Gurobi** | `13.0.0`（WLS ライセンス、ルートの `.env` 経由、`Threads=1`, `Seed=0`, `MIPGap=0`） |
| **Graphviz (`dot`)** | `16.1.1 (20261108.1752)`（`-Kdot -Gsplines=polyline -Grankdir=LR -Tjson`） |
| **主要ライブラリ** | `gurobipy 13.0.0`, `networkx 3.6.1`, `numpy 2.3.5`, `scipy 1.18.1`, `matplotlib 3.10.8`, `pillow 12.0.0`, `pymupdf 1.28.0`, `pypdf 6.14.2`, `python-dotenv 1.2.1`, `pytest 9.1.1`, `ruff 0.17.6`, `pyright 1.1.414` |

詳細な自動採取 JSON は [`output/paper_reproducibility_check_20261210/environment.json`](../output/paper_reproducibility_check_20261210/environment.json) に保存している。

---

## 2. PR #22（型検査・整形）のコード差分監査

実験データ（`output/paper_synthetic_benchmark_20261208/`, `output/real_graph_benchmarks_20261208/`, `output/paper_pipeline_ablation_20261208/`, `output/paper_runtime_scaling_20261208/`）を出力した後にマージされた **PR #22**（`e6bf7fbf..cbfd7dc1`, `fix: リポジトリ全体の型診断を解消して整形`）について `src/` 配下の全差分を監査した。

- `src/torus_layout/`, `src/radial_layout/`, `src/layout_common/`, `src/generator/` の変更は、**型注釈の追加・`typing.cast` による型絞り込み・Ruff フォーマット整形のみ** であり、数理計画モデルの制約・目的関数・Sifting・境界 DP・BK 座標割当・螺旋配線の数値計算ロジックを変更する差分は含まれない。
- したがって、PR #22 マージ後の `main`（および PR #23 マージ後の `bc5d08ad`）は、既存実験データの計算ロジックと完全に同一である。

---

## 3. 確定コミット（`dirty=false`）での整合確認

`experiments/verify_paper_reproducibility.py` により、以下の代表・境界ケース（フォールバック発生ケースを含む）を保存済み入力から現行コードで再実行し、既存 CSV と決定論的指標（層数・ダミー数・境界方式・幾何交差数・折れ数・逆行元辺数・境界通過数・基本領域面積・総辺長 `tol=1e-6`）を突合した。

| データセット | 対象ケース数 | 評価数 | 一致数 |
| --- | ---: | ---: | ---: |
| 合成ベンチマーク（5 族代表 + 閉路固定 + フォールバック 3 件 + 50 頂点 2 件 × 4 手法） | 10 | 40 | 40 / 40 |
| 公開実グラフ（`s27`, `tfl`, `student_gov`, `aquanet_arctic`, `north-g-20-45`, `dutch_school22_w1` × 4 手法） | 6 | 24 | 24 / 24 |
| パイプラインアブレーション（`ws_ring-20-2-1001`, `random-20-2-1003` × 8 バリアント） | 2 | 16 | 16 / 16 |
| **合計** | **18** | **80** | **80 / 80** |

コミット後の作業ツリーが完全にクリーン（`dirty=false`）な状態でも `--output /tmp/repro_clean_check` により同一の 80/80 完全一致を確認している。

---

## 4. 論文掲載データ参照先と手動再実行コマンド

- **統一合成ベンチマーク（132 件）**: `output/paper_synthetic_benchmark_20261208/` (`experiments/run_paper_synthetic_benchmark.py`)
- **公開実グラフ（83 件）**: `output/real_graph_benchmarks_20261208/` (`experiments/run_real_graph_four_methods.py`)
- **パイプラインアブレーション（40 件）**: `output/paper_pipeline_ablation_20261208/` (`experiments/run_paper_pipeline_ablation.py`)
- **スケーラビリティ・追加実験 A〜D**: `output/paper_scaling_supplement_20261209/`, `output/paper_layering_supplement_20261209/`, `output/paper_crossing_ablation_20261209/`, `output/paper_coordinates_comparison_20261209/`
- **統計検定・トレードオフ・フォールバック・Sifting 解析**: `output/paper_stats_and_diagnostics_20261210/` (`experiments/analyze_paper_stats.py`)
- **再現性・環境検証**:

```sh
PYTHONPATH=src:experiments MPLBACKEND=Agg MPLCONFIGDIR=/tmp/torus-layout-mpl \
  ./theme2026-saku/bin/python experiments/verify_paper_reproducibility.py \
  --output /tmp/repro_clean_check
```

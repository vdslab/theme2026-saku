# リポジトリガイド

| 場所 | 役割 |
| --- | --- |
| [src/torus_layout/](../src/torus_layout/) | 現行手法。`main.py` が CLI、`pipeline.py` が工程順、`models.py`・`constants.py` が入出力と既定値。各処理は `layering/`・`subdivision/`・`crossing/`・`coordinates/`・`drawing/` に分かれる。 |
| [src/generator/](../src/generator/) · [src/layout_common/](../src/layout_common/) | 生成入力、複数レイアウトの共通部品。 |
| [src/radial_layout/](../src/radial_layout/) | 放射型の比較実装。通常の階層描画は実験からGraphviz `dot` を実行する。 |
| [src/cylindrical_layout/](../src/cylindrical_layout/) | Bachmaier ら（2008 / 2011 / 2012）の循環階層（円筒）描画の原論文実装。 |
| [rust/](../rust/) | Rust ワークスペース（`layout-core`, `layout-render`, `cylindrical`, `radial`, `toroidal`, `layout-cli`）。論文で扱う全 3 パイプラインと純 Rust 描画（SVG/PNG/PDF）を実装。ビルド・テストは `rust/` 配下で `GUROBI_HOME=/Library/gurobi1400/macos_universal2` を指定して `cargo build --release -p layout-cli` / `cargo test --workspace`。 |
| [experiments/](../experiments/) | 実験・監査・集計・描画スクリプト。`run_torus_study.py`・`run_torus_validation.py` が主な入口で、共通処理は `torus_study/`。 |
| パッケージごとの `tests/` と [experiments/tests/](../experiments/tests/) | 本体と実験コードの検証。[実行手順](testing.md) |
| `documents/` | 研究背景、定式化、決定事項、参照価値のある検証記録。 |
| [output/](../output/) | `output/` は生成した図・生データ・設定・集計・実行ログの Git 管理先。配下の `.log` と PDF も追跡できる。CLI の既定の保存先は `output/torus_layout/`。 |
| `.agents/skills/` · [scripts/](../scripts/) | このリポジトリ専用の Codex スキルとコミット前の確認コマンド。 |

既定の描画を実行するには [CLIの説明](../src/torus_layout/README.md)、
実験の入口は [実験ガイド](../experiments/README.md) を参照する。
手法の選択理由と評価上の注意は [研究上の判断](research_history.md) にまとめている。

## 調べたい内容から探す

- [研究概要・投稿先](research_overview.md)、[論文と比較設計の調査](sugiyama_experiment_literature_review.md)
- [階層割当の定式化](torus_formulation.md)、[層数探索の証明](layer_count_search_correctness.md)、[境界処理の仕様](torus_seam_optimization.md)、[座標割当](torus_coordinate_assignment.md)
- [実験計画](experiment_plan.md)、[計算実験の追試](experiment_validation.md)、[実験監査](torus_goal_20261126.md)、[レイヤー数探索の結果](torus_layer_search_20261126.md)
- [Gurobi](gurobi.md)、[研究開発の進め方](research_workflow.md)、[テスト](testing.md)、[論文再現性・環境確認](paper_reproducibility.md)、[放射型ベースライン仕様](radial_baseline_spec.md)

既存の実験報告は実施時点の記録として読む。現行の挙動はコード・設定・テストで照合し、論文の主張は一次資料と対象条件に戻って確かめる。

## 外部の情報

| 場所 | 使い方 |
| --- | --- |
| [esa のゼミ/大学院/saku](https://vdslab.esa.io/posts?on=%E3%82%BC%E3%83%9F%2F%E5%A4%A7%E5%AD%A6%E9%99%A2%2Fsaku) | ゼミ記録、議論、個別の実験・実装報告・作業ログ。作業ログや実験・実装報告を新規作成するときは OAuth 接続済みの esa MCP で team `vdslab`、category `ゼミ/大学院/saku/ログ` を指定する。入口は [交差削減・座標割当の報告](https://vdslab.esa.io/posts/9182) と [論文アウトライン](https://vdslab.esa.io/posts/8030)。書き込みは [write-esa-report](../.agents/skills/write-esa-report/SKILL.md)。 |
| Zotero Desktop | 関連論文の書誌と所蔵 PDF。Codex の Zotero スキルが使える場合はローカル API からタイトル・著者・DOI で探す。文献の一覧と照合済みの item key は [文献レビュー](sugiyama_experiment_literature_review.md#13-zotero-ライブラリ全件調査)。アクセスできない場合は利用できた資料と確認できなかった範囲を明記する。 |
| [esa の論文要約](https://vdslab.esa.io/posts?on=%E3%82%BC%E3%83%9F%2F%E5%A4%A7%E5%AD%A6%E9%99%A2%2Fsaku%2F%E8%AB%96%E6%96%87) | Zotero の原典と対にした、手法・結果・代表図のメモ。新しい論文を登録するときは [paper-note](../.agents/skills/paper-note/SKILL.md)。 |
| [GitHub](https://github.com/vdslab/theme2026-saku) | コードの履歴、共有ブランチ、記事から参照するコミット。 |
| [PacificVis 2027 VisNotes](https://pacificvis2027.github.io/contribute/short-papers/) | 投稿条件の公式情報。リポジトリでの要点は [研究概要](research_overview.md#投稿先)。 |

Codex はリポジトリの `.agents/skills/` から専用スキルを読み込む。一覧に出ない場合も [AGENTS.md](../AGENTS.md) のリンクから各手順に到達できる。 [Codex のスキル配置](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills)

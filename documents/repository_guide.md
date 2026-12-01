# リポジトリガイド

| 場所 | 役割 |
| --- | --- |
| [src/torus_layout/](../src/torus_layout/) | 現行手法。`main.py` が CLI、`pipeline.py` が工程順、`models.py`・`constants.py` が入出力と既定値。各処理は `layering/`・`subdivision/`・`crossing/`・`coordinates/`・`drawing/` に分かれる。 |
| [src/generator/](../src/generator/) · [src/layout_common/](../src/layout_common/) | 生成入力、複数レイアウトの共通部品。 |
| [src/sugiyama_layout/](../src/sugiyama_layout/) · [src/radial_layout/](../src/radial_layout/) | 平面の杉山型と放射型の比較実装。 |
| [experiments/](../experiments/) | 実験・監査・集計・描画スクリプト。`run_torus_study.py`・`run_torus_validation.py` が主な入口で、共通処理は `torus_study/`。 |
| パッケージごとの `tests/` と [experiments/tests/](../experiments/tests/) | 本体と実験コードの検証。[実行手順](testing.md) |
| `documents/` | 研究背景、定式化、決定事項、参照価値のある検証記録。 |
| [output/](../output/) · `logs/` | `output/` は生成した図・生データ・設定・集計・実行ログの Git 管理先。配下の `.log` と PDF も追跡できる。CLI の既定の保存先は `output/torus_layout/`。`logs/` は過去の Gurobi 実験ログの保存先で、Git で管理する。 |
| `.agents/skills/` · [scripts/](../scripts/) | このリポジトリ専用の Codex スキルとコミット前の確認コマンド。 |

通常の実装では現行パッケージから読む。旧トーラス実装と旧版専用の比較実験は廃止済み。再現には [削除前コミット](https://github.com/vdslab/theme2026-saku/tree/52f410429a0c097128def3fb13bd643f724157e8) を使う。残る実験と廃止範囲は [実験ガイド](../experiments/README.md) を参照する。既定の描画を再現するには [現行 CLI の説明](../src/torus_layout/README.md) を参照する。旧 Cline メモにあった歴史的な試行は [研究履歴](research_history.md) と [削除前の Git 履歴](https://github.com/vdslab/theme2026-saku/tree/5cc2eded25063e2137ce1b307640c70a36abfda6/memory-bank) から確認できる。

## 調べたい内容から探す

- [研究概要・投稿先](research_overview.md)、[論文と比較設計の調査](sugiyama_experiment_literature_review.md)、[用語の監査](temp_terminology_audit.md)
- [階層割当の定式化](torus_formulation.md)、[層数探索の証明](layer_count_search_correctness.md)、[境界処理の仕様](torus_seam_optimization.md)、[座標割当](torus_coordinate_assignment.md)
- [実験計画](experiment_plan.md)、[計算実験の追試](experiment_validation.md)、[実験監査](torus_goal_20261126.md)、[レイヤー数探索の結果](torus_layer_search_20261126.md)
- [Gurobi](gurobi.md)、[研究開発の進め方](research_workflow.md)、[テスト](testing.md)

既存の実験報告は実施時点の記録として読む。現行の挙動はコード・設定・テストで照合し、論文の主張は一次資料と対象条件に戻って確かめる。

## 外部の情報

| 場所 | 使い方 |
| --- | --- |
| [esa のゼミ/大学院/saku](https://vdslab.esa.io/posts?on=%E3%82%BC%E3%83%9F%2F%E5%A4%A7%E5%AD%A6%E9%99%A2%2Fsaku) | ゼミ記録、議論、個別の実験・実装報告。OAuth 接続済みの esa MCP で team `vdslab`、category `ゼミ/大学院/saku` を指定する。入口は [交差削減・座標割当の報告](https://vdslab.esa.io/posts/9182) と [論文アウトライン](https://vdslab.esa.io/posts/8030)。書き込みは [write-esa-report](../.agents/skills/write-esa-report/SKILL.md)。 |
| Zotero Desktop | 関連論文の書誌と所蔵 PDF。Codex の Zotero スキルが使える場合はローカル API からタイトル・著者・DOI で探す。文献の一覧と照合済みの item key は [文献レビュー](sugiyama_experiment_literature_review.md#13-zotero-ライブラリ全件調査)。アクセスできない場合は利用できた資料と確認できなかった範囲を明記する。 |
| [esa の論文要約](https://vdslab.esa.io/posts?on=%E3%82%BC%E3%83%9F%2F%E5%A4%A7%E5%AD%A6%E9%99%A2%2Fsaku%2F%E8%AB%96%E6%96%87) | Zotero の原典と対にした、手法・結果・代表図のメモ。新しい論文を登録するときは [paper-note](../.agents/skills/paper-note/SKILL.md)。 |
| [GitHub](https://github.com/vdslab/theme2026-saku) | コードの履歴、共有ブランチ、記事から参照するコミット。 |
| [PacificVis 2027 VisNotes](https://pacificvis2027.github.io/contribute/short-papers/) | 投稿条件の公式情報。リポジトリでの要点は [研究概要](research_overview.md#投稿先)。 |

Codex はリポジトリの `.agents/skills/` から専用スキルを読み込む。一覧に出ない場合も [AGENTS.md](../AGENTS.md) のリンクから各手順に到達できる。 [Codex のスキル配置](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills)

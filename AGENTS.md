# theme2026-saku

閉路を含む有向グラフを、元の辺の向きを保って平坦トーラスに階層描画する研究リポジトリ。

- Python の実行・テスト・依存確認には `./theme2026-saku/bin/python` を使う。パッケージ操作は同じ Python の `-m pip`。リポジトリルートから実行し、必要に応じて `PYTHONPATH=src` を設定する。依存がないと判断する前に、この Python で import を確認する。
- ルートの `.env` は Gurobi WLS の設定に使う。値を表示、共有、コミットしない。
- このリポジトリでの作業には Computer Use（ブラウザやデスクトップアプリの画面操作）を使わない。
- DNS・権限・依存関係・認証・ライセンスなどの実行環境の問題は、利用可能なら `$execution-recovery` を参照する。
- 描画に関わる変更・実験では、指標を比較したうえで出力した画像ファイルを直接開き、境界をまたぐ辺のつながりや描画の崩れを確認する。
- コミット前のテスト・静的検査は [テスト手順](documents/testing.md#コミット前の確認) に従う。

| 必要な情報 | 読む場所 |
| --- | --- |
| 研究背景、投稿先、提案手法、検証済みの範囲 | [研究概要](documents/research_overview.md) |
| コードの入口、ディレクトリの役割、資料索引 | [リポジトリガイド](documents/repository_guide.md) |
| Gurobi の設定・ライセンス・求解結果の読み方 | [Gurobi](documents/gurobi.md) |
| 比較条件、再現性、図の確認、ブランチ運用 | [研究開発の進め方](documents/research_workflow.md) |
| ゼミ記録・作業報告、論文・引用元 | [esa と Zotero](documents/repository_guide.md#外部の情報) |
| Zotero に追加した論文の要約 | [paper-note](.agents/skills/paper-note/SKILL.md) |
| 実験、実装、esa への投稿 | [run-experiment](.agents/skills/run-experiment/SKILL.md) · [implement](.agents/skills/implement/SKILL.md) · [write-esa-report](.agents/skills/write-esa-report/SKILL.md) |

`documents/` には決定事項と再利用する資料を置く。作業ごとの報告・作業ログは esa の `ゼミ/大学院/saku/ログ`、文献は Zotero、実験の生データ・図・ログは Git 管理する `output/` を参照する。

- コミットメッセージの件名は `prefix: 日本語で変更内容` の形式にする。種類に応じて `dev`（機能開発）、`fix`（不具合修正）、`refactor`（内部構造の整理）、`docs`（文書変更）などの英小文字の接頭辞を選ぶ。例 `fix: 放射型描画の螺旋配線と評価指標を修正`。
- PR を作成・更新するときは、対応する esa 記事のリンクを本文に必ず記載する。また、esa に代表画像や比較図を載せる場合は、同じ画像（キャプション付き）を PR 本文にも必ず埋め込む（PR を先に作成した場合は esa 投稿後に PR 本文を更新して反映する）。詳細は [研究開発の進め方](documents/research_workflow.md) を参照。

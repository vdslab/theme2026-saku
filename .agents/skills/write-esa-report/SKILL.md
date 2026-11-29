---
name: write-esa-report
description: theme2026-saku の研究・実験・実装報告を、OAuth 接続済みの esa MCP で vdslab のゼミ/大学院/saku に作成・更新する。
---

# esa に研究報告を書く

1. 依頼または実験・実装手順で認められた報告を対象にする。OAuth の [esa リモート MCP](https://docs.esa.io/posts/585) を使い、必要に応じて `esa_get_teams` と `esa_get_categories` で team `vdslab`、category `ゼミ/大学院/saku` を確認する。この接続が使えなければ Markdown を準備し、接続の問題を伝える。
2. 日本語で、概要と結果を先に置く。該当する場合はブランチ・コミットの URL、再実行コマンド、代表図とその入力 ID・条件を入れる。生データは Git 上の出力先を参照する。公開可能な URL を確認し、ローカルのパスしかない場合はその旨を記載する。
3. 代表図は下記の手順で esa に添付し、本文内に画像として表示する。
4. 新規なら OAuth MCP の `esa_create_post` に `teamName: "vdslab"`、`category: "ゼミ/大学院/saku"`、`name`、`bodyMd`、`wip: false` を渡す。既定は Shipped。依頼が WIP を指定した場合は従う。既存記事の修正は対象を読み、変更箇所と既存内容を区別し、依頼に状態変更がなければ公開状態を維持する。
5. 返った記事の URL とカテゴリを確認してリンクを返す。応答が不明な場合はカテゴリ内でタイトルを検索し、作成済みか確認してから再試行する。

## 代表図の添付

- 記事内に表示する実験図には PNG を使える。元の図が PDF の場合は掲載ページの PNG を用意し、元の PDF は Git 上の成果物にリンクする。
- 同じチームの既存添付は元の添付 URL を再利用する。新規の PNG は `saku_esa_attachment` MCP の `upload_png` に `output/...` または `tmp/...` のリポジトリ相対パスを渡し、返った URL を使う。ユーザーが共有を依頼した画像だけを送る。論文 PDF から図を切り出すときは `tmp/` に保存する。

### 初回セットアップ

Mac のローカル Codex で使う。ユーザーが [esa のアプリ設定](https://vdslab.esa.io/user/applications) で `vdslab` 向けの `write:attachment` PAT v2 を発行し、Mac のターミナルでリポジトリルートから登録する。既存の PAT v2 が有効なら再発行は不要。

```sh
./theme2026-saku/bin/python scripts/esa_attachment_mcp.py --setup
```

このコマンドは添付専用 MCP をユーザーの Codex 設定に登録する。アップロード対象は起動スクリプトがあるリポジトリの `output/` と `tmp/` に限る。トークンはチャットに貼らず、ターミナルの非表示入力に貼り付ける。登録先はリポジトリ外の `~/.config/theme2026-saku/esa-attachment-token`（自分だけが読み書きできるファイル）。Codex で新しいスレッドを開き、`attachment_status` で登録と API への接続を確認する。PAT の期限切れなどで 401・403 の場合は、その時点でだけ期限・権限・承認を確認し、必要なら登録し直す。

### 本文に埋め込む

本文の該当箇所に `<img src="添付URL" alt="図の説明" width="720">` を独立した行で置き、次の段落にキャプションを付ける。`src` にはアップロードが返した恒久 URL または同じチームの既存添付 URL を使う。原典リンクはキャプションなどに添える。 [esa の画像記法](https://docs.esa.io/posts/49) · [添付のアクセス設定](https://docs.esa.io/posts/398)

### 保存後に添付を検証する

1. `esa_get_post` の `truncate: false` で本文を読み返し、予定した各図が `<img>` の `src` に保存されていることを確認する。裸 URL や通常のリンクは図の件数に含めない。
2. 保存済みの各 `src` を `esa_get_attachment` に渡す。`img.esa.io` の URL は `/uploads/...` のパス部分も使える。`forceSignedUrl` は省略し、PNG なら `image/png` の画像データが返り、対象の図であることを確認する。署名付き URL は保存しない。描画済み HTML を取得できる環境では、記事内に `<img>` が生成されていることも確認する。
3. 失敗したら、保存した `src`、添付の取得結果、チームのアクセス設定を切り分けて修正する。アップロード結果が不明なときは既存添付の有無を確認してから再試行する。検証できなかった図がある場合は、記事 URL と確認できた範囲を報告する。

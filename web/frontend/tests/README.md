# 比較画面の回帰確認

リポジトリルートから通常の開発用バックエンドとフロントエンドを起動する。
Python の Playwright はこの検証だけに必要で、配信環境には不要。

```sh
npm --prefix web/frontend ci
./theme2026-saku/bin/python -m pip install playwright
./theme2026-saku/bin/python -m playwright install chromium
make web-dev
```

別のシェルで次を実行する。既存のテスト用 Chromium を使う場合は
`CHROMIUM_PATH` にその実行ファイルを指定できる。

```sh
./theme2026-saku/bin/python web/frontend/tests/comparison.py
```

- 日英で 1440×900、1024×768、390×844、320×650 の最初の図の位置とページ幅を確認する。
- プリセット、生成、テキスト入力、表示切替、ズーム、入力に対応する指標を確認する。
- 遅いプリセット応答、描画失敗と再試行、グラフ生成失敗はローカルで応答を制御して再現する。

## 代表画像

`screenshots/{before,after}-390.png` は、同じ二重フィードバック閉路
（`double_cycle_demo`、6頂点7辺）を初期設定で比較した日本語表示。各390×844、スクロールなし。
変更前（e1f3d0f7）は入力一覧の下に図があり、変更後は最初の画面にトーラス図と倍率操作が収まる。
当時の代表画像は初期画面で日本語に切り替え、3図がすべて描画されたもの。現行のテストでは円筒を追加した4図を確認する。
`SAVE_SCREENSHOTS=1` を付けると、現在の390px幅と1440px幅のPNGを
`output/web_comparison_ux_20261217/` に出力する。保存済みの代表画像は上書きしない。

# テストの配置と実行

テストは検証対象のパッケージの `tests/` に配置する。実験スクリプトの検証は
`experiments/tests/` に置く。

| 配置 | 対象 |
| --- | --- |
| `src/torus_layout/tests/` | 現行トーラス各工程・CLI・切れ目DP・座標最適化・描画の回帰ケース |
| `src/generator/tests/` | 生成器の性質・再現性・保存済みの固定入力 |
| `src/layout_common/tests/` | 共通処理の契約、杉山・放射型描画の統合テストとimportの独立性 |
| `src/radial_layout/tests/` | 放射型描画固有の階層・ダミー挿入・描画 |
| `experiments/tests/` | 比較実験の評価器と放射型の幾何交差 |

複数手法の公開APIや共通処理とのつながりを比較するテストは `layout_common/tests/` に置く。
旧実装との実行時比較は廃止した。生成器の45入力とダミー挿入の6ケースは
各 `tests/fixtures/` の固定期待値で検証し、BKの6つの回帰ケースは現行APIで直接実行する。

## 全件実行

リポジトリルートから実行する。

```sh
PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg MPLCONFIGDIR=/private/tmp/torus-layout-mpl PYTHONPATH=src ./theme2026-saku/bin/python -m pytest src experiments/tests -q -p no:cacheprovider
```

`pytest src` だけでは `experiments/tests/` が含まれないため、全件実行時は両方を指定する。
特定対象だけを実行する場合は、その `tests/` を指定する。

```sh
PYTHONPATH=src MPLBACKEND=Agg MPLCONFIGDIR=/private/tmp/torus-layout-mpl ./theme2026-saku/bin/python -m pytest src/torus_layout/tests -q
PYTHONPATH=src ./theme2026-saku/bin/python -m pytest experiments/tests -q
```

Gurobiを利用するテストでは、小規模問題をローカル環境で求解する既存fixtureを利用する。
アプリケーションの `.env` やライセンス設定は変更しない。

## コミット前の確認

作業分をステージしてから、リポジトリルートで次を実行する。

```sh
./scripts/check_before_commit.sh
```

作業ツリーの差分とステージ済み差分の空白チェック、ステージ済み Python の構文検査、全件テストを行う。プロジェクト環境に Ruff があれば、ステージ済み Python に構文・未定義名などのエラー検査も行う。Ruff がなければ構文検査とテストは実行し、Ruff の省略を表示する。導入する場合は `./theme2026-saku/bin/python -m pip install ruff` を使う。

テストは作業ツリーの内容で実行する。コミットするコードと、動作確認したコードが一致するように、対象ファイルのステージ後に加えた変更も確認する。失敗した場合は原因を調べて解消し、解消できない場合は失敗と影響を報告する。描画に影響する変更では [完成図の確認](research_workflow.md#完成図の確認) も実施する。

## 旧実装の廃止

旧ソースの保護ハッシュとその検査は、移行確認の完了に伴い廃止した。
現行の正当性は固定入力、独立した全列挙、周期境界の性質、API・CLIの回帰テストで確認する。
削除したコードと実験の参照先は [実験ガイド](../experiments/README.md#廃止した実験) に記載する。

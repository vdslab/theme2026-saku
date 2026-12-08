# テストの配置と実行

テストは検証対象のパッケージの `tests/` に配置する。実験スクリプトの検証は
`experiments/tests/` に置く。

| 配置 | 対象 |
| --- | --- |
| `src/torus_layout/tests/` | 現行トーラス各工程・CLI・切れ目DP・座標最適化・描画の回帰ケース |
| `src/generator/tests/` | 生成器の性質・再現性・保存済みの固定入力 |
| `src/layout_common/tests/` | DAG処理の契約、放射型描画の統合テストとimportの独立性 |
| `src/radial_layout/tests/` | 放射型描画固有の階層・ダミー挿入・描画 |
| `experiments/tests/` | 比較実験の評価器と放射型の幾何交差 |

複数手法の公開APIや共通処理とのつながりを比較するテストは `layout_common/tests/` に置く。
生成器の45入力とダミー挿入の6ケースは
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

## 実験コードと放射型描画の型検査

リポジトリルートを VS Code で開くと、Pylance はルートの `pyrightconfig.json` を使います。
Pyright CLI から同じ設定で `experiments/`、`src/radial_layout/` とそれぞれのテストを検査するには、リポジトリルートで以下を実行します。

```sh
pyright --pythonpath ./theme2026-saku/bin/python
```

トーラス実装の strict 検査には [専用の設定](../src/torus_layout/README.md#型検査) を使います。

## コミット前の確認

作業分をステージしてから、リポジトリルートで次を実行する。

```sh
./scripts/check_before_commit.sh
```

作業ツリーの差分とステージ済み差分の空白チェック、ステージ済み Python の構文検査、全件テストを行う。プロジェクト環境に Ruff があれば、ステージ済み Python に構文・未定義名などのエラー検査も行う。Ruff がなければ構文検査とテストは実行し、Ruff の省略を表示する。導入する場合は `./theme2026-saku/bin/python -m pip install ruff` を使う。

テストは作業ツリーの内容で実行する。コミットするコードと、動作確認したコードが一致するように、対象ファイルのステージ後に加えた変更も確認する。失敗した場合は原因を調べて解消し、解消できない場合は失敗と影響を報告する。描画に影響する変更では [完成図の確認](research_workflow.md#完成図の確認) も実施する。

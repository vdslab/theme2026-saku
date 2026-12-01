# パイプラインの回帰確認（2026-12-01）

固定入力の階層・層順・巻き数・座標・交差・境界通過・PNGを確認する。
`before/` と `after/` の2入力で、時刻情報を除く指標と画像の画素が完全一致している。
画像を直接開き、対向する境界の接続、ダミー列、矢印も確認した。

| seed | 頂点 | 層 | 折返し元辺 | 交差 | 描画周期 | 上下通過元辺 |
| --- | --- | --- | --- | --- | --- | --- |
| 3 | 8 | 6 | 3 | 0 | 4 | 3 |
| 42 | 8 | 5 | 2 | 0 | 6 | 2 |

生成条件はcyclic、2閉路、追加辺確率0.1。ローカルGurobi、`rounds=2`、その他は既定値。
[実験6種類の実行記録](smoke_checks.json) と、各条件の入力・測定行・設定を保存している。
集計CSVは入力と測定行から再生成できる。

![seed 3](after/seed_3.png)

![seed 42](after/seed_42.png)

```sh
PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg MPLCONFIGDIR=/private/tmp/torus-layout-mpl PYTHONPATH=src \
  ./theme2026-saku/bin/python output/pipeline_regression_20261201/verify.py output/new_pipeline_check
```

確認は小規模入力に限る。大規模性能や描画品質の優劣を示す結果ではない。

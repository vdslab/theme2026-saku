# 追試の入口

2026-11-20の追試条件・結果は [esaの実験記録](https://vdslab.esa.io/posts/9310) に集約した。
[HTML報告書](../output/torus_validation_20261120/index.html) と [入力・生データ](../output/torus_validation_20261120/) を併せて参照する。

現在の入口は `experiments/run_torus_validation.py`。
方向の操作、公開入力、時間予算、階層配分、巻き数、sifting、境界、座標、規模、幾何計測を扱う。
利用可能なグループと引数は次で確認する。

```sh
PYTHONPATH=src ./theme2026-saku/bin/python experiments/run_torus_validation.py --help
PYTHONPATH=src ./theme2026-saku/bin/python experiments/run_torus_validation.py coordinates --limit 1 --output output/new_coordinate_validation
```

出力先は未作成のディレクトリを指定する。ローカルライセンスが既定で、WLSを使う場合は `--wls` を指定する。
比較条件は [実験計画](experiment_plan.md)、結果の索引は [実験の再実行と結果](torus_goal_20261126.md) を参照する。

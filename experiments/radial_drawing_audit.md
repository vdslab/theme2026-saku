# 放射型描画の監査と再実行

論文図・標準パイプライン・共通評価器を比較する。実施時の数値と解釈は
[esaの実験記録](https://vdslab.esa.io/posts/9310)、生データと画像は
[保存済みの出力](../output/radial_drawing_audit_20261127/) を参照する。

## 再実行

リポジトリルートから実行する。入力は手作り3件、Watts–Strogatz 18件（再配線確率0.3）、既存の比較用生成入力48件と公開入力11件の計80件。既存入力は `output/torus_goal_20261126/{framework,public}/inputs.jsonl` に出典とグラフを保存している。比較環境に Gurobi の求解は含まれない。

```sh
export MPLBACKEND=Agg MPLCONFIGDIR=/private/tmp/torus-layout-mpl
PYTHONPATH=src ./theme2026-saku/bin/python experiments/audit_radial_drawing.py \
  --verify --output output/radial_drawing_rerun/after

radial_reference=$(mktemp -d)
git archive 259964f8 src/radial_layout experiments/torus_study | tar -x -C "$radial_reference"
PYTHONPATH="$radial_reference/src:src:$radial_reference/experiments" \
  ./theme2026-saku/bin/python -c 'import runpy; runpy.run_path("experiments/audit_radial_drawing.py", run_name="__main__")' \
  --output output/radial_drawing_rerun/before
```

`--verify` は、螺旋の角度差が両端の半径の間で整数周を通過する回数を解析的に数え、埋め込みとポリラインの中心線交差数を照合する。相互辺は交差した中心線の本数に応じて元の有向辺のペアへ展開し、相互辺同士の重なりを1ペアとして数える。共通端点は交差から除外する。ダミー位置で接線の向きが1度を超えて変わったときに折れとし、各元辺の折れが2箇所以内か確認する。辺長は描画座標単位の折れ線長、最大巻きは1区間の絶対角度差を周で表した値。

# 削除・整理後の回帰確認

2026-12-02。`dev/trim-layout-options` の整理について、既定描画と比較実験の入口を確認した。

- `before/` と `after/` はcyclic、8頂点、2閉路、追加辺確率0.1、seed 3・42、2ラウンド、ローカルGurobi。
- `metrics.json` の入力・階層・順序・巻き数・座標・周期・交差数・境界指標は完全一致。PNGの全画素も一致。
- seed 3 は6層、折返し辺3本、周期4、交差0。seed 42 は5層、折返し辺2本、周期6、交差0。
- 両シードの画像を直接開き、境界をまたぐ接続を確認した。
- `coordinates/` は10頂点のDAG・Random各1件で、通常BK・ブロックBK2種類・QP・LPを含む座標比較を実行。
- `validation/` はDAG12頂点1件で、BK・LPの周期倍率と曲がり罰則を比較。
- `framework/` はDAG10頂点1件で、Graphviz dot・放射型・トーラスと対照を実行。

## 再実行

出力先は未作成のディレクトリを指定する。リポジトリルートから、
`PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg MPLCONFIGDIR=/private/tmp/torus-layout-mpl PYTHONPATH=src` を設定して実行する。

```sh
./theme2026-saku/bin/python output/layout_cleanup_20261202/verify.py tmp/layout-cleanup/recheck
./theme2026-saku/bin/python experiments/run_torus_study.py coordinates --output tmp/layout-cleanup/coordinates --profile quick --local-license --limit 2 --bootstrap 50 --sizes 10
./theme2026-saku/bin/python experiments/run_torus_validation.py coordinates --output tmp/layout-cleanup/validation --limit 1
./theme2026-saku/bin/python experiments/run_torus_study.py framework --output tmp/layout-cleanup/framework --profile quick --local-license --limit 1 --bootstrap 50 --sizes 10
```

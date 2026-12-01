# Bachmaier（2007）の放射型階層描画

[原論文](https://doi.org/10.1109/TVCG.2007.1000) の枠組み（§III–§V）を土台に、階層割当の既定には総辺長（ダミー頂点数）最小の Network Simplex 法（Gansner et al., 1993）、多層交差削減の既定には同一著者らのグローバルブロック sifting（Bachmaier et al., 2010/2011）を使用しています。論文の二層ベンチマークに使われた Java 版と元のグラフ集合は特定できていません。公開 Gravisto の 2018 年版との照合は [esa の先行監査](https://vdslab.esa.io/posts/9259) を参照してください。

1. CLI の既定は単純 DAG です。`--graph ws` で Watts–Strogatz グラフに切り替えると、閉路を解消するため一部の辺を一時反転し、描画時に矢印の向きを戻します。§III では任意の水平階層割当法が許容されているため、既定（`--layering network-simplex`）では Gansner et al. (1993) の Network Simplex 法で総辺長（ダミー数）を最小化したうえで、総辺長を増やさない範囲で外周寄り・放射密度が均等になるよう再配置します。`--layering longest-path`（§III 最長経路法）および `--layering coffman-graham`（§III 放射型 Coffman–Graham 法、第 `i` 層に最大 `W*i` 個、同点は頂点の入力順で決定）も選択できます。いずれの方式でも元の全辺を保持し、長辺をまたぐ各層にダミーを挿入します。
2. 交差削減の既定は `--crossing global-sifting` です。二層グラフ（`len(order) <= 2`）または `initial_winding` 指定時は Bachmaier (2007) §IV-A と Algorithm 1（2層 radial sifting）を使い、多層グラフでは Bachmaier (2007) §IV-B のデカルト重心で初期配置を作ったうえで、各実頂点と各最大ダミー鎖を 1 ブロックとして全体順序上で同時に動かすグローバルブロック sifting（Bachmaier et al., 2011 §3.1・§5.4）を実行します（ブロック前後関係に閉路がある場合は層内正規化位置の平均から初期ブロック順を構築します）。Bachmaier (2007) §IV-D の 2 層往復 sifting 単体および §IV-B/C のデカルト重心・中央値は `--crossing sifting` / `cartesian-barycenter` / `cartesian-median` で選べます。内部区間同士の交差は §V-A1 に従って探索対象の区間数で重み付けします。
3. Algorithm 2 の本文が平均する螺旋の符号付き角度幅には、式 (4) の `αv − αu + 2πψ(e)` を使います。この符号で回転後の平均角度幅の絶対値が最小になります。印字式の `αu − αv + 2πψ(e)` は `--angle-difference printed` で確認できます。回転量は `floor(r + 0.5)` 相当に丸めます。
4. §V-B の Algorithm 3 で全対象層の共通巻きを除いてから、内側からレイを回します。各内部層では、すべての内部区間の巻きを 0 に保てる合法なレイ位置のうち、入辺・出辺を合わせた非内部区間の巻き数合計および入側符号付き角度幅の平均が最小になる回転を選び（直前のレイ移動で巻きが変わった非内部層も Algorithm 2 で再平衡化し、単一頂点層は巻き 0 に正規化します）。巻き 0 の区間を Brandes–Köpf 法で配置し、全層の水平範囲を `2π` 以内に正規化して極座標に変換します。座標変換後の各層帯では、交差数を増やさず短縮できる非内部区間のみ ±1 周調整して最短の巻きへ揃えます。最内層が 1 頂点ならこの工程で中心へ置き、その辺を直線にします。`--exclude-center-spokes` は座標割当より前に、その辺を交差削減から外します。`--coordinates brandes-koepf-overview` は §V-A2 の概説に合わせ、クラス間圧縮より前にブロック全体の最長路を使います。 [水平圧縮の原典](https://kim246.wwwdns.kim.uni-konstanz.de/publications/bk-fshca-01.pdf) · [クラス間シフトの訂正](https://arxiv.org/abs/2008.01252)
5. 式 (4) の螺旋を折れ線近似します。式 (5) の品質係数は既定 24 で、`--quality` で変更できます。必要に応じて弦が半径方向に単調になる分割数まで増やし、折れ線近似で角度順が入れ替わり得る区間は共通の半径刻みを使います。

多層の反復回数や採択条件は論文で固定されていません。`global-sifting` / `sifting` のラウンド上限の既定は 10 回（Bachmaier et al., 2011 §4 Fig. 9）です。`--crossing sifting` の既定初期化（`initial_winding=None`）を使う多層入力で改善が止まったときは、§IV のデカルト重心・中央値による初期配置を一度試し、改善する配置から sifting を再開します。初期順で内部区間が交差する入力はダミー鎖を整列してから探索します。

`reduce_crossings` の `RadialEmbedding` を `assign_coordinates` に渡し、描画には座標割当後の `winding` を使用します。層順だけを渡す API は等角度配置です。独立した放射型の実装は既存の比較ランナーが作るダミー形式も受理します。グラフ生成は従来どおり共有しています。

```sh
PYTHONPATH=src MPLBACKEND=Agg ./theme2026-saku/bin/python -m radial_layout \
  --size 20 --seed 11 --prob 0.3 --layering coffman-graham --layer-width 2 \
  --save radial-example.png --no-show
```

Watts–Strogatz グラフでは、`--neighbors` が各頂点のリング上の近傍数、`--prob` が再配線確率です。

```sh
PYTHONPATH=src MPLBACKEND=Agg ./theme2026-saku/bin/python -m radial_layout \
  --graph ws --size 20 --neighbors 4 --seed 11 --prob 0.3 \
  --save tmp/radial-ws.png --no-show
```

## Fig. 1(b) を入力とした検証

[著者公開の Fig. 1(a)・(b)](https://www.infosun.fim.uni-passau.de/~chris/down/RadialVisualization.pdf#page=2) から読み取った 23 頂点・36 辺の DAG を、通常の最長経路法、radial sifting、Brandes–Köpf に通します。回帰テストでは、5 層と各リングの頂点の循環順、中心線の交差 0、頂点のラベル変更に対する不変性を確認します。

図版のレイ通過辺は `18→19` です。通常経路の出力で巻き数が 0 でない辺は `8→16` と `16→23` です。図全体を一度だけ回転して合わせると、頂点の角度差は RMS 13.29°・最大 26.50°、41 区間の中心線では RMS 13.05°・最大 26.51° です。図版の座標やレイ位置を決めた設定は確認できていないため、これらの測定値は回帰テストの合否条件から外しています。

```sh
PYTHONPATH=src MPLBACKEND=Agg ./theme2026-saku/bin/python \
  experiments/measure_radial_fig1.py --output tmp/radial-fig1-standard
```

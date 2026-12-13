# Global Sifting の parting スキャン方式比較実験

## 問い・仮説

- **問い**: `src/torus_layout/crossing/global_sifting.py` の現行実装（各候補位置で全 $2m+1$ 通りの parting を総当たり評価）と、原論文 Bachmaier et al. (2011) §5.4（隣接ブロック交換の増分更新 Algorithm 4 相当＋現在位置から 1 周しつつ悪化しない間 `after <= before` だけ parting を進める単調スキャン）の間で、**実行時間の増加**と**結果（埋め込み交差数・完成図品質）の改善度合い**はどの程度か。
- **仮説**:
  1. 原論文 §5.4 方式は、隣接交換の増分更新と単調 parting により候補位置・parting 評価回数が大幅に抑えられ、特にブロック数 $n$・次数 $m$ が大きいグラフで現行既定（フラグ全 `False`）より高速になる。
  2. 現行全 $2m+1$ スキャンは各位置で最適 parting を厳密に選ぶため、ローカルな谷を越えてより少ない埋め込み交差数に到達するケースがある一方、$O(m)$ 倍（さらに非増分計算を含む）の実行時間コストを払う。

## 比較対象（3条件）

| 条件名 | 内容 | 共通条件 |
| --- | --- | --- |
| `paper_54` | Bachmaier et al. (2011) §5.4 準拠実装（`experiments/sifting_paper_54.py`）：隣接スワップ増分更新＋現在位置から 1 周＋単調 parting スキャン（`after <= before`） | `rounds=5`, `early_exit=True`, 円形重心順初期配置 `initial_orders(...)[0]` |
| `current_default` | 現行 `sift_blocks` 既定設定（最適化フラグすべて `False`、各位置で全 $2m+1$ parting を総当たり評価） | 同上 |
| `current_fast`（参考） | 現行 `sift_blocks` 高速化フラグ有効版（`sparse_candidates=True, incremental_orders=True, incremental_scores=True, integer_scoring=True, cache_strip_scores=True`） | 同上（アルゴリズム差と実装差を分離して解釈する参考値） |

※ `src/` 本体は変更せず、実験用実装・スクリプト・テストは `experiments/` 配下に配置する。

## 入力データセット（2本立て）

1. **論文アブレーション共通 40 件（品質・完成図・実時間比較）**
   - 入力: `experiments/paper_ablation_inputs.jsonl`（合成・公開ネットワーク計 40 件）。
   - 前処理: `layering_router.assign_layers(graph, "diff")`（10 秒上限）→ `insert_dummy_nodes` → `initial_orders`（円形重心順）で 3 条件同一の `SubdividedGraph` と初期配置を共有。
   - 評価範囲: カーネル単体（時間 3 回中央値・初期/各ラウンド/最終埋め込み交差数・完了ラウンド数・parting 評価回数）に加え、後処理（`unwind=True, optimize_seams=True, prioritize_internal_seams=True, seam_method="joint"`）と座標割当（`brandes_koepf_blocks_unsplit`、失敗時は `bk_status="cyclic_unsplit"` を記録）後の幾何交差数・上下通過線分/元辺・折れ数・面積を計測。
2. **スケーリング・次数 $m$ 依存性用 統制合成セット（Gurobi 非依存）**
   - 構造: 固定階層（層数 $L = n / 6$、各層 6 頂点）の循環有向グラフ。全頂点を結ぶ有向閉路骨格に、層スパン 1〜3 層の順方向辺を重ねて平均出次数 $d \in \{2, 4, 6, 8\}$ を制御。
   - 規模: $n \in \{24, 48, 96, 144\}$ × $d \in \{2, 4, 6, 8\}$ × 2 シード（計 32 件）。
   - 打ち切り: 1 ケース 1 条件あたり `should_stop` による 30 秒打ち切り。`timed_out` を記録し集計から除外しない。
   - 評価範囲: カーネル単体の実行時間、最終埋め込み交差数、削減率、parting 評価回数。

## 代表図の選定基準

40 件セットの `paper_54` vs `current_default` について、完成図比較 PNG（周囲タイル灰色表示、描画オプション統一）を保存して目視確認する：
- `current_default` が `paper_54` に対して埋め込み交差数を最も削減したケース
- `paper_54` が優位だったケース（または交差数が同等で実行時間差が大きいケース）
- 幾何交差・境界通過の変化が顕著なケース

## 手動再実行コマンド

リポジトリルートから実行する。スモークテストは `--smoke` を付与する。

```sh
PYTHONHASHSEED=0 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src MPLBACKEND=Agg MPLCONFIGDIR=/private/tmp/torus-layout-mpl \
  ./theme2026-saku/bin/python experiments/run_global_sifting_parting_scan.py \
  --output output/global_sifting_parting_scan_20261211
```

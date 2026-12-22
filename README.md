# theme2026-saku

閉路を含む有向グラフを、元の辺の向き（左から右）を保ったまま平坦トーラス上に階層描画する研究・実装リポジトリです（IEEE PacificVis 2027 Visualization Notes 投稿予定）。

## ライブ Web デモ

ブラウザから提案手法・循環階層の円筒描画・Graphviz `dot`・放射型杉山（Radial）の 4 手法を並べて比較できます。

- **Web デモ (GitHub Pages)**: https://vdslab.github.io/theme2026-saku/
- **バックエンド API (Vercel / FastAPI + OR-Tools CP-SAT)**: https://theme2026-saku.vercel.app/api/health

### Web デモの構成・機能
- **フロントエンド (`web/frontend/`)**: React + TypeScript + Vite。Graphviz `dot` はブラウザ内 WASM（`@viz-js/viz`）で実行。周囲タイル表示（トーラスは縦横、円筒は左右）、頂点・辺ホバー連動ハイライト、ダミー頂点・層ラベル・凡例切替、ズーム・パン、英語 / 日本語切替に対応。
- **バックエンド (`web/backend/`)**: FastAPI。提案手法（`solver="cpsat"`）、円筒（`/api/layout/cylinder`）、放射型杉山（`radial_layout`）、および `src/generator/` の 5 種類のランダムグラフ生成・代表プリセットを提供（Web 上限: 頂点数 $\le 50$・辺数 $\le 200$、CP-SAT 時間上限 5 秒）。

円筒は `cylindrical_layout` の既定構成（SE-MST、global sifting、Cyclic BK）で独自に階層を割り当てます。単純有向グラフが入力で、左右だけが周期境界です。放射型は論文評価と同じらせん経路を表示し、完成図の幾何交差数と層順・巻き数に基づく組合せ交差数を表示します。トーラスは CP-SAT の時間制限付きで、モデルの求解状況を確認できます。

---

## 提案手法の概要

平面の杉山型描画では閉路除去に伴って一部の辺を逆向きに描く必要がありますが、提案手法では階層方向と層内方向の両方を周期化した平坦トーラス上に配置し、**全辺を左から右の向きに揃えて描画**します。

1. **階層数・折返し辺数の探索（Step 1）**: 左右境界をまたぐ折返し辺数を最小化し、その最小値を達成する最小の階層数を二分探索する（Gurobi / Google OR-Tools CP-SAT 対応）。
2. **階層バランス調整とダミー挿入（Step 2）**: 階層数と折返し辺数を固定して周期スパン総和を抑え（`diff`）、長辺にダミー頂点を挿入する。
3. **交差削減（Step 3）**: 円形重心による初期順序から、長辺ダミー列をブロックとして扱う循環 global sifting（`paper-54`）を適用する。
4. **境界最適化と座標割当（Step 4）**: `joint` DP で上下境界の切れ目と共通整数巻きを同時最適化し、分割なしブロック Brandes–Köpf（`brandes_koepf_blocks_unsplit`）で座標を決定する。

---

## ディレクトリ構成

| パス | 役割 |
| --- | --- |
| [`src/torus_layout/`](src/torus_layout/) | 提案手法本体（CLI・パイプライン・Gurobi / CP-SAT 階層割当・交差削減・座標割当・描画） |
| [`src/radial_layout/`](src/radial_layout/) | 比較対象の放射型杉山レイアウト（Bachmaier 2007 ベースライン） |
| [`src/generator/`](src/generator/) | 5 種類のグラフ生成器（`watts_strogatz`, `cyclic`, `mixed`, `dag`, `random`） |
| [`src/layout_common/`](src/layout_common/) | DAG 処理・共通幾何評価指標 |
| [`web/backend/`](web/backend/) | Web デモ用 FastAPI バックエンド（[`api/index.py`](api/index.py)・[`vercel.json`](vercel.json) で Vercel 配信） |
| [`web/frontend/`](web/frontend/) | Web デモ用 React + TypeScript + Vite フロントエンド（GitHub Pages 配信） |
| [`experiments/`](experiments/) | 論文評価・比較実験・監査・ギャラリー生成スクリプト |
| [`documents/`](documents/) | 研究背景、数理定式化、正当性証明、実験計画、テスト手順 |
| [`output/`](output/) | 実験結果・生データ・図・ログ |

---

## クイックスタート

### 1. CLI で提案手法を実行する
リポジトリルートからプロジェクトの Python 環境（`./theme2026-saku/bin/python`）で実行します。

```sh
# 既定（Gurobi、.env の WLS 設定を使用）
PYTHONPATH=src ./theme2026-saku/bin/python -m torus_layout --no-show

# Google OR-Tools CP-SAT バックエンドで実行（Gurobi ライセンス不要）
PYTHONPATH=src ./theme2026-saku/bin/python -m torus_layout \
  --solver cpsat --time-limit 5.0 --workers 2 \
  --graph watts_strogatz --nodes 16 --seed 7 --no-show
```

### 2. Web デモをローカルで起動する
バックエンド（`http://localhost:8000`）とフロントエンド（`http://localhost:5173`）を同時に起動します。

```sh
make web-dev
```

個別起動する場合は `make web-backend` / `make web-frontend` を使用してください。

### 3. テスト・整形・型検査

```sh
# フォーマット・型検査（Pyright basic + torus_layout strict）
make format-check
make typecheck

# コミット前確認（構文チェック + 本体・実験テスト全件）
./scripts/check_before_commit.sh

# Web バックエンド / フロントエンドのテスト・ビルド
PYTHONPATH=.:src ./theme2026-saku/bin/python -m pytest web/backend/tests -q -p no:cacheprovider
npm --prefix web/frontend run build
```

---

## ドキュメント索引

- [研究概要・投稿先](documents/research_overview.md)
- [リポジトリガイド](documents/repository_guide.md)
- [階層割当の定式化](documents/torus_formulation.md) ・ [層数探索の正当性証明](documents/layer_count_search_correctness.md)
- [境界処理の仕様](documents/torus_seam_optimization.md) ・ [座標割当](documents/torus_coordinate_assignment.md)
- [テスト手順](documents/testing.md) ・ [Gurobi 設定](documents/gurobi.md)

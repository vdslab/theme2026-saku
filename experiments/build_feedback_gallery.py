"""Build a standalone browser gallery from a feedback layout replay."""

import argparse
import csv
from html import escape
import json
from pathlib import Path
from urllib.parse import urlsplit

import fitz


PAGE = """<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>実グラフの描画比較</title>
<style>
:root { font: 16px/1.55 system-ui, sans-serif; color: #18283a; background: #eef2f6 }
body { margin: 0 }
main { max-width: 76rem; margin: auto; padding: 1.25rem }
header, article { background: white; border: 1px solid #c8d3e0; border-radius: .65rem; padding: 1rem }
h1, h2, p { margin: 0 0 .65rem }
h2 { font-size: 1.16rem; overflow-wrap: anywhere }
a { color: #124f87 }
nav, .filters, .links { display: flex; flex-wrap: wrap; gap: .4rem 1.2rem; align-items: center }
.filters { margin-block: 1rem .5rem }
select, input { font: inherit }
input[type=search] { max-width: 100% }
article { margin-block: 1rem; scroll-margin-top: 1rem }
figure { margin: .75rem 0 }
img { display: block; width: 100%; height: auto }
[hidden] { display: none }
</style>
</head>
<body><main>
<header>
<h1>実グラフの描画比較</h1>
<p>同じ入力の dot・Radial・Torus を左から順に比較できます。図を開くとベクター PDF で拡大できます。</p>
<nav aria-label="関連する資料">
<a href="comparison.pdf">全件の比較 PDF</a>
<a href="cycle-witnesses.pdf">ループを強調した比較 PDF</a>
<a href="summary.csv">指標 CSV</a>
<a href="screening.json">選定記録</a>
__LEGACY__
</nav>
<div id="filters" class="filters" hidden>
<label>グラフ名・出典 <input id="query" type="search"></label>
<label>候補 <select id="pool"><option value="">全件</option><option value="new">追加候補</option><option value="previous">従来候補</option></select></label>
<label><input id="mixed" type="checkbox"> 長いループに短いループが複数接する例</label>
</div>
<p id="count" role="status">__TOTAL__ 件</p>
</header>
__CARDS__
</main>
<script>
const query = document.querySelector('#query');
const pool = document.querySelector('#pool');
const mixed = document.querySelector('#mixed');
const count = document.querySelector('#count');
const cards = [...document.querySelectorAll('article')];
function filter() {
  const term = query.value.trim().toLowerCase();
  let visible = 0;
  for (const card of cards) {
    card.hidden = !card.dataset.search.includes(term)
      || (pool.value !== '' && card.dataset.pool !== pool.value)
      || (mixed.checked && card.dataset.mixed !== 'true');
    if (!card.hidden) visible += 1;
  }
  count.textContent = visible + ' / ' + cards.length + ' 件';
}
query.addEventListener('input', filter);
pool.addEventListener('change', filter);
mixed.addEventListener('change', filter);
document.querySelector('#filters').hidden = false;
filter();
</script>
</body>
</html>
"""


def card(folder, row, case):
    identifier = row["id"]
    name = escape(row["name"])
    vector = f"panels/clean-{identifier}.pdf"
    preview = f"web-previews/{identifier}.png"
    with fitz.open(folder / vector) as pdf:
        raster = pdf[0].get_pixmap(matrix=fitz.Matrix(3, 3), alpha=False)
        raster.save(folder / preview)

    family = case["family"]
    search = escape(f"{identifier} {row['name']} {family}".lower())
    pool = row["pool"]
    mixed = row["mixed_loops"].lower()
    witness = f"panels/witness-{identifier}.pdf"
    links = []
    if (folder / witness).is_file():
        links.append(f'<a href="{witness}">ループを強調した図</a>')
    source = case.get("source_url") or ""
    if urlsplit(source).scheme in {"http", "https"}:
        links.append(f'<a href="{escape(source)}">元データ</a>')

    return f"""
<article id="{escape(identifier)}" data-search="{search}" data-pool="{escape(pool)}" data-mixed="{mixed}">
<h2>{name}</h2>
<p>{escape(family)} · {row["n"]} 頂点 / {row["m"]} 辺</p>
<figure>
<a href="{vector}"><img src="{preview}" width="{raster.width}" height="{raster.height}" loading="lazy"
 alt="{name} の dot・Radial・Torus の比較。PDF を開く"></a>
<figcaption>交差数（dot / Radial / Torus） {row["dot_cross"]} / {row["radial_cross"]} / {row["torus_cross"]}。
戻り辺（dot / Radial） {row["dot_back"]} / {row["radial_back"]}。
Torus の境界通過（階層方向 / 層内方向） {row["torus_layer_wrap"]} / {row["torus_within_wrap"]}。</figcaption>
</figure>
<p class="links">{" ".join(links)}</p>
</article>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "replay", type=Path, help="Directory written by render_real_feedback.py"
    )
    folder = parser.parse_args().replay
    cases = {
        case["id"]: case for case in json.loads((folder / "results.json").read_text())
    }
    with (folder / "summary.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) != len(cases) or {row["id"] for row in rows} != cases.keys():
        raise ValueError(
            "The summary and layout results must list the same unique cases."
        )
    (folder / "web-previews").mkdir(exist_ok=True)
    cards = [card(folder, row, cases[row["id"]]) for row in rows]
    legacy = ""
    if (folder.parent / "real-layout-gallery/index.html").is_file():
        legacy = '<a href="../real-layout-gallery/index.html">従来の167件</a>'
    page = PAGE.replace("__TOTAL__", str(len(cards))).replace("__LEGACY__", legacy)
    (folder / "index.html").write_text(
        page.replace("__CARDS__", "\n".join(cards)), encoding="utf-8"
    )


if __name__ == "__main__":
    main()

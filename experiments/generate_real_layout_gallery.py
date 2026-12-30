#!/usr/bin/env python3
"""Render a static, side-by-side gallery using the upstream comparison renderers."""

import argparse
import csv
import html
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import nullcontext
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from urllib.parse import quote

from real_gallery_descriptions import describe

ROOT = Path(__file__).resolve().parents[1]
DRAWING_FAMILIES = {
    "elk_ptolemy",
    "elk_ptolemy_scope",
    "utrecht_north",
    "glados_graphviz",
    "graphviz_tests",
    "bpmn_layout",
    "bpmn_research",
    "bpmn_textbook",
    "erp_epc",
}
METHODS = {"dot": "Graphviz dot", "radial": "Radial", "torus": "提案法（Torus）"}


def render_html(cases):
    from generate_comparison_gallery import (
        _best_metrics_by_method,
        _format_metrics_grid,
    )

    families = sorted({case["family"] for case in cases})
    options = "".join(f"<option>{html.escape(family)}</option>" for family in families)
    benchmark_count = sum(case["cohort"] == "benchmark" for case in cases)
    cards = []
    ordered = sorted(cases, key=lambda case: case["family"] not in DRAWING_FAMILIES)
    for index, case in enumerate(ordered):
        loading = "eager" if index == 0 else "lazy"
        display_name = case["name"]
        if display_name == "None":
            display_name = case["family"].replace("_", " ").title()
        panels = []
        best_by_method = _best_metrics_by_method(case["results"])
        for method, label in METHODS.items():
            result = case["results"][method]
            if result["status"] == "ok":
                image = html.escape(result["image"], quote=True)
                alt = html.escape(f"{display_name} / {label}", quote=True)
                solver_note = (
                    '<p class="solver-note">求解時間上限あり</p>'
                    if any(
                        step.get("status") == 9
                        for step in result.get("solver_trace", [])
                    )
                    else ""
                )
                body = (
                    f'<a href="{image}" data-expand data-caption="{alt}"><img src="{image}" '
                    f'alt="{alt}の描画を拡大" loading="{loading}"></a>{solver_note}'
                )
            else:
                status = "時間上限" if result["status"] == "timeout" else "実行エラー"
                body = f"<p>描画できませんでした（{status}）</p>"
            grid = (
                _format_metrics_grid(result, best_by_method[method])
                if result["status"] == "ok"
                else ""
            )
            panels.append(
                f'<section class="panel"><h3>{label}</h3>{grid}{body}</section>'
            )
        name, case_id, family = map(
            html.escape, (display_name, case["id"], case["family"])
        )
        cohort = case["cohort"]
        source = html.escape(case["source_url"], quote=True)
        description = html.escape(describe(case))
        doi = case.get("details", {}).get("reference_doi", "")
        reference = (
            f' <a href="https://doi.org/{quote(doi, safe="/")}">原論文</a>'
            if re.fullmatch(r"10\.\d{4,9}/\S+", doi)
            else ""
        )
        source_size = ""
        if "source_nodes" in case and (case["source_nodes"], case["source_edges"]) != (
            case["nodes"],
            case["edges"],
        ):
            source_size = (
                f" · 元データ {case['source_nodes']} ノード・{case['source_edges']} 辺"
            )
        size = "yes" if 20 <= case["nodes"] <= 40 else "no"
        drawing = "yes" if case["family"] in DRAWING_FAMILIES else "no"
        badge = {"benchmark": "実験", "extra": "追加"}[cohort]
        if drawing == "yes":
            badge = "描画用データ"
        cards.append(
            f'<article data-family="{family}" data-cohort="{cohort}" data-size="{size}" data-drawing="{drawing}">'
            f'<h2>{name} <span class="badge">{badge}</span></h2>'
            f'<p class="meta">{case_id} · {case["nodes"]} ノード · {case["edges"]} 辺'
            f" · 最大強連結成分 {case['scc_max']} ノード{source_size}</p>"
            f'<p class="description">{description} <a href="{source}">出典</a>{reference}</p>'
            f'<div class="panels">{"".join(panels)}</div></article>'
        )
    return f"""<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>閉路を含む実グラフの描画比較</title>
<style>
* {{ box-sizing: border-box; }}
body {{ margin: 0; font: 1rem/1.5 system-ui, sans-serif; background: #f5f7fa; color: #1b2430; }}
body > header {{ background: white; border-bottom: 1px solid #dce2ea; padding: 1rem; }}
h1, h2, h3, p {{ margin: 0; }}
h1 {{ font-size: 1.35rem; }}
h2 {{ font-size: 1.1rem; }}
h3 {{ font-size: .95rem; }}
.controls {{ display: flex; flex-wrap: wrap; gap: .75rem; margin-top: .75rem; }}
input, select {{ font: inherit; max-width: 100%; }}
main {{ display: grid; gap: 1rem; max-width: 100rem; margin: 0 auto; padding: 1rem; }}
article, .panel {{ min-width: 0; background: white; border: 1px solid #dce2ea; border-radius: .5rem; padding: .75rem; }}
.meta, .panel p {{ color: #505e6f; font-size: .875rem; overflow-wrap: anywhere; }}
.panels {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: .75rem; margin-top: .75rem; }}
.panel a {{ display: block; height: clamp(15rem, 34vw, 31rem); margin: .5rem 0; }}
img {{ width: 100%; height: 100%; object-fit: contain; }}
.badge {{ background: #eaf0f8; color: #314e72; font-size: .75rem; padding: .12rem .4rem; border-radius: .3rem; }}
.description {{ margin-top: .4rem; }}
.panel a {{ cursor: zoom-in; }}
.metrics-grid {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: .25rem; margin-block-start: .4rem; }}
.metric-cell {{ display: grid; align-content: start; gap: .1rem; background: #eef2f6; border: 1px solid transparent; border-radius: .35rem; padding: .25rem .35rem; min-inline-size: 0; }}
.metric-label, .metric-sub {{ color: #505e6f; font-size: .75rem; }}
.metric-val {{ font-size: .875rem; font-weight: 600; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }}
.metric-sub {{ font-weight: 400; }}
.metric-best {{ background: #dcfce7; border-color: #86efac; }}
.metric-best .metric-label {{ color: #166534; font-weight: 700; }}
.metric-best .metric-val {{ color: #14532d; }}
.metric-legend {{ background: #dcfce7; border: 1px solid #86efac; border-radius: .3rem; padding-inline: .3rem; color: #14532d; font-weight: 600; }}
dialog {{ max-width: min(94vw, 105rem); max-height: 94vh; width: max-content; padding: .75rem; border: 0; border-radius: .5rem; overscroll-behavior: contain; }}
dialog::backdrop {{ background: rgb(20 30 45 / .72); overflow: hidden; overscroll-behavior: contain; }}
.dialog-bar {{ display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: .5rem; margin-bottom: .5rem; }}
.dialog-actions {{ display: flex; gap: .65rem; align-items: center; }}
#image-viewport {{ overflow: auto; max-height: 80vh; max-width: calc(94vw - 2rem); overscroll-behavior: contain; }}
#large-image {{ display: block; width: auto; height: auto; max-width: 100%; max-height: 80vh; margin: auto; }}
#large-image.actual-size {{ max-width: none; max-height: none; }}
@media (max-width: 48rem) {{ .panels {{ grid-template-columns: 1fr; }} }}
</style>
</head>
<body>
<header>
  <h1>閉路を含む実グラフの描画比較</h1>
  <p>既存実験 {benchmark_count} 件・公開データからの追加 {len(cases) - benchmark_count} 件。画像はクリックで拡大できます。</p>
  <p>全件が閉路を含む単純有向グラフで、辺数はノード数の3倍以下です。追加分は20〜40ノードです。</p>
  <p><span class="metric-legend">緑</span> は同じグラフの3手法で指標ごとの最良値です。同率も強調します。</p>
  <search class="controls">
    <label>データセット <select id="family"><option value="">すべて</option>{options}</select></label>
    <label>収録区分 <select id="cohort"><option value="">すべて</option><option value="drawing">描画ベンチマーク・プロセス図</option><option value="benchmark">既存実験</option><option value="extra">追加</option></select></label>
    <label><input id="within-size" type="checkbox">20〜40 ノードのみ</label>
    <label>検索 <input id="query" type="search"></label>
    <output id="count" aria-live="polite">{len(cases)} 件</output>
  </search>
</header>
<main>{"".join(cards)}</main>
<dialog id="image-dialog" aria-labelledby="image-title" closedby="any">
  <div class="dialog-bar">
    <h2 id="image-title"></h2>
    <div class="dialog-actions">
      <button id="zoom" type="button" aria-pressed="false">原寸</button>
      <a id="original" target="_blank" rel="noopener">画像を開く</a>
      <form method="dialog"><button autofocus>閉じる</button></form>
    </div>
  </div>
  <div id="image-viewport"><img id="large-image" alt=""></div>
</dialog>
<script>
const cohort = document.querySelector('#cohort');
const withinSize = document.querySelector('#within-size');
const family = document.querySelector('#family');
const query = document.querySelector('#query');
const count = document.querySelector('#count');
const cards = [...document.querySelectorAll('article')];
function filter() {{
  const term = query.value.trim().toLowerCase();
  let visible = 0;
  for (const card of cards) {{
    const matchesFamily = !family.value || card.dataset.family === family.value;
    const matchesCohort = cohort.value === 'drawing'
      ? card.dataset.drawing === 'yes'
      : !cohort.value || card.dataset.cohort === cohort.value;
    const matchesSize = !withinSize.checked || card.dataset.size === 'yes';
    card.hidden = !(matchesFamily && matchesCohort && matchesSize && card.textContent.toLowerCase().includes(term));
    visible += Number(!card.hidden);
  }}
  count.textContent = visible + ' 件';
}}
for (const control of [family, cohort, withinSize]) {{
  control.addEventListener('change', filter);
}}
query.addEventListener('input', filter);
filter();
const dialog = document.querySelector('#image-dialog');
const largeImage = document.querySelector('#large-image');
const title = document.querySelector('#image-title');
const original = document.querySelector('#original');
const zoom = document.querySelector('#zoom');
document.querySelector('main').addEventListener('click', (event) => {{
  const link = event.target.closest('[data-expand]');
  if (!link || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey ||
      typeof dialog.showModal !== 'function') return;
  event.preventDefault();
  title.textContent = link.dataset.caption;
  largeImage.alt = link.dataset.caption;
  largeImage.src = link.href;
  original.href = link.href;
  largeImage.classList.remove('actual-size');
  zoom.setAttribute('aria-pressed', 'false');
  zoom.textContent = '原寸';
  dialog.showModal();
}});
zoom.addEventListener('click', () => {{
  const actual = largeImage.classList.toggle('actual-size');
  zoom.setAttribute('aria-pressed', String(actual));
  zoom.textContent = actual ? '画面に収める' : '原寸';
}});
</script>
</body>
</html>
"""


def render_radial_image(graph, path, relative_path, dpi, case_seconds):
    """Recover the same drawing when geometric metric computation times out."""
    import generate_comparison_gallery as gallery
    import matplotlib.pyplot as plt
    from run_real_graph_four_methods import CaseTimeout, time_limit

    started = perf_counter()
    try:
        with time_limit(case_seconds):
            acyclic = gallery.remove_cycles(graph.nodes, graph.edges)
            edges = tuple(dict.fromkeys(acyclic.edges))
            ranks = gallery.assign_layers(acyclic.nodes, edges)
            proper = gallery.insert_dummy_nodes(acyclic.nodes, edges, ranks)
            embedding = gallery.reduce_crossings(proper.layers, proper.edges)
            positions = gallery.assign_coordinates(embedding)
            figure = gallery.create_radial_figure(
                acyclic.nodes,
                graph.edges,
                positions.cartesian,
                positions.polar,
                positions.radii,
                proper.chains,
                positions.winding,
                acyclic.reversed_edges,
            )
            try:
                figure.savefig(path, dpi=dpi, bbox_inches="tight", facecolor="white")
            finally:
                plt.close(figure)
    except CaseTimeout:
        return {
            "status": "timeout",
            "image": None,
            "metrics": {},
            "seconds": case_seconds,
        }
    return {
        "status": "ok",
        "image": relative_path,
        "seconds": round(perf_counter() - started, 4),
        "metrics": {"reverse_direction_edges": len(acyclic.reversed_edges)},
        "metrics_status": "geometric_metrics_timed_out",
    }


def render_case(task):
    import generate_comparison_gallery as gallery
    from PIL import Image
    from run_real_graph_four_methods import (
        CaseTimeout,
        _graph_from,
        _trace_solver,
        time_limit,
    )

    case, output, dpi, local_license, case_seconds, solve_seconds = task
    graph = _graph_from(case)
    renderers = (
        ("dot", gallery.run_dot_layout, {"dot_executable": "dot", "timeout": 60.0}),
        ("radial", gallery.run_radial_layout, {}),
        ("torus", gallery.run_torus_layout, {"local_license": local_license}),
    )
    case.setdefault("results", {})
    for method, render, options in renderers:
        rel = Path("images") / case["id"] / f"{method}.png"
        trace = []
        solver = (
            _trace_solver(solve_seconds, trace, local_license=local_license)
            if method == "torus" and solve_seconds
            else nullcontext()
        )
        if case.get("results", {}).get(method, {}).get("status") == "ok":
            continue
        try:
            with time_limit(case_seconds), solver:
                result = render(graph, output / rel, rel.as_posix(), dpi=dpi, **options)
        except CaseTimeout:
            result = {
                "status": "timeout",
                "image": None,
                "metrics": {},
                "seconds": case_seconds,
            }
        if result["status"] == "error" and not result.get("error"):
            result.update(
                status="timeout", error=f"Case time limit: {case_seconds} seconds"
            )
        if method == "radial" and result["status"] == "timeout":
            result = render_radial_image(
                graph, output / rel, rel.as_posix(), dpi, case_seconds
            )
        if method == "torus" and solve_seconds:
            result["solver_time_limit_seconds"] = solve_seconds
            result["solver_trace"] = trace

        if result["status"] == "ok" and case["cohort"] == "extra":
            webp = rel.with_suffix(".webp")
            with Image.open(output / rel) as image:
                image.save(output / webp, lossless=True)
            (output / rel).unlink()
            result["image"] = webp.as_posix()
        case["results"][method] = result
    print(
        case["id"], " ".join(r["status"] for r in case["results"].values()), flush=True
    )
    return case


def fingerprint(case):
    graph = {"nodes": case["graph_nodes"], "edges": case["graph_edges"]}
    return sha256(
        json.dumps(graph, separators=(",", ":"), sort_keys=True).encode()
    ).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "output/real-layout-gallery"
    )
    parser.add_argument(
        "--extra", type=Path, help="Validated JSON from fetch_real_gallery_inputs.py"
    )
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--case-seconds", type=float, default=90.0)
    parser.add_argument(
        "--solve-seconds", type=float, help="Optional per-model Torus solve limit"
    )
    parser.add_argument(
        "--html-only",
        action="store_true",
        help="Refresh metadata and HTML from completed renders",
    )

    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--case", action="append", dest="case_ids")
    parser.add_argument("--local-license", action="store_true")
    args = parser.parse_args()
    if args.html_only:
        args.resume = True
    source, cache, output = (
        p.resolve() for p in (args.source, args.cache, args.output)
    )
    extra = json.loads(args.extra.read_text()) if args.extra else {}
    os.chdir(source)
    sys.path[:0] = [str(source / "src"), str(source / "experiments")]
    import networkx as nx
    from run_real_graph_benchmarks import prepare
    from run_real_graph_four_methods import load_real_cases
    from torus_layout.models import PipelineConfig

    source_info = {
        row["id"]: row["source"] for row in prepare(cache) if row["screen"] == "run"
    }
    source_info["tfl-circle-hammersmith-city-outbound"] = (
        "https://tfl.gov.uk/info-for/open-data-users/"
    )
    benchmark = {
        case["id"]: case
        for case in load_real_cases(cache, source / "experiments/tfl_outbound.json")
    }
    with (
        ROOT
        / "output/real_feedback_gallery_20261215/paper-benchmark/input-fingerprints.csv"
    ).open(newline="") as stream:
        hashes = {row["case_id"]: row["graph_sha256"] for row in csv.DictReader(stream)}
    all_cases = {}
    existing_digests = set()
    for case_id, expected in hashes.items():
        case = benchmark[case_id]
        digest = fingerprint(case)
        if digest != expected:
            raise ValueError(f"Benchmark input fingerprint mismatch: {case_id}")
        all_cases[case_id] = {
            **case,
            "graph_sha256": digest,
            "cohort": "benchmark",
            "source_url": source_info[case_id],
        }
        existing_digests.add(digest)
    for case in extra.get("cases", []):
        digest = fingerprint(case)
        if digest not in existing_digests:
            all_cases[case["id"]] = {**case, "graph_sha256": digest, "cohort": "extra"}
            existing_digests.add(digest)
    selected = {}
    excluded_dags = {"benchmark": 0, "extra": 0}
    excluded_dense = {"benchmark": 0, "extra": 0}
    for case_id in dict.fromkeys(args.case_ids or all_cases):
        if case_id not in all_cases:
            parser.error(f"unknown real graph: {case_id}")
        case = all_cases[case_id]
        graph = nx.DiGraph(case["graph_edges"])
        graph.add_nodes_from(case["graph_nodes"])
        if (
            nx.number_of_selfloops(graph)
            or not nx.is_weakly_connected(graph)
            or graph.number_of_edges() != len(case["graph_edges"])
            or (len(graph), graph.number_of_edges()) != (case["nodes"], case["edges"])
        ):
            parser.error(f"invalid simple, weakly connected graph: {case_id}")
        if case["cohort"] == "extra" and not 20 <= len(graph) <= 40:
            parser.error(f"additional graph is outside the 20–40 node range: {case_id}")
        if nx.is_directed_acyclic_graph(graph):
            if args.case_ids:
                parser.error(f"graph is acyclic: {case_id}")
            excluded_dags[case["cohort"]] += 1
            continue
        if graph.number_of_edges() > 3 * len(graph):
            if args.case_ids:
                parser.error(f"graph has more than three edges per node: {case_id}")
            excluded_dense[case["cohort"]] += 1
            continue
        selected[case_id] = case

    def git(*arguments):
        return subprocess.check_output(
            ["git", "-C", str(source), *arguments], text=True
        ).strip()

    dpi = 110
    manifest = {
        "source_commit": git("rev-parse", "HEAD"),
        "source_tracked_changes": git("status", "--porcelain", "--untracked-files=no"),
        "graphviz": subprocess.run(
            ["dot", "-V"], capture_output=True, text=True, check=True
        ).stderr.strip(),
        "pipeline": asdict(PipelineConfig()),
        "dpi": dpi,
        "excluded_dags": excluded_dags,
        "excluded_dense": excluded_dense,
        "extra_screening": {
            key: value for key, value in extra.items() if key != "cases"
        },
    }
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / "manifest.json"
    previous = (
        json.loads(manifest_path.read_text())
        if args.resume and manifest_path.exists()
        else {}
    )
    settings = (
        "source_commit",
        "source_tracked_changes",
        "graphviz",
        "pipeline",
        "dpi",
    )
    if any(previous.get(key) != manifest[key] for key in settings):
        previous = {}
    for case in previous.get("cases", []):
        current = selected.get(case["id"])
        results = case["results"]
        if current and current["graph_sha256"] == case["graph_sha256"]:
            current["results"] = {
                method: result
                for method, result in results.items()
                if args.html_only
                or (result["status"] == "ok" and (output / result["image"]).is_file())
            }

    def publish():
        manifest["cases"] = [
            case
            for case in selected.values()
            if case.get("results", {}).keys() == METHODS.keys()
        ]
        for target, content in (
            (manifest_path, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"),
            (output / "index.html", render_html(manifest["cases"])),
        ):
            pending = target.with_suffix(".tmp")
            pending.write_text(content, encoding="utf-8")
            pending.replace(target)

    tasks = [
        (case, output, dpi, args.local_license, args.case_seconds, args.solve_seconds)
        for case in selected.values()
        if case.get("results", {}).keys() != METHODS.keys()
    ]
    if args.html_only and tasks:
        parser.error(
            "--html-only requires a saved result for every selected graph and method"
        )
    if tasks:
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            futures = [pool.submit(render_case, task) for task in tasks]
            for index, future in enumerate(as_completed(futures), start=1):
                case = future.result()
                selected[case["id"]] = case
                if index % 12 == 0:
                    publish()
    publish()
    print(output / "index.html")


if __name__ == "__main__":
    main()

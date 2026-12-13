"""Generate analysis charts and representative 3-method comparison figures."""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
from statistics import median
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT / "src"), str(ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from generate_comparison_gallery import (
    run_dot_layout,
    run_radial_layout,
    run_torus_layout,
)
from torus_layout.models import Graph


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists() or not path.read_text(encoding="utf-8").strip():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _f(val: str | None) -> float:
    if val is None or val == "":
        return float("nan")
    return float(val)


def plot_suitability_heatmap(out_dir: Path) -> None:
    rows = [
        r
        for r in _read_csv(out_dir / "paired_by_family.csv")
        if r["subset"] == "all_ok" and r["baseline"] == "dot"
    ]
    if not rows:
        return
    # Order families conceptually
    order = [
        "ws_ring",
        "torus_grid",
        "parallel_cycles",
        "long_cycle_chords",
        "long_cycle_sparse",
        "scc_chain_equal",
        "scc_chain_mixed",
        "cyclic_multi",
        "mixed_cycle_dag",
        "ws_random",
        "feedback_layered",
        "general_random",
        "dag",
    ]
    row_map = {r["family"]: r for r in rows}
    families = [f for f in order if f in row_map]
    cols = [
        ("used_layers_ratio_med", "Layer Ratio\n(T/D)"),
        ("mean_length_in_layer_pitch_ratio_med", "Pitch Len\nRatio (T/D)"),
        ("edge_length_cv_ratio_med", "Length CV\nRatio (T/D)"),
        ("bends_per_edge_ratio_med", "Bends\nRatio (T/D)"),
        ("geometric_crossings_ratio_med", "Crossings\nRatio (T/D)"),
        ("torus_median_x_seam_frac", "X-Seam\nFrac"),
        ("torus_median_y_seam_frac", "Y-Seam\nFrac"),
    ]
    mat = np.array(
        [[_f(row_map[f][c[0]]) for c in cols] for f in families], dtype=float
    )
    # Normalize color scale around 1.0 for ratios (<1 green = better for torus, >1 red = worse)
    # For seam fracs (last 2 cols), use neutral blue-orange scale.
    fig, ax = plt.subplots(figsize=(10.5, max(5.5, 0.45 * len(families) + 1.5)))
    color_mat = np.zeros_like(mat)
    for j in range(5):
        # log2 ratio clipped to [-1.5, 1.5]
        vals = np.where(np.isnan(mat[:, j]) | (mat[:, j] <= 0), 1.0, mat[:, j])
        color_mat[:, j] = np.clip(np.log2(vals), -1.5, 1.5)
    for j in (5, 6):
        color_mat[:, j] = np.clip(mat[:, j] * 3.0, 0.0, 1.5)

    ax.imshow(color_mat, cmap="RdYlGn_r", aspect="auto", vmin=-1.5, vmax=1.5)
    ax.set_xticks(range(len(cols)))
    ax.set_xticklabels([c[1] for c in cols], fontsize=9.5)
    ax.set_yticks(range(len(families)))
    ax.set_yticklabels(families, fontsize=9.5)
    for i in range(len(families)):
        for j in range(len(cols)):
            v = mat[i, j]
            txt = f"{v:.2f}" if not np.isnan(v) else "-"
            ax.text(j, i, txt, ha="center", va="center", fontsize=8.5, color="#111111")
    ax.set_title(
        "Suitability Profile by Graph Family (Torus vs Graphviz dot; < 1.0 favors Torus)",
        fontsize=12,
        pad=12,
    )
    fig.tight_layout()
    fig.savefig(out_dir / "fig_suitability_heatmap.png", dpi=200)
    plt.close(fig)


def plot_hypothesis_layer_folding(out_dir: Path) -> None:
    rows = _read_csv(out_dir / "hypothesis_layer_folding.csv")
    fb_rows = [r for r in rows if r["experiment"] == "sweep_fold_feedback"]
    ch_rows = [r for r in rows if r["experiment"] == "sweep_chain_count"]
    if not fb_rows and not ch_rows:
        return

    fig, axes = plt.subplots(1, 2, figsize=(12.0, 4.8))

    ax = axes[0]
    if fb_rows:
        xs = [int(r["param"]) for r in fb_rows]
        t_layers = [float(r["torus_layers_med"]) for r in fb_rows]
        d_layers = [float(r["dot_layers_med"]) for r in fb_rows]
        wraps = [float(r["max_cycle_wraps_med"]) for r in fb_rows]
        ax.plot(xs, t_layers, "o-", color="#1f77b4", lw=2, label="Torus layers")
        ax.plot(xs, d_layers, "s--", color="#d62728", lw=2, label="dot layers")
        ax2 = ax.twinx()
        ax2.plot(xs, wraps, "^:", color="#2ca02c", lw=1.8, label="Cycle wraps (right)")
        ax2.set_ylabel("Cycle wraps on torus boundary", color="#2ca02c", fontsize=9.5)
        ax.set_xlabel("Backward feedback shortcuts on n=60 cycle", fontsize=10)
        ax.set_ylabel("Used layers (median)", fontsize=10)
        ax.set_title("RQ1a: Long Cycle Folding via Feedback Shortcuts", fontsize=11)
        ax.grid(alpha=0.3)
        h1, l1 = ax.get_legend_handles_labels()
        h2, l2 = ax2.get_legend_handles_labels()
        ax.legend(h1 + h2, l1 + l2, loc="center right", fontsize=8.5)

    ax = axes[1]
    if ch_rows:
        ks = [int(r["param"]) for r in ch_rows]
        t_layers = [float(r["torus_layers_med"]) for r in ch_rows]
        d_layers = [float(r["dot_layers_med"]) for r in ch_rows]
        ax.plot(ks, t_layers, "o-", color="#1f77b4", lw=2, label="Torus layers")
        ax.plot(ks, d_layers, "s--", color="#d62728", lw=2, label="dot layers")
        ax.set_xlabel(
            "Number of chained length-12 cycles k (n = 12k <= 300)", fontsize=10
        )
        ax.set_ylabel("Used layers (median)", fontsize=10)
        ax.set_title("RQ1b: Layer Compression on Chained Cycles", fontsize=11)
        ax.grid(alpha=0.3)
        ax.legend(loc="upper left", fontsize=9)

    fig.tight_layout()
    fig.savefig(out_dir / "fig_hypothesis_layer_folding.png", dpi=200)
    plt.close(fig)


def plot_hypothesis_edge_length(out_dir: Path) -> None:
    pm_rows = _read_csv(out_dir / "hypothesis_edge_straightening.csv")
    fam_rows = [
        r
        for r in _read_csv(out_dir / "paired_by_family.csv")
        if r["subset"] == "all_ok" and r["baseline"] == "dot"
    ]
    if not pm_rows and not fam_rows:
        return

    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.8))

    ax = axes[0]
    if pm_rows:
        labels = [f"{r['pattern']}\n({r['topology']})" for r in pm_rows]
        t_len = [float(r["torus_pitch_len_med"]) for r in pm_rows]
        d_len = [float(r["dot_pitch_len_med"]) for r in pm_rows]
        x = np.arange(len(labels))
        w = 0.36
        ax.bar(x - w / 2, t_len, w, color="#1f77b4", label="Torus")
        ax.bar(x + w / 2, d_len, w, color="#d62728", alpha=0.85, label="Graphviz dot")
        ax.set_xticks(x)
        ax.set_xticklabels(labels, fontsize=8, rotation=20, ha="right")
        ax.set_ylabel("Mean edge length / layer pitch", fontsize=10)
        ax.set_title("RQ2a: Period Match vs Mismatch (4 Cycles)", fontsize=11)
        ax.grid(axis="y", alpha=0.3)
        ax.legend(fontsize=9)

    ax = axes[1]
    target_fams = [
        "parallel_cycles",
        "ws_ring",
        "torus_grid",
        "scc_chain_equal",
        "scc_chain_mixed",
        "long_cycle_chords",
        "general_random",
    ]
    rmap = {r["family"]: r for r in fam_rows}
    fams = [f for f in target_fams if f in rmap]
    if fams:
        x = np.arange(len(fams))
        pitch_r = [_f(rmap[f]["mean_length_in_layer_pitch_ratio_med"]) for f in fams]
        cv_r = [_f(rmap[f]["edge_length_cv_ratio_med"]) for f in fams]
        bend_r = [_f(rmap[f]["bends_per_edge_ratio_med"]) for f in fams]
        w = 0.25
        ax.bar(x - w, pitch_r, w, label="Pitch len ratio (T/D)")
        ax.bar(x, cv_r, w, label="Length CV ratio (T/D)")
        ax.bar(x + w, bend_r, w, label="Bends ratio (T/D)")
        ax.axhline(1.0, color="#333333", ls="--", lw=1)
        ax.set_xticks(x)
        ax.set_xticklabels(fams, fontsize=8, rotation=20, ha="right")
        ax.set_ylabel("Ratio (Torus / dot, < 1 = better)", fontsize=10)
        ax.set_title(
            "RQ2b: Edge Length & Straightness Across Multi-Loop Families", fontsize=11
        )
        ax.grid(axis="y", alpha=0.3)
        ax.legend(fontsize=8.5)

    fig.tight_layout()
    fig.savefig(out_dir / "fig_hypothesis_edge_length.png", dpi=200)
    plt.close(fig)


def plot_feature_regime_map(out_dir: Path) -> None:
    inputs = {c["case_id"]: c for c in _load_jsonl(out_dir / "inputs.jsonl")}
    rows = _load_jsonl(out_dir / "rows.jsonl")
    by_cm: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for r in rows:
        by_cm[r["case_id"]][r["method"]] = r

    pts = []
    for cid, c in inputs.items():
        if c["family"] == "dag":
            continue
        t = by_cm.get(cid, {}).get("torus")
        d = by_cm.get(cid, {}).get("dot")
        if not t or not d or t["status"] != "ok" or d["status"] != "ok":
            continue
        if d["geometric_crossings"] <= 0 or d["mean_length_in_layer_pitch"] <= 0:
            continue
        pts.append(
            {
                "mfas": t["mfas_fraction"],
                "edge_ratio": c["features"]["edge_ratio"],
                "depth": c["features"]["condensation_dag_depth"],
                "scc_frac": c["features"]["largest_scc_fraction"],
                "cross_ratio": t["geometric_crossings"] / d["geometric_crossings"],
                "pitch_ratio": t["mean_length_in_layer_pitch"]
                / d["mean_length_in_layer_pitch"],
            }
        )
    if not pts:
        return

    fig, axes = plt.subplots(1, 2, figsize=(12.0, 4.8))
    ax = axes[0]
    sc = ax.scatter(
        [p["mfas"] for p in pts],
        [p["edge_ratio"] for p in pts],
        c=[np.clip(np.log2(max(0.125, p["cross_ratio"])), -2, 2) for p in pts],
        cmap="RdYlGn_r",
        alpha=0.72,
        s=24,
        vmin=-2,
        vmax=2,
    )
    ax.set_xlabel("MFAS fraction (T* / |E|)", fontsize=10)
    ax.set_ylabel("Edge-to-node ratio (|E| / n)", fontsize=10)
    ax.set_title(
        "RQ3a: Crossings Ratio log2(Torus/dot) in (MFAS, Density)", fontsize=10.5
    )
    ax.grid(alpha=0.3)
    fig.colorbar(sc, ax=ax, label="log2(Torus/dot crossings)")

    ax = axes[1]
    sc2 = ax.scatter(
        [p["depth"] for p in pts],
        [p["scc_frac"] for p in pts],
        c=[np.clip(np.log2(max(0.125, p["pitch_ratio"])), -2, 2) for p in pts],
        cmap="RdYlGn_r",
        alpha=0.72,
        s=24,
        vmin=-2,
        vmax=2,
    )
    ax.set_xlabel("Condensation DAG depth", fontsize=10)
    ax.set_ylabel("Largest SCC fraction", fontsize=10)
    ax.set_title(
        "RQ3b: Pitch Length Ratio log2(Torus/dot) in (Depth, SCC)", fontsize=10.5
    )
    ax.grid(alpha=0.3)
    fig.colorbar(sc2, ax=ax, label="log2(Torus/dot pitch len)")

    fig.tight_layout()
    fig.savefig(out_dir / "fig_feature_regime_map.png", dpi=200)
    plt.close(fig)


def plot_scaling_to_300(out_dir: Path) -> None:
    rows = _read_csv(out_dir / "scaling_by_size.csv")
    if not rows:
        return
    ns = [int(r["n"]) for r in rows]
    tot = [int(r["total"]) for r in rows]
    ok_rate = [int(r["torus_ok"]) / max(1, t) * 100.0 for r, t in zip(rows, tot)]
    opt_rate = [int(r["torus_optimal"]) / max(1, t) * 100.0 for r, t in zip(rows, tot)]

    fig, axes = plt.subplots(1, 2, figsize=(12.0, 4.6))
    ax = axes[0]
    ax.plot(ns, ok_rate, "o-", color="#1f77b4", lw=2, label="Completed (%)")
    ax.plot(
        ns, opt_rate, "s--", color="#2ca02c", lw=2, label="Solver-proven optimal (%)"
    )
    ax.set_ylim(-5, 105)
    ax.set_xlabel("Nodes (n <= 300)", fontsize=10)
    ax.set_ylabel("Rate (%)", fontsize=10)
    ax.set_title("Completion and Optimality Rate up to n=300", fontsize=11)
    ax.grid(alpha=0.3)
    ax.legend(fontsize=9)

    ax = axes[1]
    for col, label in (
        ("search_med_s", "Layer search"),
        ("balance_med_s", "Layer balance"),
        ("crossing_med_s", "Crossing reduction"),
        ("coord_med_s", "Coordinates (BK)"),
        ("torus_layout_med_s", "Total Torus"),
        ("dot_med_s", "Graphviz dot"),
    ):
        vals = [_f(r[col]) for r in rows]
        ax.plot(ns, vals, "o-", lw=1.7, label=label)
    ax.set_yscale("log")
    ax.set_xlabel("Nodes (n <= 300)", fontsize=10)
    ax.set_ylabel("Median runtime (seconds, log scale)", fontsize=10)
    ax.set_title("Runtime Scaling by Stage up to n=300", fontsize=11)
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8)

    fig.tight_layout()
    fig.savefig(out_dir / "fig_scaling_to_300.png", dpi=200)
    plt.close(fig)


def _select_gallery_cases(out_dir: Path) -> list[tuple[str, str, str]]:
    """Select 8 representative cases: (slug, title, case_id)."""
    inputs = {c["case_id"]: c for c in _load_jsonl(out_dir / "inputs.jsonl")}
    rows = _load_jsonl(out_dir / "rows.jsonl")
    by_cm: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for r in rows:
        by_cm[r["case_id"]][r["method"]] = r

    def best_case(pred, score_fn, *, small_max_n: int = 60):
        cands = []
        for cid, c in inputs.items():
            if c["n"] > small_max_n:
                continue
            t = by_cm.get(cid, {}).get("torus")
            d = by_cm.get(cid, {}).get("dot")
            if not t or not d or t["status"] != "ok" or d["status"] != "ok":
                continue
            if pred(c, t, d):
                cands.append((score_fn(c, t, d), cid))
        if not cands:
            return None
        cands.sort(key=lambda x: x[0])
        return cands[0][1]

    selected: list[tuple[str, str, str]] = []

    c1 = best_case(
        lambda c, t, d: (
            c["family"] in ("long_cycle_chords", "sweep_fold_feedback")
            and t.get("max_planted_cycle_wraps", 0) >= 2
            and t["used_layers"] < d["used_layers"]
        ),
        lambda c, t, d: (t["used_layers"] / d["used_layers"], abs(c["n"] - 30)),
    )
    if c1:
        selected.append(("01_rq1_cycle_folding", "RQ1 Success: Long Cycle Folding", c1))

    c2 = best_case(
        lambda c, t, d: (
            c["family"] in ("scc_chain_equal", "sweep_chain_count")
            and t["used_layers"] < d["used_layers"]
        ),
        lambda c, t, d: (t["used_layers"] / d["used_layers"], abs(c["n"] - 48)),
    )
    if c2:
        selected.append(("02_rq1_chained_cycles", "RQ1 Success: Chained Cycles", c2))

    c3 = best_case(
        lambda c, t, d: c["family"] == "parallel_cycles",
        lambda c, t, d: (
            t["mean_length_in_layer_pitch"]
            / max(0.01, d["mean_length_in_layer_pitch"]),
            abs(c["n"] - 30),
        ),
    )
    if c3:
        selected.append(("03_rq2_parallel_cycles", "RQ2 Success: Parallel Cycles", c3))

    c4 = best_case(
        lambda c, t, d: c["family"] in ("ws_ring", "torus_grid"),
        lambda c, t, d: (
            t["geometric_crossings"] / max(1, d["geometric_crossings"]),
            abs(c["n"] - 30),
        ),
    )
    if c4:
        selected.append(("04_rq2_ws_ring_or_grid", "RQ2 Success: Ring / Grid", c4))

    # Orientation pair from ws_ring + ws_random sharing skeleton_id
    ring_cid = best_case(
        lambda c, t, d: c["family"] == "ws_ring" and 20 <= c["n"] <= 36,
        lambda c, t, d: (
            t["geometric_crossings"] / max(1, d["geometric_crossings"]),
            c["n"],
        ),
    )
    if ring_cid:
        skel_id = inputs[ring_cid]["skeleton_id"]
        selected.append(("05a_ws_ring_pair", "Orientation Pair: WS Ring", ring_cid))
        rand_cid = next(
            (
                cid
                for cid, c in inputs.items()
                if c["family"] == "ws_random" and c["skeleton_id"] == skel_id
            ),
            None,
        )
        if rand_cid:
            selected.append(
                ("05b_ws_random_pair", "Orientation Pair: WS Random", rand_cid)
            )

    c6 = best_case(
        lambda c, t, d: c["family"] in ("scc_chain_mixed", "sweep_period_mismatch"),
        lambda c, t, d: (abs(c["n"] - 48), t["used_layers"] / d["used_layers"]),
    )
    if c6:
        selected.append(("06_period_mismatch", "Period Mismatch: Mixed Cycles", c6))

    c7 = best_case(
        lambda c, t, d: (
            c["family"] in ("general_random", "feedback_layered")
            and t["geometric_crossings"] > d["geometric_crossings"]
        ),
        lambda c, t, d: (
            -t["geometric_crossings"] / max(1, d["geometric_crossings"]),
            abs(c["n"] - 30),
        ),
    )
    if c7:
        selected.append(
            (
                "07_unsuitable_dense_random",
                "Unsuitable Case: General Random / Dense",
                c7,
            )
        )

    c8 = best_case(
        lambda c, t, d: c["n"] >= 80 and c["family"] in ("ws_ring", "scc_chain_equal"),
        lambda c, t, d: (-c["n"], t["geometric_crossings"]),
        small_max_n=180,
    )
    if c8:
        selected.append(("08_large_scale_case", "Large-Scale Case (n >= 80)", c8))

    return selected


def _compose_three_panel(
    panel_paths: list[tuple[str, Path | None, str]], out_path: Path, title: str
) -> None:
    imgs: list[tuple[str, Image.Image, str]] = []
    for label, p, caption in panel_paths:
        if p is not None and p.exists():
            im = Image.open(p).convert("RGB")
        else:
            im = Image.new("RGB", (600, 450), (245, 245, 245))
        imgs.append((label, im, caption))

    target_h = 680
    resized: list[tuple[str, Image.Image, str]] = []
    for label, im, caption in imgs:
        w, h = im.size
        scale = target_h / max(1, h)
        new_w = max(320, int(round(w * scale)))
        resized.append(
            (label, im.resize((new_w, target_h), Image.Resampling.LANCZOS), caption)
        )

    pad = 24
    header_h = 54
    footer_h = 56
    total_w = sum(im.size[0] for _, im, _ in resized) + pad * (len(resized) + 1)
    total_h = header_h + target_h + footer_h + pad
    canvas = Image.new("RGB", (total_w, total_h), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    font_title = ImageFont.load_default(size=20)
    font_sub = ImageFont.load_default(size=14)
    draw.text((pad, 14), title, fill=(17, 17, 17), font=font_title)

    x = pad
    for label, im, caption in resized:
        canvas.paste(im, (x, header_h))
        draw.rectangle(
            [x, header_h, x + im.size[0], header_h + im.size[1]],
            outline=(210, 210, 210),
            width=1,
        )
        draw.text(
            (x + 6, header_h + target_h + 8),
            f"{label}: {caption}",
            fill=(34, 34, 34),
            font=font_sub,
        )
        x += im.size[0] + pad

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def generate_representative_gallery(
    out_dir: Path, *, local_license: bool = False, dot_exe: str = "dot"
) -> None:
    inputs = {c["case_id"]: c for c in _load_jsonl(out_dir / "inputs.jsonl")}
    rows = _load_jsonl(out_dir / "rows.jsonl")
    by_cm: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for r in rows:
        by_cm[r["case_id"]][r["method"]] = r

    selected = _select_gallery_cases(out_dir)
    gal_dir = out_dir / "gallery"
    tmp_dir = gal_dir / "_panels"
    gal_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    manifest = []
    for slug, title, cid in selected:
        c = inputs[cid]
        graph = Graph(tuple(c["nodes"]), tuple(tuple(e) for e in c["edges"]))
        dot_png = tmp_dir / f"{slug}_dot.png"
        rad_png = tmp_dir / f"{slug}_radial.png"
        tor_png = tmp_dir / f"{slug}_torus.png"

        run_dot_layout(
            graph, dot_png, str(dot_png), dot_executable=dot_exe, timeout=30.0, dpi=180
        )
        if c["n"] <= 120:
            run_radial_layout(graph, rad_png, str(rad_png), dpi=180)
        run_torus_layout(
            graph, tor_png, str(tor_png), dpi=180, local_license=local_license
        )

        def cap(m: str) -> str:
            r = by_cm.get(cid, {}).get(m, {})
            if r.get("status") != "ok":
                return r.get("status", "n/a")
            return (
                f"L={r['used_layers']}, rev={r['reverse_direction_edges']}, "
                f"cross={r['geometric_crossings']}, bends={r['bends']}, "
                f"pitchLen={r['mean_length_in_layer_pitch']:.2f}"
            )

        out_png = gal_dir / f"{slug}.png"
        _compose_three_panel(
            [
                ("Graphviz dot", dot_png if dot_png.exists() else None, cap("dot")),
                ("Radial", rad_png if rad_png.exists() else None, cap("radial")),
                (
                    "Torus (proposed)",
                    tor_png if tor_png.exists() else None,
                    cap("torus"),
                ),
            ],
            out_png,
            f"{title} | {cid} (n={c['n']}, m={c['m']})",
        )
        manifest.append(
            {"slug": slug, "title": title, "case_id": cid, "image": str(out_png)}
        )
    (gal_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--local-license", action="store_true")
    parser.add_argument("--dot", default="dot")
    parser.add_argument("--skip-gallery", action="store_true")
    args = parser.parse_args()

    plot_suitability_heatmap(args.output_dir)
    plot_hypothesis_layer_folding(args.output_dir)
    plot_hypothesis_edge_length(args.output_dir)
    plot_feature_regime_map(args.output_dir)
    plot_scaling_to_300(args.output_dir)
    if not args.skip_gallery:
        generate_representative_gallery(
            args.output_dir, local_license=args.local_license, dot_exe=args.dot
        )


if __name__ == "__main__":
    main()

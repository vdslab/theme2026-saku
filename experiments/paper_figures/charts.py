"""Publication-quality quantitative charts driven directly by experiment CSVs."""

from __future__ import annotations

from collections import defaultdict
import csv
from pathlib import Path
from statistics import median
from typing import Any

import matplotlib.pyplot as plt
import numpy as np

from .style import (
    DOUBLE_COL_WIDTH,
    FAMILY_COLORS,
    FAMILY_LABELS,
    METHOD_COLORS,
    METHOD_LABELS,
    SINGLE_COL_WIDTH,
    apply_ieee_style,
    save_figure,
)


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _med(vals: list[float]) -> float:
    return float(median(vals)) if vals else 0.0


def generate_synthetic_4methods_chart(
    synth_dir: Path, out_dir: Path, stem: str = "chart_synthetic_4methods"
) -> dict[str, Any]:
    """5-family 4-method comparison on geometric crossings, bends, and backward edge ratio."""
    apply_ieee_style()
    rows = _read_csv(synth_dir / "results.csv")
    families = ("ws_ring", "ws_random", "scc_chain", "random", "dag")
    fam_short = ("WS-Ring", "WS-Rand", "SCC-Chain", "Random", "DAG")
    methods = ("torus", "cylinder", "dot", "radial")

    grouped: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for r in rows:
        if r.get("status") == "ok" and r["family"] in families:
            grouped[(r["family"], r["method"])].append(r)

    fig, axes = plt.subplots(1, 3, figsize=(DOUBLE_COL_WIDTH, 2.35), sharex=True)
    x = np.arange(len(families))
    w = 0.19

    metrics = [
        ("geometric_crossings", "Geometric Crossings (Median)", "(a) Crossings", 1.0),
        ("bends", "Edge Bends (Median)", "(b) Bends", 1.0),
        ("reverse_direction_fraction", "Backward Arcs (%)", "(c) Backward Arcs", 100.0),
    ]
    for ax, (col, ylabel, title, scale) in zip(axes, metrics, strict=True):
        for i, m in enumerate(methods):
            vals = [
                _med([float(r[col]) * scale for r in grouped[(fam, m)] if r.get(col)])
                for fam in families
            ]
            ax.bar(
                x + (i - 1.5) * w,
                vals,
                width=w,
                color=METHOD_COLORS[m],
                label=METHOD_LABELS[m],
                edgecolor="white",
                linewidth=0.3,
            )
        ax.set_title(title, fontsize=8.2)
        ax.set_ylabel(ylabel, fontsize=7.5)
        ax.set_xticks(x)
        ax.set_xticklabels(fam_short, rotation=22, ha="right", fontsize=6.8)
        ax.grid(axis="x", visible=False)

    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="upper center",
        bbox_to_anchor=(0.5, 1.05),
        ncol=4,
        frameon=False,
        fontsize=7.2,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.93), w_pad=0.9)
    paths = save_figure(fig, out_dir, stem)
    return {"id": stem, "category": "chart", "width_rec": "2col", **paths}


def generate_cycle_control_chart(
    synth_dir: Path, out_dir: Path, stem: str = "chart_cycle_control_slope"
) -> dict[str, Any]:
    """Paired slope chart for cycle_ring vs cycle_random (Torus - dot crossing diff)."""
    apply_ieee_style()
    rows = _read_csv(synth_dir / "results.csv")
    by_case: dict[str, dict[str, float]] = defaultdict(dict)
    for r in rows:
        if r.get("status") == "ok" and r["family"] in ("cycle_ring", "cycle_random"):
            by_case[r["case_id"]][r["method"]] = float(r["geometric_crossings"])

    pairs: dict[str, dict[str, float]] = defaultdict(dict)
    for cid, m in by_case.items():
        if "torus" in m and "dot" in m:
            fam, rest = cid.split("-", 1)
            pairs[rest][fam] = m["torus"] - m["dot"]

    fig, ax = plt.subplots(figsize=(SINGLE_COL_WIDTH, 2.35))
    ax.axhline(0, color="#6B7280", ls="--", lw=0.8)
    for rest, vals in sorted(pairs.items()):
        if "cycle_ring" in vals and "cycle_random" in vals:
            y0, y1 = vals["cycle_ring"], vals["cycle_random"]
            ax.plot(
                [0, 1],
                [y0, y1],
                color="#0072B2",
                alpha=0.55,
                lw=1.0,
                marker="o",
                ms=3.5,
            )
    ax.set_xticks([0, 1])
    ax.set_xticklabels(
        ["Ring-oriented\nchords", "Random-oriented\nchords"], fontsize=7.5
    )
    ax.set_ylabel("Crossing Diff (Torus - dot)", fontsize=7.8)
    ax.set_title("Effect of Chord Orientation (16 Pairs)", fontsize=8.2)
    ax.set_xlim(-0.25, 1.25)
    ax.grid(axis="x", visible=False)
    fig.tight_layout()
    paths = save_figure(fig, out_dir, stem)
    return {"id": stem, "category": "chart", "width_rec": "1col", **paths}


def generate_real_graphs_chart(
    real_dir: Path, out_dir: Path, stem: str = "chart_real_graphs_4methods"
) -> dict[str, Any]:
    """Real-world cyclic (44) & DAG (39) benchmark summary: crossings, bends, backward arcs."""
    apply_ieee_style()
    rows = _read_csv(real_dir / "summary.csv")
    methods = ("torus", "cylinder", "dot", "radial")
    cats = ("cyclic", "dag")
    cat_labels = ("Cyclic (n=44)", "DAG (n=39)")

    lookup = {(r["category"], r["method"]): r for r in rows}
    fig, axes = plt.subplots(1, 3, figsize=(DOUBLE_COL_WIDTH, 2.25))
    x = np.arange(len(cats))
    w = 0.19
    panels = [
        ("median_crossings", "Crossings (Median)", "(a) Geometric Crossings", 1.0),
        ("median_bends", "Bends (Median)", "(b) Edge Bends", 1.0),
        ("median_rev_fraction", "Backward Arcs (%)", "(c) Backward Arcs", 100.0),
    ]
    for ax, (col, ylabel, title, scale) in zip(axes, panels, strict=True):
        for i, m in enumerate(methods):
            vals = [float(lookup[(c, m)][col]) * scale for c in cats]
            ax.bar(
                x + (i - 1.5) * w,
                vals,
                width=w,
                color=METHOD_COLORS[m],
                label=METHOD_LABELS[m],
            )
        ax.set_title(title, fontsize=8.0)
        ax.set_ylabel(ylabel, fontsize=7.5)
        ax.set_xticks(x)
        ax.set_xticklabels(cat_labels, fontsize=7.5)
        ax.grid(axis="x", visible=False)

    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="upper center",
        bbox_to_anchor=(0.5, 1.05),
        ncol=4,
        frameon=False,
        fontsize=7.2,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.92), w_pad=0.9)
    paths = save_figure(fig, out_dir, stem)
    return {"id": stem, "category": "chart", "width_rec": "2col", **paths}


def generate_ablation_chart(
    ablation_dir: Path, out_dir: Path, stem: str = "chart_pipeline_ablation"
) -> dict[str, Any]:
    """Pipeline ablation (40 graphs): paired differences vs full default."""
    apply_ieee_style()
    rows = _read_csv(ablation_dir / "summary.csv")
    order = [
        ("full", "Full (Ours)"),
        ("no_warm_start", "No warm start"),
        ("diff_square", "Diff-square"),
        ("no_balance", "No balance"),
        ("fixed_layers", "Fixed layers"),
        ("no_sifting", "No sifting"),
        ("no_dp", "No seam DP"),
        ("standard_bk", "Standard BK"),
    ]
    lookup = {r["variant"]: r for r in rows}
    labels = [lbl for k, lbl in order if k in lookup]
    keys = [k for k, _ in order if k in lookup]

    fig, axes = plt.subplots(1, 3, figsize=(DOUBLE_COL_WIDTH, 2.35), sharey=True)
    y = np.arange(len(keys))
    specs = [
        (
            "median_crossings",
            "Crossings (Median)",
            "(a) Geometric Crossings",
            "#0072B2",
        ),
        ("median_y_seam", "Y-Seam Arcs (Median)", "(b) Intra-Layer Seams", "#009E73"),
        ("median_bends", "Bends (Median)", "(c) Edge Bends", "#D55E00"),
    ]
    for ax, (col, xlabel, title, color) in zip(axes, specs, strict=True):
        vals = [float(lookup[k][col]) for k in keys]
        colors = ["#111827" if k == "full" else color for k in keys]
        ax.barh(y, vals, color=colors, alpha=0.88, height=0.65)
        ax.set_yticks(y)
        ax.set_yticklabels(labels, fontsize=7.0)
        ax.invert_yaxis()
        ax.set_xlabel(xlabel, fontsize=7.4)
        ax.set_title(title, fontsize=8.0)
        ax.grid(axis="y", visible=False)

    fig.tight_layout(w_pad=0.8)
    paths = save_figure(fig, out_dir, stem)
    return {"id": stem, "category": "chart", "width_rec": "2col", **paths}


def generate_layer_balance_chart(
    layer_dir: Path, out_dir: Path, stem: str = "chart_layer_balance_5methods"
) -> dict[str, Any]:
    """Step 2 balance methods comparison under shared Step 1 (L, T)."""
    apply_ieee_style()
    rows = _read_csv(layer_dir / "balance_summary.csv")
    order = ["diff", "diff_square", "qp", "barycenter", "no_balance"]
    names = ["diff (Ours)", "diff_sq", "qp", "barycenter", "no_bal"]
    lookup = {r["variant"]: r for r in rows}

    fig, axes = plt.subplots(1, 3, figsize=(DOUBLE_COL_WIDTH, 2.15))
    x = np.arange(len(order))
    specs = [
        ("median_dummies", "Dummy Nodes (Median)", "(a) Dummy Nodes", "#0072B2"),
        ("median_crossings", "Crossings (Median)", "(b) Final Crossings", "#009E73"),
        ("median_balance_s", "Step 2 Time (s)", "(c) Balance Runtime", "#D55E00"),
    ]
    for ax, (col, ylabel, title, color) in zip(axes, specs, strict=True):
        vals = [float(lookup[k][col]) if lookup[k].get(col) else 0.0 for k in order]
        colors = ["#111827" if k == "diff" else color for k in order]
        ax.bar(x, vals, color=colors, width=0.58, alpha=0.88)
        ax.set_xticks(x)
        ax.set_xticklabels(names, rotation=20, ha="right", fontsize=6.8)
        ax.set_ylabel(ylabel, fontsize=7.4)
        ax.set_title(title, fontsize=8.0)
        ax.grid(axis="x", visible=False)

    fig.tight_layout(w_pad=0.9)
    paths = save_figure(fig, out_dir, stem)
    return {"id": stem, "category": "chart", "width_rec": "2col", **paths}


def generate_layer_tradeoff_chart(
    layer_dir: Path, out_dir: Path, stem: str = "chart_layer_count_tradeoff"
) -> dict[str, Any]:
    """L vs min_wraps T(L) and crossings trade-off curve for representative 12-node graphs."""
    apply_ieee_style()
    rows = _read_csv(layer_dir / "layer_curve_results.csv")
    fams = ("ws_ring", "ws_random", "scc_chain", "random")
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(DOUBLE_COL_WIDTH, 2.25))

    for fam in fams:
        sub = [r for r in rows if r["family"] == fam and r["status"] == "ok"]
        by_l: dict[int, list[dict[str, str]]] = defaultdict(list)
        for r in sub:
            by_l[int(r["layer_count"])].append(r)
        ls = sorted(by_l)
        wraps = [_med([float(x["min_wraps"]) for x in by_l[L]]) for L in ls]
        cross = [_med([float(x["geometric_crossings"]) for x in by_l[L]]) for L in ls]
        ax1.plot(
            ls,
            wraps,
            label=FAMILY_LABELS.get(fam, fam),
            color=FAMILY_COLORS.get(fam),
            marker="o",
            ms=3.2,
        )
        ax2.plot(
            ls,
            cross,
            label=FAMILY_LABELS.get(fam, fam),
            color=FAMILY_COLORS.get(fam),
            marker="s",
            ms=3.2,
        )

    ax1.axvline(5, color="#6B7280", ls="--", lw=0.8, label="Fixed L=5")
    ax1.set_xlabel("Number of Layers L", fontsize=7.5)
    ax1.set_ylabel("Min X-Seam Arcs T(L)", fontsize=7.5)
    ax1.set_title("(a) Layer Count vs. X-Seam Arcs", fontsize=8.0)

    ax2.axvline(5, color="#6B7280", ls="--", lw=0.8)
    ax2.set_xlabel("Number of Layers L", fontsize=7.5)
    ax2.set_ylabel("Geometric Crossings", fontsize=7.5)
    ax2.set_title("(b) Layer Count vs. Final Crossings", fontsize=8.0)

    handles, labels = ax1.get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="upper center",
        bbox_to_anchor=(0.5, 1.05),
        ncol=5,
        frameon=False,
        fontsize=6.8,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.91), w_pad=0.9)
    paths = save_figure(fig, out_dir, stem)
    return {"id": stem, "category": "chart", "width_rec": "2col", **paths}


def generate_sifting_convergence_chart(
    cross_dir: Path, out_dir: Path, stem: str = "chart_sifting_convergence"
) -> dict[str, Any]:
    """Global Sifting rounds 0..10 convergence curve (crossings & runtime)."""
    apply_ieee_style()
    rows = _read_csv(cross_dir / "rounds_summary.csv")
    rs = [int(r["rounds"]) for r in rows]
    emb_c = [float(r["median_embedding_crossings"]) for r in rows]
    geom_c = [float(r["median_geometric_crossings"]) for r in rows]
    sec = [float(r["median_sifting_s"]) for r in rows]

    fig, ax1 = plt.subplots(figsize=(SINGLE_COL_WIDTH, 2.25))
    l1 = ax1.plot(rs, emb_c, color="#0072B2", marker="o", label="Crossings")
    ax1.axvline(5, color="#6B7280", ls="--", lw=0.8)
    ax1.set_xlabel("Global Sifting Rounds", fontsize=7.5)
    ax1.set_ylabel("Crossings (Median)", color="#0072B2", fontsize=7.5)
    ax1.tick_params(axis="y", labelcolor="#0072B2")

    ax2 = ax1.twinx()
    ax2.spines["top"].set_visible(False)
    l2 = ax2.plot(rs, sec, color="#D55E00", marker="^", ls=":", label="Time (s)")
    ax2.set_ylabel("Sifting Time (s)", color="#D55E00", fontsize=7.5)
    ax2.tick_params(axis="y", labelcolor="#D55E00")
    ax2.grid(False)

    lines = l1 + l2
    ax1.legend(
        lines,
        [str(line.get_label()) for line in lines],
        loc="center right",
        frameon=False,
        fontsize=7.0,
    )
    ax1.set_title("Global Sifting Convergence (n=40)", fontsize=8.0)
    fig.tight_layout()
    paths = save_figure(fig, out_dir, stem)
    return {
        "id": stem,
        "category": "chart",
        "width_rec": "1col",
        "geom_c": geom_c,
        **paths,
    }


def generate_postproc_chart(
    cross_dir: Path, out_dir: Path, stem: str = "chart_postproc_decomposition"
) -> dict[str, Any]:
    """Post-processing step decomposition: Y-seam segments and runtime."""
    apply_ieee_style()
    rows = _read_csv(cross_dir / "postproc_summary.csv")
    labels = ["Sifting\nonly", "+Algo2", "+Unwind", "+Legacy\nDP", "+Joint\nDP (Ours)"]
    seams = [float(r["median_total_seams"]) for r in rows]
    inner = [float(r["median_inner_seams"]) for r in rows]

    fig, ax = plt.subplots(figsize=(SINGLE_COL_WIDTH, 2.25))
    x = np.arange(len(labels))
    w = 0.36
    ax.bar(x - w / 2, seams, width=w, color="#0072B2", label="Total Y-seam segs")
    ax.bar(x + w / 2, inner, width=w, color="#D55E00", label="Inner dummy seams")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=6.6)
    ax.set_ylabel("Y-Seam Segments (Median)", fontsize=7.5)
    ax.set_title("Seam Post-Processing Breakdown", fontsize=8.0)
    ax.legend(frameon=False, fontsize=6.8)
    ax.grid(axis="x", visible=False)
    fig.tight_layout()
    paths = save_figure(fig, out_dir, stem)
    return {"id": stem, "category": "chart", "width_rec": "1col", **paths}


def generate_coordinates_chart(
    coord_dir: Path, out_dir: Path, stem: str = "chart_coordinates_7methods"
) -> dict[str, Any]:
    """7-method coordinate assignment comparison: bends, cumulative angle, area, time."""
    apply_ieee_style()
    rows = _read_csv(coord_dir / "summary.csv")
    names = {
        "uniform": "Uniform",
        "brandes_koepf": "Std BK",
        "brandes_koepf_blocks": "Split BBK",
        "brandes_koepf_blocks_unsplit": "Unsplit BBK",
        "torus_lp": "LP (L1)",
        "torus_lp_bend": "LP (bend)",
        "torus_qp": "QP (L2)",
    }
    labels = [names.get(r["method"], r["method"]) for r in rows]
    bends = [float(r["median_bends"]) for r in rows]
    area = [float(r["median_area"]) for r in rows]
    ms = [float(r["median_coord_ms"]) for r in rows]

    fig, axes = plt.subplots(1, 3, figsize=(DOUBLE_COL_WIDTH, 2.25), sharey=True)
    y = np.arange(len(labels))
    for ax, vals, xlabel, title, color in zip(
        axes,
        (bends, area, ms),
        ("Edge Bends (Median)", "Fundamental Area", "Runtime (ms, log)"),
        ("(a) Edge Bends", "(b) Fundamental Area", "(c) Runtime (ms)"),
        ("#0072B2", "#009E73", "#D55E00"),
        strict=True,
    ):
        colors = [
            "#111827" if r["method"] == "brandes_koepf_blocks_unsplit" else color
            for r in rows
        ]
        ax.barh(y, vals, color=colors, alpha=0.88, height=0.62)
        if "log" in xlabel:
            ax.set_xscale("log")
        ax.set_yticks(y)
        ax.set_yticklabels(labels, fontsize=7.0)
        ax.invert_yaxis()
        ax.set_xlabel(xlabel, fontsize=7.3)
        ax.set_title(title, fontsize=8.0)
        ax.grid(axis="y", visible=False)

    fig.tight_layout(w_pad=0.8)
    paths = save_figure(fig, out_dir, stem)
    return {"id": stem, "category": "chart", "width_rec": "2col", **paths}


def generate_scaling_chart(
    scaling_supp_dir: Path, out_dir: Path, stem: str = "chart_scaling_comprehensive"
) -> dict[str, Any]:
    """Comprehensive scaling: (a) merged E=2n/4n stage breakdown, (b) sparse WS-ring up to n=500."""
    apply_ieee_style()
    merged = _read_csv(scaling_supp_dir / "merged_summary.csv")
    sparse = _read_csv(scaling_supp_dir / "sparse_large_summary.csv")

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(DOUBLE_COL_WIDTH, 2.35))

    # Left: E=2n stage breakdown (n=20..100)
    e2 = [r for r in merged if int(r["density"]) == 2 and int(r["nodes"]) <= 100]
    ns = [int(r["nodes"]) for r in e2]
    x = np.arange(len(ns))
    stages = [
        ("median_search_s", "Step 1 Search", "#0072B2"),
        ("median_balance_s", "Step 2 Balance", "#56B4E9"),
        ("median_sifting_s", "Step 3 Sifting", "#D55E00"),
        ("median_seam_dp_s", "Step 3a Seam DP", "#009E73"),
        ("median_coord_s", "Step 4 Block BK", "#CC79A7"),
    ]
    bottom = np.zeros(len(ns))
    for col, lbl, color in stages:
        vals = np.array([float(r[col]) if r.get(col) else 0.0 for r in e2])
        ax1.bar(x, vals, bottom=bottom, width=0.55, label=lbl, color=color)
        bottom += vals
    ax1.set_xticks(x)
    ax1.set_xticklabels([f"n={n}" for n in ns], fontsize=7.2)
    ax1.set_ylabel("Median Runtime (s)", fontsize=7.5)
    ax1.set_title("(a) Stage Breakdown (E=2n, 4 Families)", fontsize=8.0)
    ax1.legend(frameon=False, fontsize=6.5, loc="upper left")
    ax1.grid(axis="x", visible=False)

    # Right: sparse WS-ring up to n=500
    p_styles = {
        0.0: ("WS-ring p=0.0", "#0072B2", "o"),
        0.05: ("WS-ring p=0.05", "#009E73", "s"),
        0.15: ("WS-ring p=0.15", "#D55E00", "^"),
    }
    for p_val, (lbl, color, marker) in p_styles.items():
        sub = [
            r
            for r in sparse
            if abs(float(r["rewire_p"]) - p_val) < 1e-6 and r.get("median_torus_s")
        ]
        if sub:
            ax2.plot(
                [int(r["nodes"]) for r in sub],
                [float(r["median_torus_s"]) for r in sub],
                label=lbl,
                color=color,
                marker=marker,
            )
    # Also plot dot/radial from p=0.05 or p=0.0
    sub0 = [
        r
        for r in sparse
        if abs(float(r["rewire_p"]) - 0.05) < 1e-6 and r.get("median_dot_s")
    ]
    if sub0:
        ax2.plot(
            [int(r["nodes"]) for r in sub0],
            [float(r["median_dot_s"]) for r in sub0],
            label="dot (p=0.05)",
            color="#6B7280",
            ls="--",
        )
    ax2.set_yscale("log")
    ax2.set_xlabel("Vertices n", fontsize=7.5)
    ax2.set_ylabel("Runtime (s, log)", fontsize=7.5)
    ax2.set_title("(b) Sparse Ring-Oriented Scaling (<=300s)", fontsize=8.0)
    ax2.legend(frameon=False, fontsize=6.5, loc="lower right")

    fig.tight_layout(w_pad=0.9)
    paths = save_figure(fig, out_dir, stem)
    return {"id": stem, "category": "chart", "width_rec": "2col", **paths}

"""Method concept diagrams, teasers, pipeline walkthroughs, and step-specific illustrations."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, Rectangle

from torus_layout.coordinates import assign_coordinates
from torus_layout.crossing.api import _process_boundaries
from torus_layout.crossing.global_sifting import sift_blocks
from torus_layout.crossing.initialization import initial_orders
from torus_layout.crossing.lib.crossings import count_all_crossings
from torus_layout.crossing.lib.embedding import compute_winding_numbers
from torus_layout.layering.router import assign_layers
from torus_layout.models import (
    CoordinateResult,
    CrossingResult,
    Edge,
    Flags,
    Graph,
    Layers,
    Node,
    Winding,
)
from torus_layout.pipeline import run_pipeline
from torus_layout.subdivision import insert_dummy_nodes
from torus_study.framework import graphviz
from torus_study.geometry import crossing_metrics, route_metrics, torus_routes
from torus_study.stages import subdivision_metrics

from .drawings import draw_dot_axes, draw_torus_axes
from .style import DOUBLE_COL_WIDTH, SINGLE_COL_WIDTH, apply_ieee_style, save_figure


def _eval_torus(
    graph: Graph, sub, crossing: CrossingResult, coords: CoordinateResult
) -> tuple[int, int, int, int]:
    paths, _ = subdivision_metrics(graph, sub)
    routes, bounds = torus_routes(paths, sub, crossing, coords)
    geom = crossing_metrics(routes, bounds)
    rm = route_metrics(routes, bounds)
    return (
        int(geom["geometric_crossings"]),
        int(rm["bends"]),
        int(rm["x_seam_edges"]),
        int(rm["y_seam_edges"]),
    )


def generate_flat_torus_concept(
    out_dir: Path, stem: str = "diag_flat_torus_concept"
) -> dict[str, Any]:
    """Conceptual diagram: Sugiyama backward arc vs Flat Torus fundamental domain & 3x3 tiling."""
    apply_ieee_style()
    g = Graph(
        (0, 1, 2, 3, 4, 5),
        ((0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (5, 0), (0, 3), (2, 5), (4, 1)),
    )
    labels = {i: f"v{i}" for i in g.nodes}
    dot_m, (dot_routes, _) = graphviz(
        g, "dot", 30.0, engine="dot", measure_geometry=True
    )
    res = run_pipeline(g)
    assert res is not None
    tc, tb, tx, ty = _eval_torus(g, res.subdivided, res.crossing, res.coordinates)

    fig, axes = plt.subplots(
        1,
        3,
        figsize=(DOUBLE_COL_WIDTH, 2.35),
        gridspec_kw={"width_ratios": [1.05, 1.0, 1.35]},
    )
    draw_dot_axes(
        axes[0], g, dot_routes, labels=labels, node_radius_pt=6.0, font_size=5.5
    )
    axes[0].set_title(
        f"(a) Standard Planar (dot)\nCross={dot_m['geometric_crossings']}, Rev={dot_m['reverse_direction_edges']}",
        fontsize=8.0,
    )

    draw_torus_axes(
        axes[1],
        res.subdivided,
        res.crossing,
        res.coordinates,
        tile_mode="band",
        labels=labels,
        node_radius_pt=6.0,
        font_size=5.5,
    )
    axes[1].set_title(
        f"(b) Flat Torus Domain\nCross={tc}, Rev=0, X={tx}, Y={ty}",
        fontsize=8.0,
    )

    draw_torus_axes(
        axes[2],
        res.subdivided,
        res.crossing,
        res.coordinates,
        tile_mode="3x3",
        labels=labels,
        show_labels=False,
        node_radius_pt=3.6,
    )
    axes[2].set_title(
        "(c) 3x3 Periodic Tiling\nAll arcs flow left-to-right",
        fontsize=8.0,
    )

    fig.tight_layout(w_pad=0.8)
    paths = save_figure(fig, out_dir, stem)
    return {
        "id": stem,
        "category": "diagram",
        "width_rec": "2col",
        "metrics": {
            "torus_cross": tc,
            "torus_bends": tb,
            "dot_cross": dot_m["geometric_crossings"],
            "dot_rev": dot_m["reverse_direction_edges"],
        },
        **paths,
    }


def generate_teaser_candidate(
    graph: Graph,
    title_label: str,
    out_dir: Path,
    stem: str,
    *,
    labels: Mapping[Node, str] | None = None,
    show_labels: bool = True,
) -> dict[str, Any]:
    """3-panel teaser: (a) dot with backward arcs, (b) Torus domain, (c) 3x3 tiling."""
    apply_ieee_style()
    dot_m, (dot_routes, _) = graphviz(
        graph, "dot", 60.0, engine="dot", measure_geometry=True
    )
    res = run_pipeline(graph)
    assert res is not None
    tc, tb, tx, ty = _eval_torus(graph, res.subdivided, res.crossing, res.coordinates)
    is_wide = len(res.subdivided.layers) / max(1.0, res.coordinates.period) > 2.4

    n_rad = 5.2 if len(graph.nodes) <= 22 else 2.6
    f_sz = 4.6 if len(graph.nodes) <= 22 else 3.8
    if is_wide:
        fig, axes = plt.subplots(
            3,
            1,
            figsize=(DOUBLE_COL_WIDTH, 3.85),
            gridspec_kw={"height_ratios": [1.0, 1.0, 1.35]},
        )
    else:
        fig, axes = plt.subplots(
            1,
            3,
            figsize=(DOUBLE_COL_WIDTH, 2.35),
            gridspec_kw={"width_ratios": [1.1, 1.0, 1.3]},
        )

    draw_dot_axes(
        axes[0],
        graph,
        dot_routes,
        labels=labels,
        show_labels=show_labels,
        node_radius_pt=n_rad,
        font_size=f_sz,
    )
    axes[0].set_title(
        f"(a) Graphviz dot\nC={dot_m['geometric_crossings']}, B={dot_m['bends']}, R={dot_m['reverse_direction_edges']}",
        fontsize=7.4,
    )
    draw_torus_axes(
        axes[1],
        res.subdivided,
        res.crossing,
        res.coordinates,
        tile_mode="band",
        labels=labels,
        show_labels=show_labels,
        node_radius_pt=n_rad,
        font_size=f_sz,
    )
    axes[1].set_title(
        f"(b) Flat Torus (Ours)\nC={tc}, B={tb}, R=0",
        fontsize=7.4,
    )
    draw_torus_axes(
        axes[2],
        res.subdivided,
        res.crossing,
        res.coordinates,
        tile_mode="3x3",
        labels=labels,
        show_labels=False,
        node_radius_pt=2.6,
    )
    axes[2].set_title(
        f"(c) 3x3 Continuation\nX-seam={tx}, Y-seam={ty}",
        fontsize=7.4,
    )
    fig.suptitle(title_label, fontsize=8.5, fontweight="bold", y=0.98)
    fig.tight_layout(rect=(0, 0, 1, 0.92), w_pad=0.7, h_pad=0.6)
    paths = save_figure(fig, out_dir, stem)
    return {
        "id": stem,
        "category": "teaser",
        "width_rec": "2col",
        "metrics": {
            "torus_cross": tc,
            "torus_bends": tb,
            "dot_cross": dot_m["geometric_crossings"],
            "dot_bends": dot_m["bends"],
            "dot_rev": dot_m["reverse_direction_edges"],
        },
        **paths,
    }


def generate_pipeline_walkthrough(
    graph: Graph,
    title_label: str,
    out_dir: Path,
    stem: str,
    *,
    labels: Mapping[Node, str] | None = None,
    show_labels: bool = True,
) -> dict[str, Any]:
    """4-stage pipeline progression on the same graph."""
    apply_ieee_style()
    assigned = assign_layers(graph, "diff")
    assert assigned is not None
    search, assignment = assigned
    sub = insert_dummy_nodes(graph, assignment)
    layers = sorted(sub.layers)
    edges = list(sub.graph.edges)

    # Stage 1: initial barycenter order + uniform coordinates
    bc_order = initial_orders(sub.layers, layers, edges)[0]
    w0 = compute_winding_numbers(edges, bc_order, sub.layers, layers)
    cr0 = CrossingResult(bc_order, w0)
    coords0 = assign_coordinates(sub, cr0, method="brandes_koepf")
    c0, b0, x0, y0 = _eval_torus(graph, sub, cr0, coords0)

    # Stage 2: after Global Sifting 5R (before seam DP)
    ord_s, w_s = sift_blocks(
        sub, {k: list(v) for k, v in bc_order.items()}, layers, rounds=5
    )
    cr_s = CrossingResult(ord_s, w_s)
    coords_s = assign_coordinates(sub, cr_s, method="brandes_koepf")
    cs, bs, xs, ys = _eval_torus(graph, sub, cr_s, coords_s)

    # Stage 3: after joint seam DP (with standard BK)
    cr_dp = _process_boundaries(
        sub,
        cr_s,
        unwind=True,
        optimize_seams=True,
        prioritize_internal_seams=True,
        seam_method="joint",
    )
    coords_dp_bk = assign_coordinates(sub, cr_dp, method="brandes_koepf")
    cd, bd, xd, yd = _eval_torus(graph, sub, cr_dp, coords_dp_bk)

    # Stage 4: final unsplit Block BK
    res = run_pipeline(graph)
    assert res is not None
    cf, bf, xf, yf = _eval_torus(graph, res.subdivided, res.crossing, res.coordinates)

    fig, axes = plt.subplots(1, 4, figsize=(DOUBLE_COL_WIDTH, 2.2))
    n_rad = 5.2 if len(graph.nodes) <= 18 else 3.8
    f_sz = 5.0 if len(graph.nodes) <= 18 else 4.2
    panels = [
        (
            sub,
            cr0,
            coords0,
            f"1. Layering+Init\nL={search.layer_count}, X={x0}, C={c0}",
        ),
        (sub, cr_s, coords_s, f"2. Global Sifting\nC={cs}, Y={ys}"),
        (sub, cr_dp, coords_dp_bk, f"3. Joint Seam DP\nC={cd}, Y={yd}, B={bd}"),
        (
            res.subdivided,
            res.crossing,
            res.coordinates,
            f"4. Block BK\nC={cf}, Y={yf}, B={bf}",
        ),
    ]
    for ax, (s, cr, co, cap) in zip(axes, panels, strict=True):
        draw_torus_axes(
            ax,
            s,
            cr,
            co,
            tile_mode="band",
            labels=labels,
            show_labels=show_labels,
            node_radius_pt=n_rad,
            font_size=f_sz,
        )
        ax.set_title(cap, fontsize=7.0)

    fig.suptitle(title_label, fontsize=8.4, fontweight="bold", y=0.98)
    fig.tight_layout(rect=(0, 0, 1, 0.92), w_pad=0.75)
    paths = save_figure(fig, out_dir, stem)
    return {
        "id": stem,
        "category": "diagram",
        "width_rec": "2col",
        "metrics": {
            "init_cross": c0,
            "sift_cross": cs,
            "dp_y_seam": yd,
            "final_bends": bf,
        },
        **paths,
    }


def generate_seam_counterexample_diagram(
    out_dir: Path, stem: str = "diag_seam_greedy_counterexample"
) -> dict[str, Any]:
    """Visualize the 6-node 7-edge counterexample where greedy gets stuck at 1 seam while joint DP finds 0."""
    apply_ieee_style()
    from torus_layout.crossing.joint_seam import optimize_joint_seam
    from torus_layout.models import SubdividedGraph

    # Exact 3-layer proper graph from documents/joint_seam_dp_correctness.md
    layers: Layers = {0: [0, 1], 1: [2, 3], 2: [4, 5]}
    edges: list[Edge] = [(0, 2), (1, 3), (2, 4), (3, 5), (4, 0), (4, 1), (5, 1)]
    wrap_set: set[Edge] = {(4, 0), (4, 1), (5, 1)}
    t_flags: Flags = {e: (e in wrap_set) for e in edges}
    sub = SubdividedGraph(
        graph=Graph(tuple(range(6)), tuple(edges)),
        layers=layers,
        torus_flags=t_flags,
        weights={e: 1 for e in edges},
        original_nodes=(0, 1, 2, 3, 4, 5),
    )
    ord_greedy: Layers = {0: [0, 1], 1: [2, 3], 2: [4, 5]}
    w_greedy: Winding = {
        (0, 2): 0,
        (1, 3): 0,
        (2, 4): 0,
        (3, 5): 0,
        (4, 0): 0,
        (4, 1): -1,
        (5, 1): 0,
    }
    emb_greedy = CrossingResult(ord_greedy, w_greedy)
    emb_dp = optimize_joint_seam(sub, emb_greedy)
    assert emb_dp is not None

    c_greedy = assign_coordinates(
        sub, emb_greedy, method="brandes_koepf_blocks_unsplit"
    )
    c_dp = assign_coordinates(sub, emb_dp, method="brandes_koepf_blocks_unsplit")

    fig, axes = plt.subplots(1, 2, figsize=(SINGLE_COL_WIDTH * 1.45, 2.05))
    g_orig = Graph(tuple(range(6)), tuple(edges))
    cg, bg, xg, yg = _eval_torus(g_orig, sub, emb_greedy, c_greedy)
    cd, bd, xd, yd = _eval_torus(g_orig, sub, emb_dp, c_dp)
    draw_torus_axes(
        axes[0],
        sub,
        emb_greedy,
        c_greedy,
        tile_mode="band",
        node_radius_pt=6.0,
        font_size=5.5,
    )
    axes[0].set_title(
        f"(a) Greedy Local Optimum (000)\nCross={cg}, Y-seam={yg}", fontsize=7.5
    )
    draw_torus_axes(
        axes[1], sub, emb_dp, c_dp, tile_mode="band", node_radius_pt=6.0, font_size=5.5
    )
    axes[1].set_title(f"(b) Joint Seam DP (111)\nCross={cd}, Y-seam={yd}", fontsize=7.5)
    fig.tight_layout(w_pad=0.8)
    paths = save_figure(fig, out_dir, stem)
    return {
        "id": stem,
        "category": "diagram",
        "width_rec": "1col",
        "metrics": {"greedy_y_seam": yg, "dp_y_seam": yd},
        **paths,
    }


def generate_coordinate_methods_visual(
    graph: Graph,
    title_label: str,
    out_dir: Path,
    stem: str,
) -> dict[str, Any]:
    """4-panel visual comparison of coordinate methods on the exact same embedding."""
    apply_ieee_style()
    res = run_pipeline(graph)
    assert res is not None
    sub = res.subdivided
    cr = res.crossing

    methods = [
        ("brandes_koepf", "Standard BK", 0.0),
        ("brandes_koepf_blocks_unsplit", "Unsplit Block BK (Ours)", 0.0),
        ("torus_lp", "Torus LP (L1, bend=1)", 1.0),
        ("torus_qp", "Torus QP (L2)", 0.0),
    ]
    fig, axes = plt.subplots(1, 4, figsize=(DOUBLE_COL_WIDTH, 2.2))
    for ax, (m, label, bw) in zip(axes, methods, strict=True):
        co = assign_coordinates(sub, cr, method=m, bend_weight=bw)
        c, b, x, y = _eval_torus(graph, sub, cr, co)
        draw_torus_axes(
            ax,
            sub,
            cr,
            co,
            tile_mode="band",
            show_labels=len(graph.nodes) <= 18,
            node_radius_pt=4.5,
            font_size=4.5,
        )
        ax.set_title(f"{label}\nBends={b}, Period={co.period:.1f}", fontsize=7.2)
    fig.suptitle(title_label, fontsize=8.4, fontweight="bold", y=0.98)
    fig.tight_layout(rect=(0, 0, 1, 0.92), w_pad=0.6)
    paths = save_figure(fig, out_dir, stem)
    return {"id": stem, "category": "diagram", "width_rec": "2col", **paths}

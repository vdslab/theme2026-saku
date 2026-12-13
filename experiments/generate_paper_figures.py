"""Continuous publication-quality figure generator for PacificVis 2027 VisNotes."""

from __future__ import annotations

import argparse
from dataclasses import replace
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import matplotlib.pyplot as plt
import networkx as nx

from paper_figures.charts import (
    generate_ablation_chart,
    generate_coordinates_chart,
    generate_cycle_control_chart,
    generate_layer_balance_chart,
    generate_layer_tradeoff_chart,
    generate_postproc_chart,
    generate_real_graphs_chart,
    generate_scaling_chart,
    generate_sifting_convergence_chart,
    generate_synthetic_4methods_chart,
)
from paper_figures.diagrams import (
    generate_coordinate_methods_visual,
    generate_flat_torus_concept,
    generate_pipeline_walkthrough,
    generate_seam_counterexample_diagram,
    generate_teaser_candidate,
)
from paper_figures.drawings import draw_dot_axes, draw_radial_axes, draw_torus_axes
from paper_figures.style import (
    DOUBLE_COL_WIDTH,
    SINGLE_COL_WIDTH,
    apply_ieee_style,
    save_figure,
)
from run_real_graph_four_methods import load_real_cases
from torus_layout.crossing import global_sifting
from torus_layout.models import Graph, Node, PipelineConfig
from torus_layout.pipeline import run_pipeline
from torus_study.framework import graphviz, radial_baseline
from torus_study.geometry import crossing_metrics, route_metrics, torus_routes
from torus_study.stages import subdivision_metrics

FIGURE_CONFIG = PipelineConfig(sifting_method="global")


def _eval_torus(graph: Graph, res) -> dict[str, Any]:
    paths, _ = subdivision_metrics(graph, res.subdivided)
    routes, bounds = torus_routes(paths, res.subdivided, res.crossing, res.coordinates)
    geom = crossing_metrics(routes, bounds)
    rm = route_metrics(routes, bounds)
    return {
        "cross": int(geom["geometric_crossings"]),
        "bends": int(rm["bends"]),
        "x_seam": int(rm["x_seam_edges"]),
        "y_seam": int(rm["y_seam_edges"]),
    }


def _run_cylinder(graph: Graph):
    score_fn = global_sifting._strip_score

    def _fixed_winding(order, winding, pair, segments, _variable, **options):
        return score_fn(order, winding, pair, segments, set(), **options)

    cfg = replace(FIGURE_CONFIG, unwind_levels=False, optimize_seams=False)
    with patch.object(global_sifting, "_strip_score", _fixed_winding):
        res = run_pipeline(graph, cfg)
    assert res is not None
    return res


def _render_4methods_panel(
    graph: Graph,
    title: str,
    out_dir: Path,
    stem: str,
    *,
    category: str,
    labels: dict[Node, str] | None = None,
    dot_exec: str = "dot",
) -> dict[str, Any]:
    apply_ieee_style()
    show_labels = len(graph.nodes) <= 22
    n_rad = 5.0 if show_labels else 2.8
    f_sz = 4.6 if show_labels else 4.0

    t_res = run_pipeline(graph, FIGURE_CONFIG)
    assert t_res is not None
    tm = _eval_torus(graph, t_res)

    c_res = _run_cylinder(graph)
    cm = _eval_torus(graph, c_res)

    dm, (d_routes, _) = graphviz(
        graph, dot_exec, 60.0, engine="dot", measure_geometry=True
    )
    rm_m, (r_routes, _) = radial_baseline(graph)
    from layout_common.cycle_removal import remove_cycles

    rev_edges = set(remove_cycles(graph.nodes, graph.edges).reversed_edges)

    is_wide = len(t_res.subdivided.layers) / max(1.0, t_res.coordinates.period) > 2.4
    if is_wide:
        fig, axes_2d = plt.subplots(2, 2, figsize=(DOUBLE_COL_WIDTH, 3.6))
        axes = axes_2d.ravel()
    else:
        fig, axes = plt.subplots(1, 4, figsize=(DOUBLE_COL_WIDTH, 2.25))
    draw_torus_axes(
        axes[0],
        t_res.subdivided,
        t_res.crossing,
        t_res.coordinates,
        tile_mode="band",
        labels=labels,
        show_labels=show_labels,
        node_radius_pt=n_rad,
        font_size=f_sz,
    )
    axes[0].set_title(
        f"Torus (Ours)\nC={tm['cross']}, B={tm['bends']}, R=0", fontsize=7.2
    )

    draw_torus_axes(
        axes[1],
        c_res.subdivided,
        c_res.crossing,
        c_res.coordinates,
        tile_mode="band",
        labels=labels,
        show_labels=show_labels,
        node_radius_pt=n_rad,
        font_size=f_sz,
    )
    axes[1].set_title(f"Cylinder\nC={cm['cross']}, B={cm['bends']}, R=0", fontsize=7.2)

    draw_dot_axes(
        axes[2],
        graph,
        d_routes,
        labels=labels,
        show_labels=show_labels,
        node_radius_pt=n_rad,
        font_size=f_sz,
    )
    axes[2].set_title(
        f"Graphviz dot\nC={dm['geometric_crossings']}, B={dm['bends']}, R={dm['reverse_direction_edges']}",
        fontsize=7.2,
    )

    draw_radial_axes(
        axes[3],
        graph,
        r_routes,
        rev_edges,
        labels=labels,
        show_labels=show_labels,
        node_radius_pt=n_rad,
        font_size=f_sz,
    )
    axes[3].set_title(
        f"Radial\nC={rm_m['geometric_crossings']}, B={rm_m['bends']}, R={rm_m['reverse_direction_edges']}",
        fontsize=7.2,
    )

    fig.suptitle(title, fontsize=8.4, fontweight="bold", y=0.98)
    fig.tight_layout(rect=(0, 0, 1, 0.93), w_pad=0.55, h_pad=0.6)
    paths = save_figure(fig, out_dir, stem)
    return {
        "id": stem,
        "category": category,
        "width_rec": "2col",
        "nodes": len(graph.nodes),
        "edges": len(graph.edges),
        "metrics": {
            "torus": tm,
            "cylinder": cm,
            "dot_cross": dm["geometric_crossings"],
            "dot_rev": dm["reverse_direction_edges"],
        },
        **paths,
    }


def _render_single_torus(
    graph: Graph,
    title: str,
    out_dir: Path,
    stem: str,
    *,
    category: str,
    tile_mode: str = "band",
    labels: dict[Node, str] | None = None,
    width_rec: str = "1col",
) -> dict[str, Any]:
    apply_ieee_style()
    res = run_pipeline(graph, FIGURE_CONFIG)
    assert res is not None
    tm = _eval_torus(graph, res)
    show_labels = len(graph.nodes) <= 28 and tile_mode != "3x3"
    fig_w = SINGLE_COL_WIDTH if width_rec == "1col" else DOUBLE_COL_WIDTH * 0.72
    fig, ax = plt.subplots(figsize=(fig_w, fig_w * 0.78))
    draw_torus_axes(
        ax,
        res.subdivided,
        res.crossing,
        res.coordinates,
        tile_mode=tile_mode,  # type: ignore[arg-type]
        labels=labels,
        show_labels=show_labels,
        node_radius_pt=4.6 if show_labels else 2.8,
        font_size=4.2,
    )
    ax.set_title(
        f"{title}\nCross={tm['cross']}, Bends={tm['bends']}, X={tm['x_seam']}, Y={tm['y_seam']}",
        fontsize=7.6,
    )
    fig.tight_layout()
    paths = save_figure(fig, out_dir, stem)
    return {
        "id": stem,
        "category": category,
        "width_rec": width_rec,
        "metrics": tm,
        **paths,
    }


def _render_2panel_torus(
    g1: Graph,
    t1: str,
    g2: Graph,
    t2: str,
    suptitle: str,
    out_dir: Path,
    stem: str,
    *,
    category: str,
    left_cylinder: bool = False,
) -> dict[str, Any]:
    apply_ieee_style()
    r1 = _run_cylinder(g1) if left_cylinder else run_pipeline(g1, FIGURE_CONFIG)
    r2 = run_pipeline(g2, FIGURE_CONFIG)
    assert r1 is not None and r2 is not None
    m1, m2 = _eval_torus(g1, r1), _eval_torus(g2, r2)
    show1 = len(g1.nodes) <= 22
    show2 = len(g2.nodes) <= 22
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(DOUBLE_COL_WIDTH, 2.35))
    draw_torus_axes(
        ax1,
        r1.subdivided,
        r1.crossing,
        r1.coordinates,
        tile_mode="band",
        show_labels=show1,
        node_radius_pt=4.5 if show1 else 2.8,
        font_size=4.5,
    )
    ax1.set_title(
        f"{t1}\nCross={m1['cross']}, Bends={m1['bends']}, X={m1['x_seam']}, Y={m1['y_seam']}",
        fontsize=7.5,
    )
    draw_torus_axes(
        ax2,
        r2.subdivided,
        r2.crossing,
        r2.coordinates,
        tile_mode="band",
        show_labels=show2,
        node_radius_pt=4.5 if show2 else 2.8,
        font_size=4.5,
    )
    ax2.set_title(
        f"{t2}\nCross={m2['cross']}, Bends={m2['bends']}, X={m2['x_seam']}, Y={m2['y_seam']}",
        fontsize=7.5,
    )
    fig.suptitle(suptitle, fontsize=8.4, fontweight="bold", y=1.02)
    fig.tight_layout(w_pad=0.8)
    paths = save_figure(fig, out_dir, stem)
    return {
        "id": stem,
        "category": category,
        "width_rec": "2col",
        "metrics": {"left": m1, "right": m2},
        **paths,
    }


def _load_synth_map(path: Path) -> dict[str, Graph]:
    out: dict[str, Graph] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        c = json.loads(line)
        out[c["id"]] = Graph(
            tuple(c["graph"]["nodes"]), tuple(map(tuple, c["graph"]["edges"]))
        )
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--category",
        choices=("all", "diagrams", "real", "synthetic", "charts"),
        default="all",
    )
    parser.add_argument(
        "--only", default="", help="Generate only figure IDs containing this substring"
    )
    parser.add_argument(
        "--output", type=Path, default=Path("output/paper_figures_20261209")
    )
    parser.add_argument(
        "--real-cache", type=Path, default=Path("/private/tmp/saku-real-sources")
    )
    parser.add_argument(
        "--tfl-json", type=Path, default=Path("experiments/tfl_outbound.json")
    )
    args = parser.parse_args()

    out_dir = args.output
    out_dir.mkdir(parents=True, exist_ok=True)

    synth_map = _load_synth_map(
        Path("output/paper_synthetic_benchmark_20261208/inputs.jsonl")
    )
    real_cases = {c["id"]: c for c in load_real_cases(args.real_cache, args.tfl_json)}

    def real_graph(cid: str) -> tuple[Graph, dict[Node, str] | None]:
        c = real_cases[cid]
        g = Graph(tuple(c["graph_nodes"]), tuple(map(tuple, c["graph_edges"])))
        lbls: dict[Node, str] | None = (
            {int(k): str(v) for k, v in c.get("labels", {}).items()}
            if c.get("labels")
            else None
        )
        return g, lbls

    tasks: list[tuple[str, str, Any]] = []

    # 1. Diagrams & Teasers (11)
    if args.category in ("all", "diagrams"):
        tasks.append(
            (
                "diagrams",
                "diag_flat_torus_concept",
                lambda: generate_flat_torus_concept(out_dir),
            )
        )
        tasks.append(
            (
                "diagrams",
                "teaser_ws_ring_20",
                lambda: generate_teaser_candidate(
                    synth_map["ws_ring-20-2-1003"],
                    "Teaser Candidate: Ring-Oriented WS (V=20, E=40)",
                    out_dir,
                    "teaser_ws_ring_20",
                ),
            )
        )
        if "tfl-circle-hammersmith-city-outbound" in real_cases:
            tg, tlbl = real_graph("tfl-circle-hammersmith-city-outbound")
            tasks.append(
                (
                    "diagrams",
                    "teaser_tfl",
                    lambda tg=tg, tlbl=tlbl: generate_teaser_candidate(
                        tg,
                        "Teaser Candidate: TfL Circle & H&C (V=47, E=47)",
                        out_dir,
                        "teaser_tfl",
                        labels=tlbl,
                        show_labels=False,
                    ),
                )
            )
        if "student_government-ask-recall" in real_cases:
            sg, slbl = real_graph("student_government-ask-recall")
            tasks.append(
                (
                    "diagrams",
                    "teaser_student_gov",
                    lambda sg=sg, slbl=slbl: generate_teaser_candidate(
                        sg,
                        "Teaser Candidate: Student Government ask-recall (V=11, E=29)",
                        out_dir,
                        "teaser_student_gov",
                        labels=slbl,
                    ),
                )
            )
        if "aquanet-arctic-seas" in real_cases:
            ag, albl = real_graph("aquanet-arctic-seas")
            tasks.append(
                (
                    "diagrams",
                    "teaser_aquanet",
                    lambda ag=ag, albl=albl: generate_teaser_candidate(
                        ag,
                        "Teaser Candidate: AquaNet Arctic Seas (V=22, E=57)",
                        out_dir,
                        "teaser_aquanet",
                        labels=albl,
                        show_labels=False,
                    ),
                )
            )

        tasks.append(
            (
                "diagrams",
                "diag_pipeline_ws_ring",
                lambda: generate_pipeline_walkthrough(
                    synth_map["ws_ring-20-2-1003"],
                    "Pipeline Progression: ws_ring-20-2-1003",
                    out_dir,
                    "diag_pipeline_ws_ring",
                ),
            )
        )
        if "iscas89_circuits-s27" in real_cases:
            s27g, s27l = real_graph("iscas89_circuits-s27")
            tasks.append(
                (
                    "diagrams",
                    "diag_pipeline_s27",
                    lambda s27g=s27g, s27l=s27l: generate_pipeline_walkthrough(
                        s27g,
                        "Pipeline Progression: ISCAS'89 s27",
                        out_dir,
                        "diag_pipeline_s27",
                        labels=s27l,
                    ),
                )
            )
        tasks.append(
            (
                "diagrams",
                "diag_pipeline_scc",
                lambda: generate_pipeline_walkthrough(
                    synth_map["scc_chain-20-2-1003"],
                    "Pipeline Progression: scc_chain-20-2-1003",
                    out_dir,
                    "diag_pipeline_scc",
                ),
            )
        )
        tasks.append(
            (
                "diagrams",
                "diag_seam_greedy_counterexample",
                lambda: generate_seam_counterexample_diagram(out_dir),
            )
        )
        tasks.append(
            (
                "diagrams",
                "diag_coord_comparison_random",
                lambda: generate_coordinate_methods_visual(
                    synth_map["random-20-2-1002"],
                    "Coordinate Methods on Fixed Embedding: random-20-2-1002",
                    out_dir,
                    "diag_coord_comparison_random",
                ),
            )
        )
        tasks.append(
            (
                "diagrams",
                "diag_coord_comparison_ws",
                lambda: generate_coordinate_methods_visual(
                    synth_map["ws_ring-20-2-1003"],
                    "Coordinate Methods on Fixed Embedding: ws_ring-20-2-1003",
                    out_dir,
                    "diag_coord_comparison_ws",
                ),
            )
        )

    # 2. Real Graphs (18)
    if args.category in ("all", "real"):
        real_4m_specs = [
            ("iscas89_circuits-s27", "ISCAS'89 s27 (V=17, E=21)", "real_4m_s27"),
            (
                "tfl-circle-hammersmith-city-outbound",
                "TfL Circle & H&C (V=47, E=47)",
                "real_4m_tfl",
            ),
            (
                "student_government-ask-recall",
                "Student Government ask-recall (V=11, E=29)",
                "real_4m_student_gov",
            ),
            (
                "aquanet-arctic-seas",
                "AquaNet Arctic Seas (V=22, E=57)",
                "real_4m_aquanet_arctic",
            ),
            (
                "mcgrew_preschool-none",
                "McGrew preschool (V=17, E=32)",
                "real_4m_mcgrew",
            ),
            (
                "bank_wiring_room-rdhlp",
                "Bank Wiring Room RDHLP (V=12, E=24)",
                "real_4m_bank_wiring",
            ),
            (
                "dutch_classrooms-school13-w1",
                "Dutch Classrooms School 13 W1 (V=19, E=23)",
                "real_4m_dutch13_w1",
            ),
            (
                "dutch_classrooms-school4-w2",
                "Dutch Classrooms School 4 W2 (V=14, E=20)",
                "real_4m_dutch4_w2",
            ),
            (
                "aquanet-charca-de-maspalomas",
                "AquaNet Charca de Maspalomas (V=21, E=55)",
                "real_4m_aquanet_maspalomas",
            ),
            ("itc99-b02-opt", "ITC'99 b02_opt (V=27, E=48)", "real_4m_itc99_b02_opt"),
            (
                "north-g-20-45",
                "AT&T North g.20.45 (DAG control, V=20, E=25)",
                "real_4m_north_g20_45",
            ),
            (
                "gallery-pprof",
                "Graphviz Gallery gzip CPU profile (DAG control)",
                "real_4m_gallery_pprof",
            ),
            (
                "dutch_classrooms-school9-w2",
                "Limit Case: Dutch Classrooms School 9 W2 (V=39, E=98)",
                "real_limit_dutch9_w2",
            ),
            (
                "aquanet-salt-meadow-new-zealand",
                "Limit Case: AquaNet Salt Meadow NZ (V=45, E=89)",
                "real_limit_aquanet_salt",
            ),
        ]
        for cid, title, stem in real_4m_specs:
            if cid in real_cases:
                g, lbls = real_graph(cid)
                tasks.append(
                    (
                        "real",
                        stem,
                        lambda g=g, lbls=lbls, title=title, stem=stem: (
                            _render_4methods_panel(
                                g, title, out_dir, stem, category="real", labels=lbls
                            )
                        ),
                    )
                )

        if "tfl-circle-hammersmith-city-outbound" in real_cases:
            g, lbls = real_graph("tfl-circle-hammersmith-city-outbound")
            tasks.append(
                (
                    "real",
                    "real_single_tfl",
                    lambda g=g, lbls=lbls: _render_single_torus(
                        g,
                        "TfL Circle & H&C (Torus)",
                        out_dir,
                        "real_single_tfl",
                        category="real",
                        tile_mode="band",
                        labels=lbls,
                        width_rec="2col",
                    ),
                )
            )
        if "iscas89_circuits-s27" in real_cases:
            g, lbls = real_graph("iscas89_circuits-s27")
            tasks.append(
                (
                    "real",
                    "real_single_s27",
                    lambda g=g, lbls=lbls: _render_single_torus(
                        g,
                        "ISCAS'89 s27 (Torus)",
                        out_dir,
                        "real_single_s27",
                        category="real",
                        tile_mode="band",
                        labels=lbls,
                        width_rec="1col",
                    ),
                )
            )
        if "student_government-ask-recall" in real_cases:
            g, lbls = real_graph("student_government-ask-recall")
            tasks.append(
                (
                    "real",
                    "real_3x3_student_gov",
                    lambda g=g, lbls=lbls: _render_single_torus(
                        g,
                        "Student Government ask-recall (3x3 Tiling)",
                        out_dir,
                        "real_3x3_student_gov",
                        category="real",
                        tile_mode="3x3",
                        labels=lbls,
                        width_rec="1col",
                    ),
                )
            )
        if "aquanet-arctic-seas" in real_cases:
            g, lbls = real_graph("aquanet-arctic-seas")
            tasks.append(
                (
                    "real",
                    "real_3x3_aquanet_arctic",
                    lambda g=g, lbls=lbls: _render_single_torus(
                        g,
                        "AquaNet Arctic Seas (3x3 Tiling)",
                        out_dir,
                        "real_3x3_aquanet_arctic",
                        category="real",
                        tile_mode="3x3",
                        labels=lbls,
                        width_rec="1col",
                    ),
                )
            )

    # 3. Synthetic (10)
    if args.category in ("all", "synthetic"):
        tasks.append(
            (
                "synthetic",
                "synth_4m_ws_ring_20",
                lambda: _render_4methods_panel(
                    synth_map["ws_ring-20-2-1003"],
                    "Ring-Oriented WS (V=20, E=40)",
                    out_dir,
                    "synth_4m_ws_ring_20",
                    category="synthetic",
                ),
            )
        )
        tasks.append(
            (
                "synthetic",
                "synth_4m_ws_ring_50",
                lambda: _render_4methods_panel(
                    synth_map["ws_ring-50-2-1001"],
                    "Ring-Oriented WS (V=50, E=100)",
                    out_dir,
                    "synth_4m_ws_ring_50",
                    category="synthetic",
                ),
            )
        )
        tasks.append(
            (
                "synthetic",
                "synth_3x3_ws_ring_20",
                lambda: _render_single_torus(
                    synth_map["ws_ring-20-2-1003"],
                    "Ring-Oriented WS (3x3 Tiling, V=20)",
                    out_dir,
                    "synth_3x3_ws_ring_20",
                    category="synthetic",
                    tile_mode="3x3",
                    width_rec="1col",
                ),
            )
        )
        tasks.append(
            (
                "synthetic",
                "synth_4m_cycle_ring_20",
                lambda: _render_4methods_panel(
                    synth_map["cycle_ring-20-2-2001"],
                    "Fixed Cycle + Ring Chords (V=20, E=40)",
                    out_dir,
                    "synth_4m_cycle_ring_20",
                    category="synthetic",
                ),
            )
        )

        tasks.append(
            (
                "synthetic",
                "synth_cyl_vs_torus_ws_ring",
                lambda: _render_2panel_torus(
                    synth_map["ws_ring-20-2-1003"],
                    "Cylinder (Y-seam=0)",
                    synth_map["ws_ring-20-2-1003"],
                    "Torus (Ours, Y-seam used)",
                    "Second Period Effect: ws_ring-20-2-1003",
                    out_dir,
                    "synth_cyl_vs_torus_ws_ring",
                    category="synthetic",
                    left_cylinder=True,
                ),
            )
        )
        tasks.append(
            (
                "synthetic",
                "synth_cyl_vs_torus_ws_random",
                lambda: _render_2panel_torus(
                    synth_map["ws_random-20-2-1002"],
                    "Cylinder (Y-seam=0)",
                    synth_map["ws_random-20-2-1002"],
                    "Torus (Ours, Y-seam used)",
                    "Second Period Effect: ws_random-20-2-1002",
                    out_dir,
                    "synth_cyl_vs_torus_ws_random",
                    category="synthetic",
                    left_cylinder=True,
                ),
            )
        )

        tasks.append(
            (
                "synthetic",
                "synth_orient_ws_pair",
                lambda: _render_2panel_torus(
                    synth_map["ws_ring-20-2-1003"],
                    "Ring-oriented WS (same skeleton)",
                    synth_map["ws_random-20-2-1003"],
                    "Random-oriented WS (same skeleton)",
                    "Effect of Edge Orientation on Same Undirected WS Skeleton",
                    out_dir,
                    "synth_orient_ws_pair",
                    category="synthetic",
                ),
            )
        )
        tasks.append(
            (
                "synthetic",
                "synth_orient_cycle_pair",
                lambda: _render_2panel_torus(
                    synth_map["cycle_ring-20-2-2001"],
                    "Cycle + Ring Chords",
                    synth_map["cycle_random-20-2-2001"],
                    "Cycle + Random Chords",
                    "Effect of Chord Orientation with Fixed Hamiltonian Cycle",
                    out_dir,
                    "synth_orient_cycle_pair",
                    category="synthetic",
                ),
            )
        )

        tasks.append(
            (
                "synthetic",
                "synth_limit_scc_chain_20",
                lambda: _render_4methods_panel(
                    synth_map["scc_chain-20-2-1003"],
                    "Limit Case: SCC Chain (V=20, E=40)",
                    out_dir,
                    "synth_limit_scc_chain_20",
                    category="synthetic",
                ),
            )
        )
        tasks.append(
            (
                "synthetic",
                "synth_limit_random_20",
                lambda: _render_4methods_panel(
                    synth_map["random-20-2-1002"],
                    "Limit Case: General Random (V=20, E=40)",
                    out_dir,
                    "synth_limit_random_20",
                    category="synthetic",
                ),
            )
        )

    # 4. Quantitative Charts (10)
    if args.category in ("all", "charts"):
        tasks.append(
            (
                "charts",
                "chart_synthetic_4methods",
                lambda: generate_synthetic_4methods_chart(
                    Path("output/paper_synthetic_benchmark_20261208"), out_dir
                ),
            )
        )
        tasks.append(
            (
                "charts",
                "chart_cycle_control_slope",
                lambda: generate_cycle_control_chart(
                    Path("output/paper_synthetic_benchmark_20261208"), out_dir
                ),
            )
        )
        tasks.append(
            (
                "charts",
                "chart_real_graphs_4methods",
                lambda: generate_real_graphs_chart(
                    Path("output/real_graph_benchmarks_20261208"), out_dir
                ),
            )
        )
        tasks.append(
            (
                "charts",
                "chart_pipeline_ablation",
                lambda: generate_ablation_chart(
                    Path("output/paper_pipeline_ablation_20261208"), out_dir
                ),
            )
        )
        tasks.append(
            (
                "charts",
                "chart_layer_balance_5methods",
                lambda: generate_layer_balance_chart(
                    Path("output/paper_layering_supplement_20261209"), out_dir
                ),
            )
        )
        tasks.append(
            (
                "charts",
                "chart_layer_count_tradeoff",
                lambda: generate_layer_tradeoff_chart(
                    Path("output/paper_layering_supplement_20261209"), out_dir
                ),
            )
        )
        tasks.append(
            (
                "charts",
                "chart_sifting_convergence",
                lambda: generate_sifting_convergence_chart(
                    Path("output/paper_crossing_ablation_20261209"), out_dir
                ),
            )
        )
        tasks.append(
            (
                "charts",
                "chart_postproc_decomposition",
                lambda: generate_postproc_chart(
                    Path("output/paper_crossing_ablation_20261209"), out_dir
                ),
            )
        )
        tasks.append(
            (
                "charts",
                "chart_coordinates_7methods",
                lambda: generate_coordinates_chart(
                    Path("output/paper_coordinates_comparison_20261209"), out_dir
                ),
            )
        )
        tasks.append(
            (
                "charts",
                "chart_scaling_comprehensive",
                lambda: generate_scaling_chart(
                    Path("output/paper_scaling_supplement_20261209"), out_dir
                ),
            )
        )

    manifest: list[dict[str, Any]] = []
    for cat, stem, fn in tasks:
        if args.only and args.only not in stem:
            continue
        print(f"Generating [{cat}] {stem} ...", flush=True)
        meta = fn()
        manifest.append(meta)

    manifest_path = out_dir / "manifest.json"
    if args.only and manifest_path.exists():
        existing = {
            m["id"]: m for m in json.loads(manifest_path.read_text(encoding="utf-8"))
        }
        for m in manifest:
            existing[m["id"]] = m
        manifest = list(existing.values())
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Generated {len(manifest)} figures -> {out_dir}")


if __name__ == "__main__":
    main()

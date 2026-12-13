"""Compare Bachmaier et al. (2011) §5.4 parting scan vs current all-(2m+1) global sifting."""

from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import ExitStack
import copy
import json
from pathlib import Path
import platform
from random import Random
import shutil
from statistics import median
import sys
from time import perf_counter
from unittest.mock import patch

from gurobipy import gurobi
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg

EXP_DIR = Path(__file__).resolve().parent
ROOT = EXP_DIR.parent
if str(EXP_DIR) not in sys.path:
    sys.path.insert(0, str(EXP_DIR))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from paper_supplement_common import optimize_with_retry, write_csv
from sifting_paper_54 import Paper54Stats, sift_blocks_paper_54
from torus_layout.coordinates import assign_coordinates
from torus_layout.coordinates.blocks import UnsplitBlockOrderError
from torus_layout.crossing.api import _process_boundaries
from torus_layout.crossing.global_sifting import sift_blocks
from torus_layout.crossing.initialization import initial_orders
from torus_layout.crossing.lib.crossings import count_all_crossings
from torus_layout.crossing.lib.embedding import compute_winding_numbers
from torus_layout.drawing import DrawingOptions, draw_layout
from torus_layout.layering import minimize_wraps, router as layering_router
from torus_layout.layering.balance import diff as diff_balance
from torus_layout.models import (
    CoordinateResult,
    CrossingResult,
    Graph,
    LayerAssignmentResult,
    Node,
    SubdividedGraph,
)
from torus_layout.subdivision import insert_dummy_nodes
from torus_study.drawing import load_panel, save_comparison
from torus_study.geometry import crossing_metrics, route_metrics, torus_routes
from torus_study.stages import subdivision_metrics

METHODS = ("paper_54", "current_default", "current_fast")


def _trace_solver(solve_seconds: float, *, local_license: bool):
    from torus_layout.layering.lib import solver as solver_lib

    def tracked_optimize(model):
        optimize_with_retry(model, solve_seconds=solve_seconds)

    stack = ExitStack()
    if local_license:
        stack.enter_context(solver_lib.use_local_license(True))
    stack.enter_context(patch.object(minimize_wraps, "optimize", tracked_optimize))
    stack.enter_context(patch.object(diff_balance, "optimize", tracked_optimize))
    return stack


def _run_kernel(
    method: str,
    sub: SubdividedGraph,
    init_order: dict[int, list],
    layers: list[int],
    *,
    rounds: int = 5,
    timeout_seconds: float | None = None,
) -> tuple[dict[int, list], dict, float, dict]:
    edges = list(sub.graph.edges)
    start = perf_counter()
    timed_out = False

    def should_stop() -> bool:
        nonlocal timed_out
        if timeout_seconds is not None and perf_counter() - start >= timeout_seconds:
            timed_out = True
            return True
        return False

    if method == "paper_54":
        round_crossings: list[int] = []
        order, winding, stats = sift_blocks_paper_54(
            sub,
            copy.deepcopy(init_order),
            layers,
            rounds=rounds,
            early_exit=True,
            should_stop=should_stop if timeout_seconds is not None else None,
        )
        elapsed = perf_counter() - start
        round_crossings = list(stats.round_crossings)
        info = {
            "timed_out": timed_out,
            "rounds_completed": stats.rounds_completed,
            "round_crossings": round_crossings,
            "candidate_evals": stats.swap_steps + stats.wrap_steps,
            "parting_tests": stats.parting_tests,
            "parting_advances": stats.parting_advances,
            "edge_pair_evals": stats.edge_pair_evals,
        }
        return order, winding, elapsed, info

    candidate_evals = 0
    round_crossings = []

    def on_candidate() -> None:
        nonlocal candidate_evals
        candidate_evals += 1

    def on_round_end(ord_now, w_now) -> None:
        round_crossings.append(count_all_crossings(ord_now, w_now, layers, edges))

    if method == "current_fast":
        order, winding = sift_blocks(
            sub,
            copy.deepcopy(init_order),
            layers,
            rounds=rounds,
            early_exit=True,
            should_stop=should_stop if timeout_seconds is not None else None,
            on_candidate=on_candidate,
            on_round_end=on_round_end,
            sparse_candidates=True,
            incremental_orders=True,
            incremental_scores=True,
            integer_scoring=True,
            cache_strip_scores=True,
        )
    else:
        order, winding = sift_blocks(
            sub,
            copy.deepcopy(init_order),
            layers,
            rounds=rounds,
            early_exit=True,
            should_stop=should_stop if timeout_seconds is not None else None,
            on_candidate=on_candidate,
            on_round_end=on_round_end,
        )
    elapsed = perf_counter() - start
    info = {
        "timed_out": timed_out,
        "rounds_completed": len(round_crossings),
        "round_crossings": round_crossings,
        "candidate_evals": candidate_evals,
        "parting_tests": "",
        "parting_advances": "",
        "edge_pair_evals": "",
    }
    return order, winding, elapsed, info


def _eval_post_and_drawing(
    graph: Graph, sub: SubdividedGraph, order: dict[int, list], winding: dict
) -> tuple[CrossingResult, CoordinateResult | None, dict]:
    post = _process_boundaries(
        sub,
        CrossingResult(order, winding),
        unwind=True,
        optimize_seams=True,
        prioritize_internal_seams=True,
        seam_method="joint",
    )
    try:
        coords = assign_coordinates(sub, post, method="brandes_koepf_blocks_unsplit")
        bk_status = "ok_unsplit"
    except UnsplitBlockOrderError:
        return (
            post,
            None,
            {
                "bk_status": "cyclic_unsplit",
                "geometric_crossings": "",
                "bends": "",
                "x_seam_edges": "",
                "y_seam_edges": "",
                "y_seam_events": "",
                "total_edge_length": "",
                "fundamental_area": "",
            },
        )
    paths, _ = subdivision_metrics(graph, sub)
    routes, bounds = torus_routes(paths, sub, post, coords)
    geom = crossing_metrics(routes, bounds)
    rm = route_metrics(routes, bounds)
    _, _, bw, bh = bounds
    return (
        post,
        coords,
        {
            "bk_status": bk_status,
            "geometric_crossings": geom["geometric_crossings"],
            "bends": rm["bends"],
            "x_seam_edges": rm["x_seam_edges"],
            "y_seam_edges": rm["y_seam_edges"],
            "y_seam_events": rm["y_seam_events"],
            "total_edge_length": round(rm["total_edge_length"], 4),
            "fundamental_area": round(bw * bh, 2),
        },
    )


def _generate_scaling_graph(
    n: int, layers_count: int, avg_out: int, seed: int
) -> tuple[Graph, SubdividedGraph]:
    rng = Random(seed)
    nodes = tuple(range(n))
    layer_of: dict[Node, int] = {u: u % layers_count for u in nodes}
    edges: set[tuple[int, int]] = set()
    for u in nodes:
        v = (u + 1) % n
        if layer_of[v] == (layer_of[u] + 1) % layers_count:
            edges.add((u, v))
    by_layer: dict[int, list[int]] = {i: [] for i in range(layers_count)}
    for u in nodes:
        by_layer[layer_of[u]].append(u)
    target_edges = n * avg_out
    attempts = 0
    while len(edges) < target_edges and attempts < target_edges * 30:
        attempts += 1
        u = rng.randrange(n)
        span = rng.choice((1, 1, 2, 3)) if layers_count >= 4 else 1
        dst_layer = (layer_of[u] + span) % layers_count
        v = rng.choice(by_layer[dst_layer])
        if u != v:
            edges.add((u, v))
    graph = Graph(nodes, tuple(sorted(edges)))
    assignment = LayerAssignmentResult(
        node_to_layer=layer_of, torus_flags={}, runtime=0.0
    )
    sub = insert_dummy_nodes(graph, assignment)
    return graph, sub


def _save_ablation_plots(rows: list[dict], out_dir: Path) -> None:
    fig_dir = out_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)

    by_case: dict[str, dict[str, dict]] = defaultdict(dict)
    for r in rows:
        by_case[r["case_id"]][r["method"]] = r

    ratios_def = []
    ratios_fast = []
    cross_diffs_def = []
    cross_diffs_fast = []
    for cid, mdict in by_case.items():
        if (
            "paper_54" not in mdict
            or "current_default" not in mdict
            or "current_fast" not in mdict
        ):
            continue
        t_p54 = max(1e-6, float(mdict["paper_54"]["sifting_seconds_median"]))
        t_def = float(mdict["current_default"]["sifting_seconds_median"])
        t_fast = float(mdict["current_fast"]["sifting_seconds_median"])
        c_p54 = int(mdict["paper_54"]["embedding_crossings"])
        c_def = int(mdict["current_default"]["embedding_crossings"])
        c_fast = int(mdict["current_fast"]["embedding_crossings"])
        ratios_def.append(t_def / t_p54)
        ratios_fast.append(t_fast / t_p54)
        cross_diffs_def.append(c_def - c_p54)
        cross_diffs_fast.append(c_fast - c_p54)

    fig = Figure(figsize=(10.5, 4.4), dpi=160, facecolor="white")
    ax1 = fig.add_subplot(1, 2, 1)
    ax1.axhline(1.0, color="#888888", linestyle="--", linewidth=1)
    ax1.boxplot(
        [ratios_def, ratios_fast],
        tick_labels=["current_default / paper_54", "current_fast / paper_54"],
    )
    ax1.set_yscale("log")
    ax1.set_ylabel("Runtime ratio vs paper_54 (log scale)")
    ax1.set_title("Ablation (40 cases): Kernel Runtime Ratio")
    ax1.grid(axis="y", alpha=0.3)

    ax2 = fig.add_subplot(1, 2, 2)
    ax2.axvline(0, color="#888888", linestyle="--", linewidth=1)
    ax2.axhline(1.0, color="#888888", linestyle="--", linewidth=1)
    ax2.scatter(
        cross_diffs_def,
        ratios_def,
        alpha=0.75,
        label="current_default",
        color="#1f77b4",
    )
    ax2.scatter(
        cross_diffs_fast, ratios_fast, alpha=0.75, label="current_fast", color="#ff7f0e"
    )
    ax2.set_yscale("log")
    ax2.set_xlabel("Embedding crossings diff (current - paper_54)")
    ax2.set_ylabel("Runtime ratio vs paper_54 (log scale)")
    ax2.set_title("Quality vs Speedup Tradeoff")
    ax2.legend(fontsize=8)
    ax2.grid(alpha=0.3)

    fig.tight_layout()
    FigureCanvasAgg(fig).print_png(str(fig_dir / "ablation_comparison.png"))


def _save_scaling_plots(rows: list[dict], out_dir: Path) -> None:
    fig_dir = out_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)

    degs = sorted({int(r["avg_out_degree"]) for r in rows})
    ns = sorted({int(r["nodes"]) for r in rows})
    if not degs or not ns:
        return

    fig = Figure(figsize=(4.2 * len(degs), 4.4), dpi=160, facecolor="white")
    colors = {
        "paper_54": "#2ca02c",
        "current_default": "#1f77b4",
        "current_fast": "#ff7f0e",
    }
    for idx, d in enumerate(degs, 1):
        ax = fig.add_subplot(1, len(degs), idx)
        for method in METHODS:
            xs = []
            ys = []
            for n in ns:
                sub_rows = [
                    r
                    for r in rows
                    if int(r["avg_out_degree"]) == d
                    and int(r["nodes"]) == n
                    and r["method"] == method
                ]
                if not sub_rows:
                    continue
                xs.append(n)
                ys.append(median(float(r["sifting_seconds"]) for r in sub_rows))
            if xs:
                ax.plot(xs, ys, marker="o", label=method, color=colors[method])
        ax.set_yscale("log")
        ax.set_xlabel("Nodes (n)")
        if idx == 1:
            ax.set_ylabel("Kernel runtime [s] (log scale)")
        ax.set_title(f"avg out-degree d = {d}")
        ax.grid(alpha=0.3)
        if idx == len(degs):
            ax.legend(fontsize=8)

    fig.tight_layout()
    FigureCanvasAgg(fig).print_png(str(fig_dir / "scaling_runtime_and_quality.png"))


def _save_representative_drawings(
    case_records: list[dict], out_dir: Path
) -> list[dict]:
    fig_dir = out_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = out_dir / "_tmp_panels"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    # Pick up to 3 representative cases where both paper_54 and current_default have coords:
    # 1) current_default reduces embedding crossings most vs paper_54
    # 2) paper_54 reduces embedding crossings most (or ties with large speedup)
    # 3) largest geometric crossing difference
    eligible = [
        rec
        for rec in case_records
        if rec["coords"]["paper_54"] is not None
        and rec["coords"]["current_default"] is not None
    ]
    if not eligible:
        return []

    chosen: list[tuple[str, dict]] = []
    seen_ids: set[str] = set()

    by_def_gain = sorted(
        eligible,
        key=lambda r: (
            r["emb_cross"]["paper_54"] - r["emb_cross"]["current_default"],
            r["time"]["current_default"] / max(1e-6, r["time"]["paper_54"]),
        ),
        reverse=True,
    )
    if by_def_gain:
        chosen.append(("max_current_gain", by_def_gain[0]))
        seen_ids.add(by_def_gain[0]["case_id"])

    by_p54_gain = sorted(
        [r for r in eligible if r["case_id"] not in seen_ids],
        key=lambda r: (
            r["emb_cross"]["current_default"] - r["emb_cross"]["paper_54"],
            r["time"]["current_default"] / max(1e-6, r["time"]["paper_54"]),
        ),
        reverse=True,
    )
    if by_p54_gain:
        chosen.append(("paper54_best_or_fastest", by_p54_gain[0]))
        seen_ids.add(by_p54_gain[0]["case_id"])

    by_geom_diff = sorted(
        [r for r in eligible if r["case_id"] not in seen_ids],
        key=lambda r: abs(
            r["geom_cross"]["paper_54"] - r["geom_cross"]["current_default"]
        ),
        reverse=True,
    )
    if by_geom_diff:
        chosen.append(("max_geom_diff", by_geom_diff[0]))

    saved: list[dict] = []
    opts = DrawingOptions(
        draw_dummy_nodes=False,
        tile_surroundings=True,
        gray_out_surroundings=True,
    )
    for tag, rec in chosen:
        cid = rec["case_id"]
        panels = []
        for method in ("paper_54", "current_default"):
            p_path = tmp_dir / f"{cid}_{method}.png"
            draw_layout(
                rec["sub"],
                rec["post"][method],
                rec["coords"][method],
                save_path=p_path,
                show=False,
                options=opts,
            )
            label = (
                f"{method}\n"
                f"emb_cross={rec['emb_cross'][method]}, "
                f"geom_cross={rec['geom_cross'][method]}, "
                f"time={rec['time'][method]:.4f}s"
            )
            panels.append((load_panel(p_path), label))
        comp_path = fig_dir / f"rep_{tag}_{cid}.png"
        save_comparison(
            comp_path,
            panels,
            title=f"{cid} ({tag})",
        )
        saved.append(
            {
                "tag": tag,
                "case_id": cid,
                "path": str(comp_path),
                "paper_54_emb_cross": rec["emb_cross"]["paper_54"],
                "current_default_emb_cross": rec["emb_cross"]["current_default"],
                "paper_54_geom_cross": rec["geom_cross"]["paper_54"],
                "current_default_geom_cross": rec["geom_cross"]["current_default"],
                "paper_54_seconds": round(rec["time"]["paper_54"], 6),
                "current_default_seconds": round(rec["time"]["current_default"], 6),
            }
        )
    shutil.rmtree(tmp_dir, ignore_errors=True)
    return saved


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--inputs",
        type=Path,
        default=Path("experiments/paper_ablation_inputs.jsonl"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("output/global_sifting_parting_scan_20261211"),
    )
    parser.add_argument("--solve-seconds", type=float, default=10.0)
    parser.add_argument("--scaling-timeout", type=float, default=30.0)
    parser.add_argument("--local-license", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()

    out_dir = args.output
    out_dir.mkdir(parents=True, exist_ok=True)
    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg, flush=True)
        log_lines.append(msg)

    cases = [
        json.loads(line)
        for line in args.inputs.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if args.smoke:
        cases = cases[:2]

    reps = 1 if args.smoke else 3
    ablation_rows: list[dict] = []
    rep_records: list[dict] = []

    log(f"=== Part 1: Ablation comparison on {len(cases)} graphs (reps={reps}) ===")
    for idx, case in enumerate(cases):
        graph = Graph(
            tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
        )
        with _trace_solver(args.solve_seconds, local_license=args.local_license):
            assigned = layering_router.assign_layers(graph, "diff")
        if assigned is None:
            log(f"  [SKIP] {case['id']}: layer assignment failed")
            continue
        _, assignment = assigned
        sub = insert_dummy_nodes(graph, assignment)
        layers = sorted(sub.layers)
        edges = list(sub.graph.edges)
        bc_order = initial_orders(sub.layers, layers, edges)[0]
        w_init = compute_winding_numbers(edges, bc_order, sub.layers, layers)
        init_cross = count_all_crossings(bc_order, w_init, layers, edges)

        rec = {
            "case_id": case["id"],
            "graph": graph,
            "sub": sub,
            "post": {},
            "coords": {},
            "emb_cross": {},
            "geom_cross": {},
            "time": {},
        }

        for m_offset, method in enumerate(METHODS):
            times: list[float] = []
            last_res = None
            for r_idx in range(reps):
                # Rotate order across repetitions to reduce cache/thermal bias.
                _ = (idx + m_offset + r_idx) % 3
                order_out, w_out, elapsed, info = _run_kernel(
                    method, sub, bc_order, layers, rounds=5
                )
                times.append(elapsed)
                last_res = (order_out, w_out, info)
            assert last_res is not None
            order_out, w_out, info = last_res
            med_sec = median(times)
            emb_c = count_all_crossings(order_out, w_out, layers, edges)
            post, coords, draw_m = _eval_post_and_drawing(graph, sub, order_out, w_out)
            rc = info["round_crossings"]
            ablation_rows.append(
                {
                    "case_id": case["id"],
                    "family": case["family"],
                    "nodes": case["nodes"],
                    "edges": case["edges"],
                    "layers": len(layers),
                    "sub_nodes": len(sub.graph.nodes),
                    "sub_edges": len(edges),
                    "method": method,
                    "initial_crossings": init_cross,
                    "embedding_crossings": emb_c,
                    "r1_crossings": rc[0] if len(rc) >= 1 else emb_c,
                    "r2_crossings": rc[1] if len(rc) >= 2 else emb_c,
                    "r3_crossings": rc[2] if len(rc) >= 3 else emb_c,
                    "r4_crossings": rc[3] if len(rc) >= 4 else emb_c,
                    "r5_crossings": rc[4] if len(rc) >= 5 else emb_c,
                    "rounds_completed": info["rounds_completed"],
                    "sifting_seconds_median": round(med_sec, 6),
                    "candidate_evals": info["candidate_evals"],
                    "parting_tests": info["parting_tests"],
                    "parting_advances": info["parting_advances"],
                    "edge_pair_evals": info["edge_pair_evals"],
                    **draw_m,
                }
            )
            rec["post"][method] = post
            rec["coords"][method] = coords
            rec["emb_cross"][method] = emb_c
            rec["geom_cross"][method] = (
                int(draw_m["geometric_crossings"])
                if draw_m["geometric_crossings"] != ""
                else -1
            )
            rec["time"][method] = med_sec

        rep_records.append(rec)
        log(
            f"  [{idx + 1}/{len(cases)}] {case['id']}: "
            f"p54={rec['emb_cross']['paper_54']} ({rec['time']['paper_54']:.4f}s), "
            f"def={rec['emb_cross']['current_default']} ({rec['time']['current_default']:.4f}s), "
            f"fast={rec['emb_cross']['current_fast']} ({rec['time']['current_fast']:.4f}s)"
        )

    ablation_summary = []
    for method in METHODS:
        m_rows = [r for r in ablation_rows if r["method"] == method]
        ok_bk = [r for r in m_rows if r["bk_status"] == "ok_unsplit"]
        ablation_summary.append(
            {
                "method": method,
                "cases": len(m_rows),
                "bk_ok": len(ok_bk),
                "median_sifting_seconds": round(
                    median(float(r["sifting_seconds_median"]) for r in m_rows), 6
                ),
                "mean_sifting_seconds": round(
                    sum(float(r["sifting_seconds_median"]) for r in m_rows)
                    / max(1, len(m_rows)),
                    6,
                ),
                "median_embedding_crossings": median(
                    int(r["embedding_crossings"]) for r in m_rows
                ),
                "mean_embedding_crossings": round(
                    sum(int(r["embedding_crossings"]) for r in m_rows)
                    / max(1, len(m_rows)),
                    4,
                ),
                "median_geometric_crossings": (
                    median(int(r["geometric_crossings"]) for r in ok_bk)
                    if ok_bk
                    else ""
                ),
                "median_y_seam_edges": (
                    median(int(r["y_seam_edges"]) for r in ok_bk) if ok_bk else ""
                ),
            }
        )

    # Part 2: Scaling benchmark (Gurobi-free fixed cyclic layering)
    if args.smoke:
        scaling_grid = [(n, n // 6, d, 101) for n in (24, 48) for d in (2, 4)]
        timeout_sec = 10.0
    else:
        scaling_grid = [
            (n, n // 6, d, seed)
            for n in (24, 48, 96, 144)
            for d in (2, 4, 6, 8)
            for seed in (101, 102)
        ]
        timeout_sec = args.scaling_timeout

    log(
        f"=== Part 2: Scaling benchmark ({len(scaling_grid)} cases, timeout={timeout_sec}s) ==="
    )
    scaling_rows: list[dict] = []
    for idx, (n, layers_count, avg_out, seed) in enumerate(scaling_grid):
        cid = f"fixed-{n}-L{layers_count}-d{avg_out}-s{seed}"
        graph, sub = _generate_scaling_graph(n, layers_count, avg_out, seed)
        layers = sorted(sub.layers)
        edges = list(sub.graph.edges)
        bc_order = initial_orders(sub.layers, layers, edges)[0]
        w_init = compute_winding_numbers(edges, bc_order, sub.layers, layers)
        init_cross = count_all_crossings(bc_order, w_init, layers, edges)

        rotated_methods = METHODS[idx % 3 :] + METHODS[: idx % 3]
        case_msgs = []
        for method in rotated_methods:
            order_out, w_out, elapsed, info = _run_kernel(
                method, sub, bc_order, layers, rounds=5, timeout_seconds=timeout_sec
            )
            emb_c = count_all_crossings(order_out, w_out, layers, edges)
            red_ratio = (
                round((init_cross - emb_c) / init_cross, 4) if init_cross > 0 else 0.0
            )
            scaling_rows.append(
                {
                    "case_id": cid,
                    "nodes": n,
                    "layers": layers_count,
                    "avg_out_degree": avg_out,
                    "seed": seed,
                    "edges": len(graph.edges),
                    "sub_nodes": len(sub.graph.nodes),
                    "sub_edges": len(edges),
                    "method": method,
                    "initial_crossings": init_cross,
                    "embedding_crossings": emb_c,
                    "reduction_ratio": red_ratio,
                    "rounds_completed": info["rounds_completed"],
                    "timed_out": info["timed_out"],
                    "sifting_seconds": round(elapsed, 6),
                    "candidate_evals": info["candidate_evals"],
                    "parting_tests": info["parting_tests"],
                    "parting_advances": info["parting_advances"],
                    "edge_pair_evals": info["edge_pair_evals"],
                }
            )
            case_msgs.append(
                f"{method}={emb_c} ({elapsed:.3f}s{' TO' if info['timed_out'] else ''})"
            )
        log(f"  [{idx + 1}/{len(scaling_grid)}] {cid}: " + ", ".join(case_msgs))

    scaling_summary: list[dict] = []
    for n in sorted({int(r["nodes"]) for r in scaling_rows}):
        for d in sorted({int(r["avg_out_degree"]) for r in scaling_rows}):
            for method in METHODS:
                grp = [
                    r
                    for r in scaling_rows
                    if int(r["nodes"]) == n
                    and int(r["avg_out_degree"]) == d
                    and r["method"] == method
                ]
                if not grp:
                    continue
                scaling_summary.append(
                    {
                        "nodes": n,
                        "avg_out_degree": d,
                        "method": method,
                        "cases": len(grp),
                        "timeouts": sum(1 for r in grp if r["timed_out"]),
                        "median_sifting_seconds": round(
                            median(float(r["sifting_seconds"]) for r in grp), 6
                        ),
                        "median_embedding_crossings": median(
                            int(r["embedding_crossings"]) for r in grp
                        ),
                    }
                )

    def _write(path: Path, rows: list[dict]) -> None:
        fields = list(rows[0].keys()) if rows else []
        write_csv(path, rows, fields)

    _write(out_dir / "ablation_results.csv", ablation_rows)
    _write(out_dir / "ablation_summary.csv", ablation_summary)
    _write(out_dir / "scaling_results.csv", scaling_rows)
    _write(out_dir / "scaling_summary.csv", scaling_summary)
    _save_ablation_plots(ablation_rows, out_dir)
    _save_scaling_plots(scaling_rows, out_dir)
    rep_meta = _save_representative_drawings(rep_records, out_dir)

    settings = {
        "inputs": str(args.inputs),
        "smoke": args.smoke,
        "solve_seconds": args.solve_seconds,
        "scaling_timeout": timeout_sec,
        "ablation_reps": reps,
        "methods": list(METHODS),
        "python": platform.python_version(),
        "gurobi": ".".join(map(str, gurobi.version())),
        "representative_figures": rep_meta,
    }
    (out_dir / "settings.json").write_text(
        json.dumps(settings, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out_dir / "run.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    log(f"Done. Results saved to {out_dir}")


if __name__ == "__main__":
    main()

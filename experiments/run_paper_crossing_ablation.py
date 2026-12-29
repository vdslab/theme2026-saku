"""Sequential crossing-reduction ablation: C1 (init), C2 (rounds 0..10), C3 (post-processing)."""

from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import ExitStack
import copy
import json
from pathlib import Path
import platform
from statistics import median
import sys
from time import perf_counter
from unittest.mock import patch

from gurobipy import gurobi

from paper_supplement_common import optimize_with_retry, write_csv
from torus_layout.coordinates import assign_coordinates
from torus_layout.coordinates.blocks import UnsplitBlockOrderError
from torus_layout.crossing.api import _process_boundaries
from torus_layout.crossing.global_sifting import sift_blocks
from torus_layout.crossing.initialization import initial_orders
from torus_layout.crossing.lib.crossings import count_all_crossings
from torus_layout.crossing.lib.embedding import (
    compute_winding_numbers,
    postprocess_sifting_rotations,
)
from torus_layout.crossing.seam import seam_score
from torus_layout.layering import minimize_wraps, router as layering_router
from torus_layout.layering.balance import diff as diff_balance
from torus_layout.models import CrossingResult, Graph
from torus_layout.subdivision import insert_dummy_nodes
from torus_study.geometry import crossing_metrics, route_metrics, torus_routes
from torus_study.stages import subdivision_metrics

ROUNDS_SWEEP = (0, 1, 2, 3, 5, 10)
POSTPROC_VARIANTS = (
    "sifting_only",
    "plus_algo2",
    "plus_unwind",
    "plus_legacy_dp",
    "plus_joint_dp",
)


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


def _eval_drawing(
    graph: Graph, sub, crossing: CrossingResult, *, allow_fallback_bk: bool = True
) -> dict:
    try:
        coords = assign_coordinates(
            sub, crossing, method="brandes_koepf_blocks_unsplit"
        )
        bk_status = "ok_unsplit"
    except UnsplitBlockOrderError:
        if not allow_fallback_bk:
            return {"bk_status": "cyclic_unsplit"}
        coords = assign_coordinates(sub, crossing, method="brandes_koepf")
        bk_status = "fallback_standard_bk"

    paths, _ = subdivision_metrics(graph, sub)
    routes, bounds = torus_routes(paths, sub, crossing, coords)
    geom = crossing_metrics(routes, bounds)
    rm = route_metrics(routes, bounds)
    _, _, bw, bh = bounds
    return {
        "bk_status": bk_status,
        "geometric_crossings": geom["geometric_crossings"],
        "bends": rm["bends"],
        "x_seam_edges": rm["x_seam_edges"],
        "y_seam_edges": rm["y_seam_edges"],
        "y_seam_events": rm["y_seam_events"],
        "total_edge_length": round(rm["total_edge_length"], 4),
        "fundamental_area": round(bw * bh, 2),
    }


def _med(items: list[dict], key: str) -> float | str:
    vals = [float(r[key]) for r in items if r.get(key) not in ("", None)]
    return round(median(vals), 4) if vals else ""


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
        default=Path("output/paper_crossing_ablation_20261209"),
    )
    parser.add_argument("--solve-seconds", type=float, default=10.0)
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

    c1_rows: list[dict] = []
    c2_rows: list[dict] = []
    c3_rows: list[dict] = []

    log(f"=== Crossing ablation on {len(cases)} graphs ===")
    for idx, case in enumerate(cases, 1):
        graph = Graph(
            tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
        )
        with _trace_solver(args.solve_seconds, local_license=args.local_license):
            assigned = layering_router.assign_layers(graph, "diff")
        assert assigned is not None
        _, assignment = assigned
        sub = insert_dummy_nodes(graph, assignment)
        layers = sorted(sub.layers)
        edges = list(sub.graph.edges)

        # C1: input order vs circular barycenter order
        input_order = {layer: list(sub.layers[layer]) for layer in layers}
        t_init0 = perf_counter()
        bc_order = initial_orders(sub.layers, layers, edges)[0]
        init_sec = perf_counter() - t_init0

        for init_name, order0 in (
            ("input_order", input_order),
            ("barycenter", bc_order),
        ):
            w0 = compute_winding_numbers(edges, order0, sub.layers, layers)
            c0 = count_all_crossings(order0, w0, layers, edges)
            t0 = perf_counter()
            order5, w5 = sift_blocks(sub, copy.deepcopy(order0), layers, rounds=5)
            sift_sec = perf_counter() - t0
            c5 = count_all_crossings(order5, w5, layers, edges)
            c1_rows.append(
                {
                    "case_id": case["id"],
                    "family": case["family"],
                    "nodes": case["nodes"],
                    "edges": case["edges"],
                    "init_method": init_name,
                    "initial_crossings": c0,
                    "after_5r_crossings": c5,
                    "init_seconds": round(
                        init_sec if init_name == "barycenter" else 0.0, 6
                    ),
                    "sifting_seconds": round(sift_sec, 6),
                }
            )

        # C2: rounds sweep 0..10
        for r in ROUNDS_SWEEP:
            t0 = perf_counter()
            if r == 0:
                order_r = copy.deepcopy(bc_order)
                w_r = compute_winding_numbers(edges, order_r, sub.layers, layers)
            else:
                order_r, w_r = sift_blocks(
                    sub, copy.deepcopy(bc_order), layers, rounds=r
                )
            sift_sec = perf_counter() - t0
            emb_c = count_all_crossings(order_r, w_r, layers, edges)
            post_r = _process_boundaries(
                sub,
                CrossingResult(order_r, w_r),
                unwind=True,
                optimize_seams=True,
                prioritize_internal_seams=True,
                seam_method="joint",
            )
            draw_m = _eval_drawing(graph, sub, post_r)
            c2_rows.append(
                {
                    "case_id": case["id"],
                    "family": case["family"],
                    "nodes": case["nodes"],
                    "edges": case["edges"],
                    "rounds": r,
                    "embedding_crossings": emb_c,
                    "sifting_seconds": round(sift_sec, 6),
                    **draw_m,
                }
            )

        # C3: post-processing decomposition from fixed 5R sifting output
        order5_bc, w5_bc = sift_blocks(sub, copy.deepcopy(bc_order), layers, rounds=5)
        base_emb = CrossingResult(order5_bc, w5_bc)

        def _apply_post(variant: str) -> CrossingResult:
            ord_c = copy.deepcopy(base_emb.order)
            w_c = dict(base_emb.winding_numbers)
            emb = CrossingResult(ord_c, w_c)
            if variant == "sifting_only":
                return emb
            if variant == "plus_algo2":
                postprocess_sifting_rotations(ord_c, w_c, layers, edges)
                return CrossingResult(ord_c, w_c)
            if variant == "plus_unwind":
                return _process_boundaries(
                    sub,
                    emb,
                    unwind=True,
                    optimize_seams=False,
                    prioritize_internal_seams=True,
                )
            if variant == "plus_legacy_dp":
                return _process_boundaries(
                    sub,
                    emb,
                    unwind=True,
                    optimize_seams=True,
                    prioritize_internal_seams=True,
                    seam_method="legacy",
                )
            return _process_boundaries(
                sub,
                emb,
                unwind=True,
                optimize_seams=True,
                prioritize_internal_seams=True,
                seam_method="joint",
            )

        for variant in POSTPROC_VARIANTS:
            timings = []
            post_res = base_emb
            for _ in range(3 if args.smoke else 5):
                t0 = perf_counter()
                post_res = _apply_post(variant)
                timings.append(perf_counter() - t0)
            emb_c = count_all_crossings(
                post_res.order, post_res.winding_numbers, layers, edges
            )
            inner_seams, total_seams = seam_score(sub, post_res, True)
            draw_m = _eval_drawing(graph, sub, post_res, allow_fallback_bk=False)
            c3_rows.append(
                {
                    "case_id": case["id"],
                    "family": case["family"],
                    "nodes": case["nodes"],
                    "edges": case["edges"],
                    "variant": variant,
                    "embedding_crossings": emb_c,
                    "inner_seam_segments": inner_seams,
                    "total_seam_segments": total_seams,
                    "postproc_ms": round(median(timings) * 1000.0, 4),
                    **draw_m,
                }
            )
        log(f"[C {idx}/{len(cases)}] {case['id']} done")

    write_csv(out_dir / "init_results.csv", c1_rows, list(c1_rows[0].keys()))
    write_csv(out_dir / "rounds_results.csv", c2_rows, list(c2_rows[0].keys()))
    write_csv(out_dir / "postproc_results.csv", c3_rows, list(c3_rows[0].keys()))

    # Summaries
    rounds_summary = []
    for r in ROUNDS_SWEEP:
        items = [x for x in c2_rows if x["rounds"] == r]
        rounds_summary.append(
            {
                "rounds": r,
                "n": len(items),
                "median_embedding_crossings": _med(items, "embedding_crossings"),
                "median_geometric_crossings": _med(items, "geometric_crossings"),
                "median_bends": _med(items, "bends"),
                "median_sifting_s": _med(items, "sifting_seconds"),
            }
        )
    write_csv(
        out_dir / "rounds_summary.csv", rounds_summary, list(rounds_summary[0].keys())
    )

    post_summary = []
    for variant in POSTPROC_VARIANTS:
        items = [x for x in c3_rows if x["variant"] == variant]
        ok_unsplit = [x for x in items if x["bk_status"] == "ok_unsplit"]
        post_summary.append(
            {
                "variant": variant,
                "n": len(items),
                "ok_unsplit": len(ok_unsplit),
                "median_embedding_crossings": _med(items, "embedding_crossings"),
                "median_inner_seams": _med(items, "inner_seam_segments"),
                "median_total_seams": _med(items, "total_seam_segments"),
                "median_postproc_ms": _med(items, "postproc_ms"),
                "median_geom_crossings_ok": _med(ok_unsplit, "geometric_crossings"),
                "median_area_ok": _med(ok_unsplit, "fundamental_area"),
                "median_length_ok": _med(ok_unsplit, "total_edge_length"),
            }
        )
    write_csv(
        out_dir / "postproc_summary.csv", post_summary, list(post_summary[0].keys())
    )

    # Paired vs sifting_only
    by_case: dict[str, dict[str, dict]] = defaultdict(dict)
    for r in c3_rows:
        by_case[r["case_id"]][r["variant"]] = r
    post_paired = []
    for variant in POSTPROC_VARIANTS:
        if variant == "sifting_only":
            continue
        diffs_seam, diffs_cross = [], []
        for cid, m in by_case.items():
            b, v = m.get("sifting_only"), m.get(variant)
            if b and v:
                diffs_seam.append(v["total_seam_segments"] - b["total_seam_segments"])
                diffs_cross.append(v["embedding_crossings"] - b["embedding_crossings"])
        post_paired.append(
            {
                "variant": variant,
                "n_pairs": len(diffs_seam),
                "seams_reduced": sum(1 for d in diffs_seam if d < 0),
                "median_seam_diff": round(median(diffs_seam), 2) if diffs_seam else "",
                "crossings_preserved": sum(1 for d in diffs_cross if d == 0),
            }
        )
    write_csv(out_dir / "postproc_paired.csv", post_paired, list(post_paired[0].keys()))

    settings = {
        "python": platform.python_version(),
        "gurobi": ".".join(map(str, gurobi.version())),
        "smoke": args.smoke,
        "command": " ".join(sys.argv),
    }
    (out_dir / "settings.json").write_text(
        json.dumps(settings, indent=2), encoding="utf-8"
    )
    (out_dir / "run.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

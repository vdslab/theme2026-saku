"""Sequential layering supplement: B1 (5 balance variants) & B2 (L vs T(L) trade-off curves)."""

from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import ExitStack
import csv
import json
import math
from pathlib import Path
import platform
from random import Random
from statistics import median
import sys
from time import perf_counter
from unittest.mock import patch

from gurobipy import gurobi
import networkx as nx

from paper_supplement_common import (
    CaseTimeout,
    optimize_with_retry,
    time_limit,
    write_csv,
)
from torus_layout import pipeline
from torus_layout.coordinates import assign_coordinates
from torus_layout.coordinates.blocks import UnsplitBlockOrderError
from torus_layout.crossing import reduce_crossings
from torus_layout.crossing.seam import seam_score
from torus_layout.layering import minimize_wraps, router as layering_router
from torus_layout.layering.balance import (
    diff as diff_balance,
    diff_square as diff_square_balance,
    qp as qp_balance,
)
from torus_layout.models import Graph, LayerAssignmentResult, PipelineConfig
from torus_layout.subdivision import insert_dummy_nodes
from torus_study.geometry import crossing_metrics, route_metrics, torus_routes
from torus_study.stages import assignment_metrics, subdivision_metrics

BALANCE_VARIANTS = ("no_balance", "diff", "diff_square", "qp", "barycenter")


def _trace_solver(solve_seconds: float, *, local_license: bool):
    from torus_layout.layering.lib import solver as solver_lib

    def tracked_optimize(model):
        optimize_with_retry(model, solve_seconds=solve_seconds)

    stack = ExitStack()
    if local_license:
        stack.enter_context(solver_lib.use_local_license(True))
    stack.enter_context(patch.object(minimize_wraps, "optimize", tracked_optimize))
    stack.enter_context(patch.object(diff_balance, "optimize", tracked_optimize))
    stack.enter_context(patch.object(diff_square_balance, "optimize", tracked_optimize))
    stack.enter_context(patch.object(qp_balance, "optimize", tracked_optimize))
    return stack


def _check_assignment_valid(
    graph: Graph, assignment: LayerAssignmentResult, layer_count: int, torus_count: int
) -> tuple[bool, int]:
    """Return (is_valid, violation_count)."""
    if not assignment.node_to_layer:
        return False, len(graph.edges) + len(graph.nodes)
    violations = 0
    for u in graph.nodes:
        lu = assignment.node_to_layer.get(u)
        if lu is None or not (0 <= lu < layer_count):
            violations += 1
    wraps = 0
    for u, v in set(graph.edges):
        lu = assignment.node_to_layer.get(u, -999)
        lv = assignment.node_to_layer.get(v, -999)
        t = 1 if assignment.torus_flags.get((u, v), False) else 0
        wraps += t
        if lv - lu + layer_count * t < 1:
            violations += 1
    if wraps > torus_count:
        violations += wraps - torus_count
    return violations == 0, violations


def _run_downstream(graph: Graph, assignment: LayerAssignmentResult) -> dict:
    sub = insert_dummy_nodes(graph, assignment)
    _, sub_stats = subdivision_metrics(graph, sub)
    crossing = reduce_crossings(
        sub,
        rounds=5,
        optimize_seams=True,
        unwind=True,
        sifting_method="global",
        algo2=False,
        prioritize_internal_seams=True,
        seam_method="joint",
    )
    seam_used = "joint"
    try:
        coords = assign_coordinates(
            sub, crossing, method="brandes_koepf_blocks_unsplit"
        )
    except UnsplitBlockOrderError:
        crossing = reduce_crossings(
            sub,
            rounds=5,
            optimize_seams=True,
            unwind=True,
            sifting_method="global",
            algo2=False,
            prioritize_internal_seams=True,
            seam_method="legacy",
        )
        if seam_score(sub, crossing, True)[0] != 0:
            raise
        coords = assign_coordinates(
            sub, crossing, method="brandes_koepf_blocks_unsplit"
        )
        seam_used = "legacy"

    paths, _ = subdivision_metrics(graph, sub)
    routes, bounds = torus_routes(paths, sub, crossing, coords)
    geom = crossing_metrics(routes, bounds)
    rm = route_metrics(routes, bounds)
    _, _, bw, bh = bounds
    return {
        "seam_method_used": seam_used,
        "dummy_nodes": sub_stats["dummy_nodes"],
        "geometric_crossings": geom["geometric_crossings"],
        "bends": rm["bends"],
        "x_seam_edges": rm["x_seam_edges"],
        "y_seam_edges": rm["y_seam_edges"],
        "total_edge_length": round(rm["total_edge_length"], 4),
        "fundamental_area": round(bw * bh, 2),
    }


def _make_small_graph(family: str, n: int, density: int, seed: int) -> Graph:
    nodes = list(range(n))
    m = n * density
    if family == "ws_ring":
        attempt = 0
        while True:
            rng = Random(seed * 100 + attempt)
            base = nx.connected_watts_strogatz_graph(n, 2 * density, 0.15, seed=rng)
            edges = [
                (u, v) if (v - u) % n <= (u - v) % n else (v, u)
                for u, v in sorted(base.edges)
            ]
            g = nx.DiGraph(edges)
            if not nx.is_directed_acyclic_graph(g):
                break
            attempt += 1
    elif family == "ws_random":
        attempt = 0
        while True:
            rng = Random(seed * 100 + attempt)
            base = nx.connected_watts_strogatz_graph(n, 2 * density, 0.15, seed=rng)
            edges = [
                (u, v) if rng.randrange(2) else (v, u) for u, v in sorted(base.edges)
            ]
            g = nx.DiGraph(edges)
            if not nx.is_directed_acyclic_graph(g):
                break
            attempt += 1
    elif family == "scc_chain":
        rng = Random(seed)
        blocks = [nodes[i : i + 4] for i in range(0, n, 4)]
        bidx = {u: idx for idx, b in enumerate(blocks) for u in b}
        edges = [(u, b[(i + 1) % len(b)]) for b in blocks for i, u in enumerate(b)]
        edges += [(l[-1], r[0]) for l, r in zip(blocks, blocks[1:])]
        present = set(edges)
        candidates = [
            (u, v)
            for u in nodes
            for v in nodes
            if u != v and (u, v) not in present and bidx[u] <= bidx[v]
        ]
        edges += rng.sample(candidates, m - len(edges))
    else:  # random
        attempt = 0
        while True:
            rng = Random(seed * 100 + attempt)
            edges = [(rng.randrange(v), v) for v in nodes[1:]]
            edges = [(u, v) if rng.randrange(2) else (v, u) for u, v in edges]
            present = set(edges)
            candidates = [
                (u, v) for u in nodes for v in nodes if u != v and (u, v) not in present
            ]
            edges += rng.sample(candidates, m - len(edges))
            g = nx.DiGraph(edges)
            if not nx.is_directed_acyclic_graph(g):
                break
            attempt += 1
    rng_shuf = Random(seed * 37 + hash(family) % 997)
    labels = nodes.copy()
    rng_shuf.shuffle(labels)
    relabeled = [(labels[u], labels[v]) for u, v in edges]
    rng_shuf.shuffle(relabeled)
    return Graph(tuple(nodes), tuple(relabeled))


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
        default=Path("output/paper_layering_supplement_20261209"),
    )
    parser.add_argument("--solve-seconds", type=float, default=10.0)
    parser.add_argument("--case-seconds", type=float, default=180.0)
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

    # Part B1: 5 balance methods on shared Step 1 (L, T, initial_assignment)
    b1_rows: list[dict] = []
    log(f"=== Part B1: 5 balance methods on {len(cases)} graphs ===")
    for idx, case in enumerate(cases, 1):
        graph = Graph(
            tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
        )
        with _trace_solver(args.solve_seconds, local_license=args.local_license):
            search = layering_router.find_minimum_configuration(graph)
        assert search.layer_count is not None and search.torus_count is not None
        assert search.initial_assignment is not None

        for variant in BALANCE_VARIANTS:
            row: dict = {
                "case_id": case["id"],
                "family": case["family"],
                "nodes": case["nodes"],
                "edges": case["edges"],
                "variant": variant,
                "model_layers": search.layer_count,
                "target_wraps": search.torus_count,
            }
            try:
                with time_limit(args.case_seconds):
                    if variant == "no_balance":
                        assignment = search.initial_assignment
                        balance_sec = 0.0
                    else:
                        with _trace_solver(
                            args.solve_seconds, local_license=args.local_license
                        ):
                            t0 = perf_counter()
                            assignment = layering_router.balance_layers(
                                graph,
                                search.torus_count,
                                search.layer_count,
                                method=variant,  # type: ignore[arg-type]
                                initial_assignment=search.initial_assignment,
                            )
                            balance_sec = perf_counter() - t0
                    valid, violations = _check_assignment_valid(
                        graph, assignment, search.layer_count, search.torus_count
                    )
                    row["valid"] = valid
                    row["violations"] = violations
                    row["balance_seconds"] = round(balance_sec, 6)
                    if not valid:
                        row["status"] = "invalid_assignment"
                    else:
                        ranks = assignment.node_to_layer
                        counts = defaultdict(int)
                        for u in graph.nodes:
                            counts[ranks[u]] += 1
                        spans = [
                            ranks[v]
                            - ranks[u]
                            + search.layer_count
                            * (1 if assignment.torus_flags.get((u, v), False) else 0)
                            for u, v in set(graph.edges)
                        ]
                        row.update(
                            status="ok",
                            used_layers=len(counts),
                            max_layer_nodes=max(counts.values(), default=0),
                            span_sum=sum(spans),
                            span_square_sum=sum(s * s for s in spans),
                            max_span=max(spans, default=0),
                        )
                        row.update(_run_downstream(graph, assignment))
            except CaseTimeout:
                row["status"] = "timeout"
            except Exception as exc:
                row["status"] = "error"
                row["detail"] = str(exc)
            b1_rows.append(row)
        log(
            f"[B1 {idx}/{len(cases)}] {case['id']} L={search.layer_count} T={search.torus_count}"
        )

    b1_fields = [
        "case_id",
        "family",
        "nodes",
        "edges",
        "variant",
        "status",
        "valid",
        "violations",
        "model_layers",
        "target_wraps",
        "used_layers",
        "max_layer_nodes",
        "span_sum",
        "span_square_sum",
        "max_span",
        "dummy_nodes",
        "geometric_crossings",
        "bends",
        "x_seam_edges",
        "y_seam_edges",
        "total_edge_length",
        "fundamental_area",
        "balance_seconds",
        "seam_method_used",
        "detail",
    ]
    write_csv(out_dir / "balance_results.csv", b1_rows, b1_fields)

    b1_summary = []
    for variant in BALANCE_VARIANTS:
        items = [r for r in b1_rows if r["variant"] == variant]
        ok = [r for r in items if r["status"] == "ok"]
        b1_summary.append(
            {
                "variant": variant,
                "valid_count": sum(1 for r in items if r.get("valid")),
                "ok_count": len(ok),
                "total": len(items),
                "median_span_sum": _med(ok, "span_sum"),
                "median_span_square_sum": _med(ok, "span_square_sum"),
                "median_max_span": _med(ok, "max_span"),
                "median_dummies": _med(ok, "dummy_nodes"),
                "median_crossings": _med(ok, "geometric_crossings"),
                "median_bends": _med(ok, "bends"),
                "median_area": _med(ok, "fundamental_area"),
                "median_balance_s": _med(ok, "balance_seconds"),
            }
        )
    write_csv(out_dir / "balance_summary.csv", b1_summary, list(b1_summary[0].keys()))

    # Paired comparison vs default diff
    by_case: dict[str, dict[str, dict]] = defaultdict(dict)
    for r in b1_rows:
        by_case[r["case_id"]][r["variant"]] = r
    b1_paired = []
    for variant in BALANCE_VARIANTS:
        if variant == "diff":
            continue
        diffs_cross, diffs_bend, diffs_span, diffs_sq, diffs_dum = [], [], [], [], []
        for cid, m in by_case.items():
            d_row, v_row = m.get("diff"), m.get(variant)
            if (
                d_row
                and v_row
                and d_row.get("status") == "ok"
                and v_row.get("status") == "ok"
            ):
                diffs_cross.append(
                    d_row["geometric_crossings"] - v_row["geometric_crossings"]
                )
                diffs_bend.append(d_row["bends"] - v_row["bends"])
                diffs_span.append(d_row["span_sum"] - v_row["span_sum"])
                diffs_sq.append(d_row["span_square_sum"] - v_row["span_square_sum"])
                diffs_dum.append(d_row["dummy_nodes"] - v_row["dummy_nodes"])
        b1_paired.append(
            {
                "baseline": variant,
                "n_pairs": len(diffs_cross),
                "diff_fewer_crossings": sum(1 for x in diffs_cross if x < 0),
                "median_crossing_diff": round(median(diffs_cross), 2)
                if diffs_cross
                else "",
                "diff_fewer_bends": sum(1 for x in diffs_bend if x < 0),
                "median_bend_diff": round(median(diffs_bend), 2) if diffs_bend else "",
                "median_span_sum_diff": round(median(diffs_span), 2)
                if diffs_span
                else "",
                "median_span_sq_diff": round(median(diffs_sq), 2) if diffs_sq else "",
                "median_dummies_diff": round(median(diffs_dum), 2) if diffs_dum else "",
            }
        )
    write_csv(out_dir / "balance_paired.csv", b1_paired, list(b1_paired[0].keys()))

    # Part B2: L vs T(L) curves on 8 small graphs (n=12, E=2n)
    b2_families = ("ws_ring", "ws_random", "scc_chain", "random")
    b2_seeds = (3001,) if args.smoke else (3001, 3002)
    b2_rows: list[dict] = []
    log("=== Part B2: L=2..12 trade-off curves ===")
    for fam in b2_families:
        for seed in b2_seeds:
            g = _make_small_graph(fam, 12, 2, seed)
            cid = f"{fam}-12-2-{seed}"
            with _trace_solver(args.solve_seconds, local_license=args.local_license):
                search = layering_router.find_minimum_configuration(g)
            fixed_l = min(12, math.ceil(math.sqrt(2 * 12)))
            for L in range(2, 13):
                with _trace_solver(
                    args.solve_seconds, local_license=args.local_license
                ):
                    solved = minimize_wraps.solve_fixed_layers(
                        list(g.nodes), list(set(g.edges)), L
                    )
                    if solved.torus_count is None:
                        b2_rows.append(
                            {
                                "case_id": cid,
                                "family": fam,
                                "seed": seed,
                                "layer_count": L,
                                "status": "infeasible",
                                "is_binary_search": L == search.layer_count,
                                "is_fixed_layers": L == fixed_l,
                            }
                        )
                        continue
                    balanced = layering_router.balance_layers(
                        g,
                        solved.torus_count,
                        L,
                        method="diff",
                        initial_assignment=solved.assignment,
                    )
                ds = _run_downstream(g, balanced)
                b2_rows.append(
                    {
                        "case_id": cid,
                        "family": fam,
                        "seed": seed,
                        "layer_count": L,
                        "status": "ok",
                        "min_wraps": solved.torus_count,
                        "is_binary_search": L == search.layer_count,
                        "is_fixed_layers": L == fixed_l,
                        **ds,
                    }
                )
            log(
                f"[B2] {cid} search_L={search.layer_count} (T={search.torus_count}) fixed_L={fixed_l}"
            )

    b2_fields = [
        "case_id",
        "family",
        "seed",
        "layer_count",
        "status",
        "min_wraps",
        "is_binary_search",
        "is_fixed_layers",
        "dummy_nodes",
        "geometric_crossings",
        "bends",
        "x_seam_edges",
        "y_seam_edges",
        "total_edge_length",
        "fundamental_area",
        "seam_method_used",
    ]
    write_csv(out_dir / "layer_curve_results.csv", b2_rows, b2_fields)

    settings = {
        "python": platform.python_version(),
        "gurobi": ".".join(map(str, gurobi.version())),
        "solve_seconds": args.solve_seconds,
        "case_seconds": args.case_seconds,
        "smoke": args.smoke,
        "command": " ".join(sys.argv),
    }
    (out_dir / "settings.json").write_text(
        json.dumps(settings, indent=2), encoding="utf-8"
    )
    (out_dir / "run.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

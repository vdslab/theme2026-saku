"""Sequential scaling supplement: A1 (retry n=100 WLS errors) & A2 (sparse ring up to n=500)."""

from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import ExitStack
import csv
import json
from pathlib import Path
import platform
from random import Random
from statistics import median
import sys
from time import perf_counter
from unittest.mock import patch

from gurobipy import GurobiError, gurobi
import networkx as nx

from paper_supplement_common import (
    CaseTimeout,
    optimize_with_retry,
    peak_rss_mib,
    time_limit,
    write_csv,
)
from torus_layout import pipeline
from torus_layout.crossing import api as crossing_api
from torus_layout.layering import minimize_wraps, router as layering_router
from torus_layout.layering.balance import diff as diff_balance
from torus_layout.models import Graph, PipelineConfig
from torus_study.framework import graphviz
from torus_study.stages import subdivision_metrics

RETRY_IDS = {
    "random-100-2-4002",
    "dag-100-2-4002",
    "ws_ring-100-2-4003",
    "scc_chain-100-2-4003",
}

RESULT_FIELDS = [
    "case_id",
    "family",
    "rewire_p",
    "nodes",
    "density",
    "edges",
    "seed",
    "torus_status",
    "stop_stage",
    "seam_method_used",
    "model_layers",
    "used_layers",
    "dummy_nodes",
    "segments",
    "max_layer_width",
    "search_seconds",
    "balance_seconds",
    "subdivision_seconds",
    "sifting_seconds",
    "seam_dp_seconds",
    "coordinate_seconds",
    "total_torus_seconds",
    "peak_rss_mib",
    "dot_status",
    "dot_seconds",
    "radial_status",
    "radial_seconds",
    "detail",
    "dot_detail",
    "radial_detail",
]


def _has_directed_cycle(nodes: list[int], edges: list[tuple[int, int]]) -> bool:
    g = nx.DiGraph()
    g.add_nodes_from(nodes)
    g.add_edges_from(edges)
    return not nx.is_directed_acyclic_graph(g)


def _shuffle_graph(
    nodes: list[int], edges: list[tuple[int, int]], rng: Random
) -> Graph:
    labels = nodes.copy()
    rng.shuffle(labels)
    relabeled = [(labels[u], labels[v]) for u, v in edges]
    rng.shuffle(relabeled)
    return Graph(tuple(nodes), tuple(relabeled))


def _make_ws_ring(n: int, k: int, p: float, seed: int) -> Graph:
    nodes = list(range(n))
    attempt = 0
    while True:
        rng = Random(seed * 100 + attempt)
        base = nx.connected_watts_strogatz_graph(n, k, p, seed=rng)
        edges = [
            (u, v) if (v - u) % n <= (u - v) % n else (v, u)
            for u, v in sorted(base.edges)
        ]
        if _has_directed_cycle(nodes, edges):
            break
        attempt += 1
    return _shuffle_graph(nodes, edges, Random(seed * 37 + int(p * 1000) + 17))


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


def measure_case(
    case: dict,
    solve_seconds: float,
    case_seconds: float,
    dot_exec: str,
    *,
    local_license: bool,
) -> dict:
    graph = Graph(
        tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
    )
    row: dict = {
        "case_id": case["id"],
        "family": case["family"],
        "rewire_p": case.get("rewire_p", ""),
        "nodes": case["nodes"],
        "density": case["density"],
        "edges": case["edges"],
        "seed": case["seed"],
    }

    current_stage = "search"
    seam_dp_total = 0.0

    orig_search = layering_router.find_minimum_configuration
    orig_balance = layering_router.balance_layers
    orig_sub = pipeline.insert_dummy_nodes
    orig_cross = pipeline.reduce_crossings
    orig_seam = crossing_api._process_boundaries
    orig_coord = pipeline.assign_coordinates

    def wrap_search(*args, **kwargs):
        nonlocal current_stage
        current_stage = "search"
        return orig_search(*args, **kwargs)

    def wrap_balance(*args, **kwargs):
        nonlocal current_stage
        current_stage = "balance"
        return orig_balance(*args, **kwargs)

    def wrap_sub(*args, **kwargs):
        nonlocal current_stage
        current_stage = "subdivision"
        return orig_sub(*args, **kwargs)

    def wrap_cross(*args, **kwargs):
        nonlocal current_stage
        current_stage = "sifting"
        return orig_cross(*args, **kwargs)

    def wrap_seam(*args, **kwargs):
        nonlocal current_stage, seam_dp_total
        current_stage = "seam_dp"
        t0 = perf_counter()
        res = orig_seam(*args, **kwargs)
        seam_dp_total += perf_counter() - t0
        return res

    def wrap_coord(*args, **kwargs):
        nonlocal current_stage
        current_stage = "coordinates"
        return orig_coord(*args, **kwargs)

    started = perf_counter()
    try:
        with ExitStack() as stack:
            stack.enter_context(time_limit(case_seconds))
            stack.enter_context(
                _trace_solver(solve_seconds, local_license=local_license)
            )
            stack.enter_context(
                patch.object(layering_router, "find_minimum_configuration", wrap_search)
            )
            stack.enter_context(
                patch.object(layering_router, "balance_layers", wrap_balance)
            )
            stack.enter_context(patch.object(pipeline, "insert_dummy_nodes", wrap_sub))
            stack.enter_context(patch.object(pipeline, "reduce_crossings", wrap_cross))
            stack.enter_context(
                patch.object(crossing_api, "_process_boundaries", wrap_seam)
            )
            stack.enter_context(
                patch.object(pipeline, "assign_coordinates", wrap_coord)
            )
            result = pipeline.run_pipeline(graph, PipelineConfig())
        wall = perf_counter() - started
        if result is None:
            row.update(
                torus_status="no_solution",
                stop_stage=current_stage,
                total_torus_seconds=round(wall, 6),
            )
        else:
            _, sub_stats = subdivision_metrics(graph, result.subdivided)
            sifting_sec = max(0.0, result.crossing_time - seam_dp_total)
            row.update(
                torus_status="ok",
                stop_stage="completed",
                seam_method_used=result.seam_method_used,
                model_layers=result.search.layer_count,
                used_layers=len(
                    {result.assignment.node_to_layer[u] for u in graph.nodes}
                ),
                dummy_nodes=sub_stats["dummy_nodes"],
                segments=len(result.subdivided.graph.edges),
                max_layer_width=max(
                    len(nodes) for nodes in result.subdivided.layers.values()
                ),
                search_seconds=round(result.search.runtime, 6),
                balance_seconds=round(max(0.0, result.balance_time), 6),
                subdivision_seconds=round(result.subdivision_time, 6),
                sifting_seconds=round(sifting_sec, 6),
                seam_dp_seconds=round(seam_dp_total, 6),
                coordinate_seconds=round(result.coordinate_time, 6),
                total_torus_seconds=round(wall, 6),
            )
    except CaseTimeout:
        row.update(
            torus_status="timeout",
            stop_stage=current_stage,
            total_torus_seconds=round(perf_counter() - started, 6),
        )
    except GurobiError as exc:
        row.update(
            torus_status="solver_error",
            stop_stage=current_stage,
            detail=str(exc),
            total_torus_seconds=round(perf_counter() - started, 6),
        )
    except Exception as exc:
        row.update(
            torus_status="error",
            stop_stage=current_stage,
            detail=str(exc),
            total_torus_seconds=round(perf_counter() - started, 6),
        )

    row["peak_rss_mib"] = round(peak_rss_mib(), 2)

    try:
        dot_m, _ = graphviz(graph, dot_exec, 60.0, engine="dot", measure_geometry=False)
        row.update(dot_status="ok", dot_seconds=round(dot_m["layout_seconds"], 6))
    except Exception as exc:
        row.update(dot_status="error", dot_detail=str(exc))

    try:
        with time_limit(case_seconds):
            t0 = perf_counter()
            from layout_common.cycle_removal import remove_cycles
            from layout_common.hierarchy import insert_dummy_nodes as rad_sub
            from radial_layout import (
                coordinate_assignment as rad_coord,
                crossing_reduction as rad_cross,
            )
            from radial_layout.layer_assignment import assign_layers as rad_assign

            acyclic = remove_cycles(graph.nodes, graph.edges)
            layout_edges = tuple(dict.fromkeys(acyclic.edges))
            ranks = rad_assign(acyclic.nodes, layout_edges)
            proper = rad_sub(acyclic.nodes, layout_edges, ranks)
            emb = rad_cross.reduce_crossings(proper.layers, proper.edges)
            rad_coord.assign_coordinates(emb)
            row.update(radial_status="ok", radial_seconds=round(perf_counter() - t0, 6))
    except CaseTimeout:
        row.update(radial_status="timeout")
    except Exception as exc:
        row.update(radial_status="error", radial_detail=str(exc))

    return row


def _med(items: list[dict], key: str) -> float | str:
    vals = [float(r[key]) for r in items if r.get(key) not in ("", None)]
    return round(median(vals), 4) if vals else ""


def summarize_merged(rows: list[dict]) -> list[dict]:
    groups = defaultdict(list)
    for r in rows:
        groups[(int(r["density"]), int(r["nodes"]))].append(r)
    out = []
    for (density, nodes), items in sorted(groups.items()):
        ok = [r for r in items if r["torus_status"] == "ok"]
        dot_ok = [r for r in items if r["dot_status"] == "ok"]
        rad_ok = [r for r in items if r["radial_status"] == "ok"]
        out.append(
            {
                "density": density,
                "nodes": nodes,
                "total": len(items),
                "torus_ok": len(ok),
                "dot_ok": len(dot_ok),
                "radial_ok": len(rad_ok),
                "median_dummies": _med(ok, "dummy_nodes"),
                "median_search_s": _med(ok, "search_seconds"),
                "median_balance_s": _med(ok, "balance_seconds"),
                "median_subdiv_s": _med(ok, "subdivision_seconds"),
                "median_sifting_s": _med(ok, "sifting_seconds"),
                "median_seam_dp_s": _med(ok, "seam_dp_seconds"),
                "median_coord_s": _med(ok, "coordinate_seconds"),
                "median_torus_s": _med(ok, "total_torus_seconds"),
                "median_dot_s": _med(dot_ok, "dot_seconds"),
                "median_radial_s": _med(rad_ok, "radial_seconds"),
                "max_rss_mib": max(float(r["peak_rss_mib"]) for r in items),
            }
        )
    return out


def summarize_sparse_large(rows: list[dict]) -> list[dict]:
    groups = defaultdict(list)
    for r in rows:
        groups[(float(r["rewire_p"]), int(r["nodes"]))].append(r)
    out = []
    for (p, nodes), items in sorted(groups.items()):
        ok = [r for r in items if r["torus_status"] == "ok"]
        dot_ok = [r for r in items if r["dot_status"] == "ok"]
        rad_ok = [r for r in items if r["radial_status"] == "ok"]
        out.append(
            {
                "rewire_p": p,
                "nodes": nodes,
                "total": len(items),
                "torus_ok": len(ok),
                "dot_ok": len(dot_ok),
                "radial_ok": len(rad_ok),
                "median_layers": _med(ok, "model_layers"),
                "median_dummies": _med(ok, "dummy_nodes"),
                "median_search_s": _med(ok, "search_seconds"),
                "median_balance_s": _med(ok, "balance_seconds"),
                "median_sifting_s": _med(ok, "sifting_seconds"),
                "median_seam_dp_s": _med(ok, "seam_dp_seconds"),
                "median_coord_s": _med(ok, "coordinate_seconds"),
                "median_torus_s": _med(ok, "total_torus_seconds"),
                "median_dot_s": _med(dot_ok, "dot_seconds"),
                "median_radial_s": _med(rad_ok, "radial_seconds"),
                "max_rss_mib": max(float(r["peak_rss_mib"]) for r in items),
            }
        )
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-dir",
        type=Path,
        default=Path("output/paper_runtime_scaling_20261208"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("output/paper_scaling_supplement_20261209"),
    )
    parser.add_argument("--solve-seconds", type=float, default=30.0)
    parser.add_argument("--case-seconds", type=float, default=300.0)
    parser.add_argument("--dot", default="dot")
    parser.add_argument("--local-license", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()

    out_dir = args.output
    out_dir.mkdir(parents=True, exist_ok=True)
    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg, flush=True)
        log_lines.append(msg)

    # Part A1: retry n=100 WLS error cases
    base_inputs = []
    with (args.base_dir / "inputs.jsonl").open(encoding="utf-8") as f:
        for line in f:
            c = json.loads(line)
            if c["id"] in RETRY_IDS:
                base_inputs.append(c)

    if args.smoke:
        base_inputs = base_inputs[:1]

    retry_rows: list[dict] = []
    log(f"=== Part A1: retrying {len(base_inputs)} n=100 WLS error cases ===")
    for i, case in enumerate(base_inputs, 1):
        row = measure_case(
            case,
            solve_seconds=10.0,
            case_seconds=180.0,
            dot_exec=args.dot,
            local_license=args.local_license,
        )
        retry_rows.append(row)
        log(
            f"[A1 {i}/{len(base_inputs)}] {case['id']}: "
            f"status={row['torus_status']} ({row.get('total_torus_seconds')}s)"
        )

    write_csv(out_dir / "results_retry.csv", retry_rows, RESULT_FIELDS)

    # Merge with base results
    base_rows: list[dict] = []
    with (args.base_dir / "results.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            base_rows.append(r)
    retry_map = {r["case_id"]: r for r in retry_rows}
    merged_rows = [retry_map.get(r["case_id"], r) for r in base_rows]
    merged_fields = [f for f in RESULT_FIELDS if f != "rewire_p"]
    write_csv(out_dir / "merged_results.csv", merged_rows, merged_fields)
    merged_summary = summarize_merged(merged_rows)
    write_csv(
        out_dir / "merged_summary.csv",
        merged_summary,
        list(merged_summary[0].keys()),
    )

    # Part A2: sparse ring-oriented WS up to n=500
    if args.smoke:
        specs = [(0.0, (50, 100), (5001,)), (0.15, (50,), (5001,))]
    else:
        specs = [
            (0.0, (100, 150, 200, 350, 500), (5001, 5002)),
            (0.05, (100, 150, 200, 350, 500), (5001, 5002)),
            (0.15, (100, 150, 200), (5001, 5002)),
        ]

    sparse_cases: list[dict] = []
    sparse_rows: list[dict] = []
    log("=== Part A2: sparse ring-oriented WS up to n=500 (limit 300s/case) ===")
    for p, sizes, seeds in specs:
        for n in sizes:
            size_rows: list[dict] = []
            for seed in seeds:
                g = _make_ws_ring(n, 4, p, seed)
                case = {
                    "id": f"ws_ring_p{int(round(p * 100)):03d}-{n}-2-{seed}",
                    "family": f"ws_ring_p{int(round(p * 100)):03d}",
                    "rewire_p": p,
                    "nodes": n,
                    "density": 2,
                    "edges": len(g.edges),
                    "seed": seed,
                    "graph": {
                        "nodes": list(g.nodes),
                        "edges": [list(e) for e in g.edges],
                    },
                }
                sparse_cases.append(case)
                row = measure_case(
                    case,
                    solve_seconds=args.solve_seconds,
                    case_seconds=args.case_seconds,
                    dot_exec=args.dot,
                    local_license=args.local_license,
                )
                sparse_rows.append(row)
                size_rows.append(row)
                log(
                    f"[A2 p={p} n={n} seed={seed}] status={row['torus_status']} "
                    f"stage={row['stop_stage']} dummies={row.get('dummy_nodes', '')} "
                    f"T={row.get('total_torus_seconds')}s dot={row.get('dot_seconds')}s"
                )
            if all(r["torus_status"] == "timeout" for r in size_rows):
                log(f"Early stop for p={p} at n={n}: all seeds timed out.")
                break

    with (out_dir / "inputs.jsonl").open("w", encoding="utf-8") as f:
        for c in [*base_inputs, *sparse_cases]:
            f.write(json.dumps(c) + "\n")

    write_csv(out_dir / "sparse_large_results.csv", sparse_rows, RESULT_FIELDS)
    sparse_summary = summarize_sparse_large(sparse_rows)
    write_csv(
        out_dir / "sparse_large_summary.csv",
        sparse_summary,
        list(sparse_summary[0].keys()),
    )

    settings = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "gurobi": ".".join(map(str, gurobi.version())),
        "solve_seconds": args.solve_seconds,
        "case_seconds": args.case_seconds,
        "local_license": args.local_license,
        "smoke": args.smoke,
        "command": " ".join(sys.argv),
    }
    (out_dir / "settings.json").write_text(
        json.dumps(settings, indent=2), encoding="utf-8"
    )
    (out_dir / "run.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

"""Unified synthetic benchmark comparing torus, cylinder, dot, and radial layouts."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack, contextmanager
import csv
from dataclasses import replace
import json
from pathlib import Path
import platform
from random import Random
import signal
from statistics import median
import sys
from time import perf_counter
from typing import cast
from unittest.mock import patch

from gurobipy import GRB, GurobiError, gurobi
from matplotlib import pyplot as plt
import networkx as nx

from plot_framework_examples import draw
from torus_layout import pipeline
from torus_layout.crossing import count_crossings, global_sifting
from torus_layout.drawing import DrawingOptions
from torus_layout.layering import minimize_wraps
from torus_layout.layering.balance import diff as diff_balance
from torus_layout.models import Graph, PipelineConfig, PipelineResult
from torus_study.drawing import show_panel, torus_panel
from torus_study.framework import graphviz, radial_baseline
from torus_study.geometry import crossing_metrics, torus_routes
from torus_study.stages import assignment_metrics, subdivision_metrics

MAIN_FAMILIES = ("ws_ring", "ws_random", "scc_chain", "random", "dag")
CYCLE_FAMILIES = ("cycle_ring", "cycle_random")
METHODS = ("torus", "cylinder", "dot", "radial")
DEFAULT_CONFIG = PipelineConfig(sifting_method="global")
CYLINDER_CONFIG = replace(DEFAULT_CONFIG, unwind_levels=False, optimize_seams=False)

FAMILY_LABELS = {
    "ws_ring": "Ring-oriented WS",
    "ws_random": "Random-oriented WS",
    "scc_chain": "SCC chain",
    "random": "General random",
    "dag": "DAG (control)",
    "cycle_ring": "Fixed cycle + ring",
    "cycle_random": "Fixed cycle + random",
}
METHOD_LABELS = {
    "torus": "Torus (proposed)",
    "cylinder": "Cylinder",
    "dot": "Graphviz dot",
    "radial": "Radial",
}


class CaseTimeout(Exception):
    pass


@contextmanager
def time_limit(seconds: float):
    def _handle(*_):
        raise CaseTimeout()

    previous = signal.signal(signal.SIGALRM, _handle)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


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


def _make_ws_skeleton(
    n: int, density: int, seed: int, rewiring: float = 0.15
) -> list[tuple[int, int]]:
    attempt = 0
    while True:
        rng = Random(seed * 100 + attempt)
        base = nx.connected_watts_strogatz_graph(n, 2 * density, rewiring, seed=rng)
        ring_edges = [
            (u, v) if (v - u) % n <= (u - v) % n else (v, u)
            for u, v in sorted(base.edges)
        ]
        if _has_directed_cycle(list(range(n)), ring_edges):
            return sorted(base.edges)
        attempt += 1


def _orient_ws_random(
    n: int, undirected_edges: list[tuple[int, int]], seed: int
) -> list[tuple[int, int]]:
    attempt = 0
    nodes = list(range(n))
    while True:
        rng = Random(seed * 1000 + 17 + attempt)
        edges = [(u, v) if rng.randrange(2) else (v, u) for u, v in undirected_edges]
        if _has_directed_cycle(nodes, edges):
            return edges
        attempt += 1


def _make_scc_chain(n: int, density: int, seed: int) -> list[tuple[int, int]]:
    rng = Random(seed)
    nodes = list(range(n))
    m = n * density
    block_size = 5
    blocks = [nodes[i : i + block_size] for i in range(0, n, block_size)]
    block_idx = {u: idx for idx, block in enumerate(blocks) for u in block}
    edges = [
        (u, block[(i + 1) % len(block)])
        for block in blocks
        for i, u in enumerate(block)
    ]
    edges += [(left[-1], right[0]) for left, right in zip(blocks, blocks[1:])]
    present = set(edges)
    candidates = [
        (u, v)
        for u in nodes
        for v in nodes
        if u != v and (u, v) not in present and block_idx[u] <= block_idx[v]
    ]
    edges += rng.sample(candidates, m - len(edges))
    return edges


def _make_random_cyclic(n: int, density: int, seed: int) -> list[tuple[int, int]]:
    nodes = list(range(n))
    m = n * density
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
        if _has_directed_cycle(nodes, edges):
            return edges
        attempt += 1


def _make_dag(n: int, density: int, seed: int) -> list[tuple[int, int]]:
    rng = Random(seed)
    nodes = list(range(n))
    m = n * density
    edges = [(rng.randrange(v), v) for v in nodes[1:]]
    present = set(edges)
    candidates = [
        (u, v) for u in nodes for v in nodes if u < v and (u, v) not in present
    ]
    edges += rng.sample(candidates, m - len(edges))
    return edges


def _make_cycle_control_skeleton(
    n: int, density: int, seed: int, rewiring: float = 0.15
) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    rng = Random(seed)
    cycle = [(i, (i + 1) % n) for i in range(n)]
    undirected = {tuple(sorted(e)) for e in cycle}
    chords: list[tuple[int, int]] = []
    for step in range(2, density + 1):
        for i in range(n):
            u, v = i, (i + step) % n
            pair = (min(u, v), max(u, v))
            if pair in undirected:
                continue
            if rng.random() < rewiring:
                all_nodes = list(range(n))
                while True:
                    a, b = rng.sample(all_nodes, 2)
                    cand = (min(a, b), max(a, b))
                    if cand not in undirected:
                        pair = cand
                        break
            undirected.add(pair)
            chords.append(pair)
    return cycle, chords


def generate_cases(smoke: bool) -> list[dict]:
    cases: list[dict] = []
    sizes = (20,) if smoke else (20, 50)
    densities = (2,) if smoke else (2, 4)
    main_seeds = (1001,) if smoke else (1001, 1002, 1003, 1004, 1005)
    cycle_seeds = (2001,) if smoke else (2001, 2002, 2003, 2004)

    for n in sizes:
        for density in densities:
            for seed in main_seeds:
                skeleton = _make_ws_skeleton(n, density, seed)
                ws_ring_edges = [
                    (u, v) if (v - u) % n <= (u - v) % n else (v, u)
                    for u, v in skeleton
                ]
                ws_random_edges = _orient_ws_random(n, skeleton, seed)
                specs = (
                    ("ws_ring", ws_ring_edges, f"ws-{n}-{density}-{seed}"),
                    ("ws_random", ws_random_edges, f"ws-{n}-{density}-{seed}"),
                    (
                        "scc_chain",
                        _make_scc_chain(n, density, seed),
                        f"scc-{n}-{density}-{seed}",
                    ),
                    (
                        "random",
                        _make_random_cyclic(n, density, seed),
                        f"rnd-{n}-{density}-{seed}",
                    ),
                    ("dag", _make_dag(n, density, seed), f"dag-{n}-{density}-{seed}"),
                )
                for family, raw_edges, skel_id in specs:
                    graph = _shuffle_graph(
                        list(range(n)),
                        raw_edges,
                        Random(seed * 31 + hash(family) % 997),
                    )
                    cases.append(
                        _case_record(
                            f"{family}-{n}-{density}-{seed}",
                            "main",
                            family,
                            n,
                            density,
                            seed,
                            skel_id,
                            graph,
                        )
                    )

            for seed in cycle_seeds:
                cycle, chords = _make_cycle_control_skeleton(n, density, seed)
                ring_chords = [
                    (u, v) if (v - u) % n <= (u - v) % n else (v, u) for u, v in chords
                ]
                rand_rng = Random(seed * 41 + 7)
                rand_chords = [
                    (u, v) if rand_rng.randrange(2) else (v, u) for u, v in chords
                ]
                for family, raw_edges in (
                    ("cycle_ring", cycle + ring_chords),
                    ("cycle_random", cycle + rand_chords),
                ):
                    graph = _shuffle_graph(
                        list(range(n)),
                        raw_edges,
                        Random(seed * 53 + hash(family) % 997),
                    )
                    cases.append(
                        _case_record(
                            f"{family}-{n}-{density}-{seed}",
                            "cycle_control",
                            family,
                            n,
                            density,
                            seed,
                            f"cyc-{n}-{density}-{seed}",
                            graph,
                        )
                    )
    return cases


def _case_record(
    case_id: str,
    cohort: str,
    family: str,
    n: int,
    density: int,
    seed: int,
    skeleton_id: str,
    graph: Graph,
) -> dict:
    g = nx.DiGraph()
    g.add_nodes_from(graph.nodes)
    g.add_edges_from(graph.edges)
    sccs = list(nx.strongly_connected_components(g))
    return {
        "id": case_id,
        "cohort": cohort,
        "family": family,
        "nodes": n,
        "density": density,
        "edges": len(graph.edges),
        "seed": seed,
        "skeleton_id": skeleton_id,
        "scc_count": len(sccs),
        "largest_scc": max(map(len, sccs)),
        "graph": {"nodes": list(graph.nodes), "edges": [list(e) for e in graph.edges]},
    }


def _graph_from(case: dict) -> Graph:
    return Graph(
        tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
    )


@contextmanager
def _trace_solver(solve_seconds: float, trace: list[dict], *, local_license: bool):
    from torus_layout.layering.lib import solver as solver_lib

    def tracked_optimize(model):
        model.Params.TimeLimit = solve_seconds
        model.Params.Threads = 1
        model.Params.Seed = 0
        model.Params.MIPGap = 0
        try:
            model.optimize()
        except GurobiError as error:
            trace.append({"model": model.ModelName, "error": str(error)})
            raise
        entry = {
            "model": model.ModelName,
            "status": model.Status,
            "sol_count": model.SolCount,
            "runtime": model.Runtime,
        }
        if model.SolCount > 0:
            entry["objective"] = model.ObjVal
        try:
            entry["bound"] = model.ObjBound
        except GurobiError:
            pass
        trace.append(entry)

    with ExitStack() as stack:
        if local_license:
            stack.enter_context(solver_lib.use_local_license(True))
        stack.enter_context(patch.object(minimize_wraps, "optimize", tracked_optimize))
        stack.enter_context(patch.object(diff_balance, "optimize", tracked_optimize))
        yield


def _check_optimality(
    trace: list[dict], layer_count: int | None, torus_count: int | None, node_count: int
) -> tuple[bool, bool]:
    search_calls = [e for e in trace if e.get("model") == "Torus_Minimize_Torus_Edges"]
    balance_calls = [e for e in trace if e.get("model") == "Torus_Balance_Diff"]
    if (
        not search_calls
        or not balance_calls
        or layer_count is None
        or torus_count is None
    ):
        return False, False
    first = search_calls[0]
    first_ok = first.get("status") == GRB.OPTIMAL or (
        first.get("objective") == torus_count
        and first.get("bound", -1) > torus_count - 1 + 1e-6
    )
    # Note: trace does not store candidate L directly, so check step 2 and status
    step1_ok = first_ok and all(
        c.get("status") in (GRB.OPTIMAL, GRB.INFEASIBLE) or c.get("sol_count", 0) > 0
        for c in search_calls
    )
    last_bal = balance_calls[-1]
    step2_ok = last_bal.get("status") == GRB.OPTIMAL or (
        last_bal.get("objective") is not None
        and last_bal.get("bound") is not None
        and last_bal["bound"] > round(last_bal["objective"]) - 1 + 1e-6
    )
    return step1_ok, step2_ok


def _base_metrics(case: dict, method: str) -> dict:
    return {
        "case_id": case["id"],
        "cohort": case["cohort"],
        "family": case["family"],
        "nodes": case["nodes"],
        "density": case["density"],
        "edges": case["edges"],
        "seed": case["seed"],
        "skeleton_id": case["skeleton_id"],
        "largest_scc": case["largest_scc"],
        "method": method,
    }


def _run_periodic(
    case: dict,
    graph: Graph,
    solve_seconds: float,
    case_seconds: float,
    *,
    local_license: bool,
) -> tuple[dict, dict, object | None]:
    trace: list[dict] = []
    timings: dict[str, float] = {}
    torus_row = _base_metrics(case, "torus")
    cyl_row = _base_metrics(case, "cylinder")
    torus_layout_obj = None

    # Step 1 & 2: shared layering
    started = perf_counter()
    try:
        with ExitStack() as stack:
            stack.enter_context(time_limit(case_seconds))
            stack.enter_context(
                _trace_solver(solve_seconds, trace, local_license=local_license)
            )
            t0 = perf_counter()
            assigned = pipeline.assign_layers(graph, DEFAULT_CONFIG.balance_method)
            layering_wall = perf_counter() - t0
    except CaseTimeout:
        for row in (torus_row, cyl_row):
            row.update(status="layering_timeout", wall_seconds=perf_counter() - started)
        return torus_row, cyl_row, None
    except GurobiError as exc:
        for row in (torus_row, cyl_row):
            row.update(
                status="solver_error",
                detail=str(exc),
                wall_seconds=perf_counter() - started,
            )
        return torus_row, cyl_row, None

    if assigned is None:
        for row in (torus_row, cyl_row):
            row.update(status="no_assignment", wall_seconds=perf_counter() - started)
        return torus_row, cyl_row, None

    search, assignment = assigned
    step1_opt, step2_opt = _check_optimality(
        trace, search.layer_count, search.torus_count, len(graph.nodes)
    )
    assign_stats = assignment_metrics(
        graph, assignment, search.layer_count, search.torus_count
    )
    if assign_stats["assignment_violations"]:
        for row in (torus_row, cyl_row):
            row.update(
                status="invalid_assignment", wall_seconds=perf_counter() - started
            )
        return torus_row, cyl_row, None

    sub_t0 = perf_counter()
    subdivided = pipeline.insert_dummy_nodes(graph, assignment)
    sub_wall = perf_counter() - sub_t0
    paths, sub_stats = subdivision_metrics(graph, subdivided)
    if sub_stats["unit_span_violations"]:
        for row in (torus_row, cyl_row):
            row.update(
                status="invalid_subdivision", wall_seconds=perf_counter() - started
            )
        return torus_row, cyl_row, None

    shared_meta = {
        "search_seconds": search.runtime,
        "balance_seconds": max(0.0, layering_wall - search.runtime),
        "subdivision_seconds": sub_wall,
        "step1_optimal": step1_opt,
        "step2_optimal": step2_opt,
        "solver_optimal": step1_opt and step2_opt,
        "model_layers": search.layer_count,
        "used_layers": len({assignment.node_to_layer[u] for u in graph.nodes}),
        "dummy_nodes": sub_stats["dummy_nodes"],
    }

    score_fn = global_sifting._strip_score

    def _fixed_winding(order, winding, pair, segments, _variable, **options):
        return score_fn(order, winding, pair, segments, set(), **options)

    for method, row, cfg in (
        ("torus", torus_row, DEFAULT_CONFIG),
        ("cylinder", cyl_row, CYLINDER_CONFIG),
    ):
        row.update(shared_meta)
        m_start = perf_counter()
        try:
            with ExitStack() as stack:
                stack.enter_context(time_limit(case_seconds))
                stack.enter_context(
                    patch.object(pipeline, "assign_layers", return_value=assigned)
                )
                stack.enter_context(
                    patch.object(
                        pipeline, "insert_dummy_nodes", return_value=subdivided
                    )
                )
                if method == "cylinder":
                    stack.enter_context(
                        patch.object(global_sifting, "_strip_score", _fixed_winding)
                    )
                result = cast(PipelineResult, pipeline.run_pipeline(graph, cfg))
            routes, bounds = torus_routes(
                paths, result.subdivided, result.crossing, result.coordinates
            )
            reverse_edges = sum(
                any(b[0] <= a[0] for a, b in zip(route.points, route.points[1:]))
                for route in routes
            )
            if reverse_edges != 0:
                raise ValueError(f"reverse direction edge found: {reverse_edges}")
            if method == "cylinder" and any(route.y_wraps for route in routes):
                raise ValueError("cylinder layout produced vertical wraps")
            geom = crossing_metrics(routes, bounds)
            _, _, bw, bh = bounds
            diag = (bw**2 + bh**2) ** 0.5
            from torus_study.geometry import route_metrics

            rm = route_metrics(routes, bounds)
            row.update(
                status="ok",
                seam_method_used=result.seam_method_used,
                geometric_crossings=geom["geometric_crossings"],
                crossing_edge_pairs=geom["crossing_edge_pairs"],
                overlapping_edge_pairs=geom["overlapping_edge_pairs"],
                embedding_crossings=count_crossings(result.subdivided, result.crossing),
                reverse_direction_edges=0,
                reverse_direction_fraction=0.0,
                bends=rm["bends"],
                total_edge_length=rm["total_edge_length"],
                length_per_frame_diagonal=rm["total_edge_length"] / diag
                if diag > 0
                else None,
                mean_length_per_frame_diagonal=(
                    rm["total_edge_length"] / diag / len(graph.edges)
                )
                if diag > 0
                else None,
                x_seam_edges=rm["x_seam_edges"],
                x_seam_fraction=rm["x_seam_edges"] / len(graph.edges),
                y_seam_edges=rm["y_seam_edges"],
                y_seam_fraction=rm["y_seam_edges"] / len(graph.edges),
                y_seam_events=rm["y_seam_events"],
                fundamental_area=bw * bh,
                crossing_seconds=result.crossing_time,
                coordinate_seconds=result.coordinate_time,
                layout_seconds=layering_wall
                + sub_wall
                + result.crossing_time
                + result.coordinate_time,
                wall_seconds=perf_counter() - m_start,
            )
            if method == "torus":
                torus_layout_obj = result
        except CaseTimeout:
            row.update(status="layout_timeout", wall_seconds=perf_counter() - m_start)
        except Exception as exc:
            row.update(
                status="layout_error",
                detail=str(exc),
                wall_seconds=perf_counter() - m_start,
            )
    return torus_row, cyl_row, torus_layout_obj


def _run_dot(case: dict, graph: Graph, executable: str, timeout: float) -> dict:
    row = _base_metrics(case, "dot")
    try:
        metrics, (routes, _) = graphviz(graph, executable, timeout, engine="dot")
        xs = {round(route.points[0][0], 3) for route in routes} | {
            round(route.points[-1][0], 3) for route in routes
        }
        row.update(
            status="ok",
            geometric_crossings=metrics["geometric_crossings"],
            crossing_edge_pairs=metrics["crossing_edge_pairs"],
            overlapping_edge_pairs=metrics["overlapping_edge_pairs"],
            reverse_direction_edges=metrics["reverse_direction_edges"],
            reverse_direction_fraction=metrics["reverse_direction_edges"]
            / len(graph.edges),
            bends=metrics["bends"],
            total_edge_length=metrics["total_edge_length"],
            length_per_frame_diagonal=metrics.get("length_per_frame_diagonal"),
            mean_length_per_frame_diagonal=(
                metrics["length_per_frame_diagonal"] / len(graph.edges)
            )
            if metrics.get("length_per_frame_diagonal")
            else None,
            used_layers=len(xs),
            x_seam_edges=0,
            x_seam_fraction=0.0,
            y_seam_edges=0,
            y_seam_fraction=0.0,
            y_seam_events=0,
            layout_seconds=metrics["layout_seconds"],
        )
    except Exception as exc:
        row.update(status="layout_error", detail=str(exc))
    return row


def _run_radial(case: dict, graph: Graph, case_seconds: float) -> dict:
    row = _base_metrics(case, "radial")
    try:
        with time_limit(case_seconds):
            metrics, _ = radial_baseline(graph)
        row.update(
            status="ok",
            geometric_crossings=metrics["geometric_crossings"],
            crossing_edge_pairs=metrics["crossing_edge_pairs"],
            overlapping_edge_pairs=metrics["overlapping_edge_pairs"],
            reverse_direction_edges=metrics["reverse_direction_edges"],
            reverse_direction_fraction=metrics["reverse_direction_edges"]
            / len(graph.edges),
            bends=metrics["bends"],
            total_edge_length=metrics["total_edge_length"],
            length_per_frame_diagonal=metrics.get("length_per_frame_diagonal"),
            mean_length_per_frame_diagonal=(
                metrics["length_per_frame_diagonal"] / len(graph.edges)
            )
            if metrics.get("length_per_frame_diagonal")
            else None,
            used_layers=metrics["layers"],
            dummy_nodes=metrics["dummy_nodes"],
            x_seam_edges=0,
            x_seam_fraction=0.0,
            y_seam_edges=0,
            y_seam_fraction=0.0,
            y_seam_events=0,
            layout_seconds=metrics["layout_seconds"],
        )
    except CaseTimeout:
        row.update(status="layout_timeout")
    except Exception as exc:
        row.update(status="layout_error", detail=str(exc))
    return row


def _write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(
            stream, fieldnames=fieldnames, extrasaction="ignore", lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)


def _torus_tile_image(layout):
    options = DrawingOptions(
        dpi=160, tile_surroundings=True, show_legend=False, show_layer_labels=False
    )
    image = torus_panel(
        layout.subdivided, layout.crossing, layout.coordinates, options=options
    )
    width, height = image.width // 2, image.height // 2
    x, y = (width + 1) // 2, (height + 1) // 2
    band = round(0.32 * options.dpi)
    return image.crop(
        (
            max(0, x - band),
            max(0, y - band),
            min(image.width, x + width + band),
            min(image.height, y + height + band),
        )
    )


def _recompute_cylinder(graph: Graph, torus_layout_obj):
    assigned = (torus_layout_obj.search, torus_layout_obj.assignment)
    subdivided = torus_layout_obj.subdivided
    score_fn = global_sifting._strip_score

    def _fixed_winding(order, winding, pair, segments, _variable, **options):
        return score_fn(order, winding, pair, segments, set(), **options)

    with (
        patch.object(pipeline, "assign_layers", return_value=assigned),
        patch.object(pipeline, "insert_dummy_nodes", return_value=subdivided),
        patch.object(global_sifting, "_strip_score", _fixed_winding),
    ):
        return pipeline.run_pipeline(graph, CYLINDER_CONFIG)


def _draw_four_method_panel(
    case: dict, torus_layout_obj, rows_by_method: dict, dot_exec: str, out_path: Path
) -> None:
    graph = _graph_from(case)
    cyl_layout_obj = _recompute_cylinder(graph, torus_layout_obj)
    dot_metrics, dot_geom = graphviz(graph, dot_exec, 60, engine="dot")
    rad_metrics, rad_geom = radial_baseline(graph)

    fig, axes = plt.subplots(1, 4, figsize=(18.4, 4.9), layout="constrained")
    fig.suptitle(
        f"{FAMILY_LABELS[case['family']]} ({case['id']})  |  V={case['nodes']}, E={case['edges']}",
        fontsize=13,
        color="#17334a",
    )

    t_row = rows_by_method["torus"]
    c_row = rows_by_method["cylinder"]
    show_panel(
        axes[0],
        _torus_tile_image(torus_layout_obj),
        f"Torus (proposed)\n{t_row['geometric_crossings']} crossings | {t_row['bends']} bends\n"
        f"X-seam {t_row['x_seam_edges']}, Y-seam {t_row['y_seam_edges']}, rev 0",
    )
    show_panel(
        axes[1],
        _torus_tile_image(cyl_layout_obj),
        f"Cylinder (1D periodic)\n{c_row['geometric_crossings']} crossings | {c_row['bends']} bends\n"
        f"X-seam {c_row['x_seam_edges']}, Y-seam 0, rev 0",
    )
    draw(
        axes[2],
        "Graphviz dot",
        *dot_geom,
        dot_metrics["geometric_crossings"],
        rows_by_method["dot"]["used_layers"],
    )
    axes[2].set_title(
        f"Graphviz dot\n{dot_metrics['geometric_crossings']} crossings | {dot_metrics['bends']} bends\n"
        f"rev {dot_metrics['reverse_direction_edges']}",
        fontsize=11,
    )
    draw(
        axes[3],
        "Radial",
        *rad_geom,
        rad_metrics["geometric_crossings"],
        rad_metrics["layers"],
    )
    axes[3].set_title(
        f"Radial\n{rad_metrics['geometric_crossings']} crossings | {rad_metrics['bends']} bends\n"
        f"rev {rad_metrics['reverse_direction_edges']}",
        fontsize=11,
    )
    fig.savefig(out_path, dpi=160, facecolor="white")
    plt.close(fig)


def _draw_ws_orientation_panel(
    ring_case: dict,
    ring_torus,
    rand_case: dict,
    rand_torus,
    dot_exec: str,
    out_path: Path,
) -> None:
    fig, axes = plt.subplots(2, 2, figsize=(11.5, 9.2), layout="constrained")
    fig.suptitle(
        f"Same undirected WS skeleton ({ring_case['nodes']} vertices, {ring_case['edges']} edges): Ring vs Random orientation",
        fontsize=13,
        color="#17334a",
    )
    for row_idx, (label, case, t_layout) in enumerate(
        (
            ("Ring-oriented WS", ring_case, ring_torus),
            ("Random-oriented WS", rand_case, rand_torus),
        )
    ):
        graph = _graph_from(case)
        paths, _ = subdivision_metrics(graph, t_layout.subdivided)
        routes, bounds = torus_routes(
            paths, t_layout.subdivided, t_layout.crossing, t_layout.coordinates
        )
        t_cross = crossing_metrics(routes, bounds)["geometric_crossings"]
        dot_m, dot_g = graphviz(graph, dot_exec, 60, engine="dot")

        show_panel(
            axes[row_idx, 0],
            _torus_tile_image(t_layout),
            f"{label} — Torus\n{t_cross} crossings | rev 0",
        )
        draw(axes[row_idx, 1], "Graphviz dot", *dot_g, dot_m["geometric_crossings"], 0)
        axes[row_idx, 1].set_title(
            f"{label} — Graphviz dot\n{dot_m['geometric_crossings']} crossings | rev {dot_m['reverse_direction_edges']}",
            fontsize=11,
        )
    fig.savefig(out_path, dpi=160, facecolor="white")
    plt.close(fig)


def _draw_summary_chart(rows: list[dict], out_path: Path) -> None:
    by_case = defaultdict(dict)
    for row in rows:
        if row.get("status") == "ok":
            by_case[row["case_id"]][row["method"]] = row

    fig, (ax_box, ax_slope) = plt.subplots(
        1, 2, figsize=(13.6, 5.2), layout="constrained"
    )
    fig.suptitle(
        "Crossing Differences (Torus − Baseline) and Cycle-Control Comparison",
        fontsize=13,
        color="#17334a",
    )

    families = list(MAIN_FAMILIES)
    baselines = (
        ("dot", "#c25539", "Torus − dot"),
        ("radial", "#3574a1", "Torus − radial"),
        ("cylinder", "#1c8a79", "Torus − cylinder"),
    )
    positions = list(range(len(families)))
    offsets = (-0.24, 0.0, 0.24)
    for (base, color, label), offset in zip(baselines, offsets):
        diffs = []
        pos = []
        for idx, fam in enumerate(families):
            vals = [
                m["torus"]["geometric_crossings"] - m[base]["geometric_crossings"]
                for m in by_case.values()
                if m.get("torus") and m.get(base) and m["torus"]["family"] == fam
            ]
            if vals:
                diffs.append(vals)
                pos.append(idx + offset)
        if diffs:
            bp = ax_box.boxplot(
                diffs, positions=pos, widths=0.2, patch_artist=True, showfliers=True
            )
            for patch_item in bp["boxes"]:
                patch_item.set_facecolor(color)
                patch_item.set_alpha(0.75)
            for median_item in bp["medians"]:
                median_item.set_color("#111111")
                median_item.set_linewidth(1.5)
            ax_box.plot([], [], color=color, linewidth=6, alpha=0.75, label=label)
    ax_box.axhline(0, color="#444444", linestyle="--", linewidth=1)
    ax_box.set_xticks(positions)
    ax_box.set_xticklabels(
        [FAMILY_LABELS[f] for f in families], rotation=18, ha="right"
    )
    ax_box.set_ylabel("Crossing difference (Torus − Baseline)")
    ax_box.set_title("Main 5 families (lower favors Torus)")
    ax_box.legend(loc="upper left", frameon=True)

    by_skel = defaultdict(dict)
    for m in by_case.values():
        t = m.get("torus")
        d = m.get("dot")
        if t and d and t["cohort"] == "cycle_control":
            by_skel[t["skeleton_id"]][t["family"]] = (
                t["geometric_crossings"] - d["geometric_crossings"]
            )
    for skel, pair in sorted(by_skel.items()):
        if "cycle_ring" in pair and "cycle_random" in pair:
            ax_slope.plot(
                [0, 1],
                [pair["cycle_ring"], pair["cycle_random"]],
                marker="o",
                color="#1c8a79",
                alpha=0.75,
            )
    ax_slope.axhline(0, color="#444444", linestyle="--", linewidth=1)
    ax_slope.set_xticks([0, 1])
    ax_slope.set_xticklabels(
        ["Fixed cycle + ring chords", "Fixed cycle + random chords"]
    )
    ax_slope.set_ylabel("Torus − dot crossings")
    ax_slope.set_title("Cycle-controlled orientation pairs")

    fig.savefig(out_path, dpi=160, facecolor="white")
    plt.close(fig)


def summarize(cases: list[dict], rows: list[dict], out_dir: Path) -> None:
    by_case = defaultdict(dict)
    for row in rows:
        by_case[row["case_id"]][row["method"]] = row

    completion_rows = []
    for cohort in ("main", "cycle_control"):
        subset_cases = [c for c in cases if c["cohort"] == cohort]
        for fam in sorted({c["family"] for c in subset_cases}):
            fam_cases = [c for c in subset_cases if c["family"] == fam]
            for method in METHODS:
                m_rows = [by_case[c["id"]].get(method, {}) for c in fam_cases]
                ok = sum(1 for r in m_rows if r.get("status") == "ok")
                opt = sum(
                    1
                    for r in m_rows
                    if r.get("status") == "ok" and r.get("solver_optimal")
                )
                completion_rows.append(
                    {
                        "cohort": cohort,
                        "family": fam,
                        "method": method,
                        "total": len(fam_cases),
                        "ok": ok,
                        "solver_optimal": opt,
                    }
                )
    _write_csv(
        out_dir / "completion.csv",
        completion_rows,
        ["cohort", "family", "method", "total", "ok", "solver_optimal"],
    )

    summary_rows = []
    for fam in MAIN_FAMILIES + CYCLE_FAMILIES:
        fam_cases = [c for c in cases if c["family"] == fam]
        if not fam_cases:
            continue
        for method in METHODS:
            ok_rows = [
                by_case[c["id"]][method]
                for c in fam_cases
                if by_case[c["id"]].get(method, {}).get("status") == "ok"
            ]
            if not ok_rows:
                continue
            summary_rows.append(
                {
                    "family": fam,
                    "method": method,
                    "n_ok": len(ok_rows),
                    "median_crossings": median(
                        r["geometric_crossings"] for r in ok_rows
                    ),
                    "median_bends": median(r["bends"] for r in ok_rows),
                    "median_rev_fraction": round(
                        median(r["reverse_direction_fraction"] for r in ok_rows), 4
                    ),
                    "median_used_layers": median(r["used_layers"] for r in ok_rows),
                    "median_norm_edge_len": round(
                        median(
                            r["mean_length_per_frame_diagonal"]
                            for r in ok_rows
                            if r.get("mean_length_per_frame_diagonal") is not None
                        ),
                        5,
                    ),
                    "median_x_seam_frac": round(
                        median(r["x_seam_fraction"] for r in ok_rows), 4
                    ),
                    "median_y_seam_frac": round(
                        median(r["y_seam_fraction"] for r in ok_rows), 4
                    ),
                    "median_seconds": round(
                        median(r["layout_seconds"] for r in ok_rows), 4
                    ),
                }
            )
    _write_csv(
        out_dir / "summary.csv",
        summary_rows,
        [
            "family",
            "method",
            "n_ok",
            "median_crossings",
            "median_bends",
            "median_rev_fraction",
            "median_used_layers",
            "median_norm_edge_len",
            "median_x_seam_frac",
            "median_y_seam_frac",
            "median_seconds",
        ],
    )

    paired_rows = []
    for fam in MAIN_FAMILIES + CYCLE_FAMILIES:
        fam_cases = [c for c in cases if c["family"] == fam]
        if not fam_cases:
            continue
        for base in ("cylinder", "dot", "radial"):
            pairs = [
                (by_case[c["id"]]["torus"], by_case[c["id"]][base])
                for c in fam_cases
                if by_case[c["id"]].get("torus", {}).get("status") == "ok"
                and by_case[c["id"]].get(base, {}).get("status") == "ok"
            ]
            if not pairs:
                continue
            c_diffs = [
                t["geometric_crossings"] - b["geometric_crossings"] for t, b in pairs
            ]
            b_diffs = [t["bends"] - b["bends"] for t, b in pairs]
            paired_rows.append(
                {
                    "family": fam,
                    "baseline": base,
                    "n_pairs": len(pairs),
                    "torus_fewer_crossings": sum(d < 0 for d in c_diffs),
                    "ties_crossings": sum(d == 0 for d in c_diffs),
                    "torus_more_crossings": sum(d > 0 for d in c_diffs),
                    "median_crossing_diff": median(c_diffs),
                    "torus_fewer_bends": sum(d < 0 for d in b_diffs),
                    "median_bend_diff": median(b_diffs),
                }
            )
    _write_csv(
        out_dir / "paired.csv",
        paired_rows,
        [
            "family",
            "baseline",
            "n_pairs",
            "torus_fewer_crossings",
            "ties_crossings",
            "torus_more_crossings",
            "median_crossing_diff",
            "torus_fewer_bends",
            "median_bend_diff",
        ],
    )

    cyc_skel = defaultdict(dict)
    for c in cases:
        if c["cohort"] == "cycle_control":
            m = by_case[c["id"]]
            if (
                m.get("torus", {}).get("status") == "ok"
                and m.get("dot", {}).get("status") == "ok"
            ):
                cyc_skel[c["skeleton_id"]][c["family"]] = (m["torus"], m["dot"])
    cyc_rows = []
    for skel, entry in sorted(cyc_skel.items()):
        if "cycle_ring" in entry and "cycle_random" in entry:
            tr, dr = entry["cycle_ring"]
            tx, dx = entry["cycle_random"]
            cyc_rows.append(
                {
                    "skeleton_id": skel,
                    "nodes": tr["nodes"],
                    "edges": tr["edges"],
                    "ring_torus_crossings": tr["geometric_crossings"],
                    "ring_dot_crossings": dr["geometric_crossings"],
                    "ring_diff": tr["geometric_crossings"] - dr["geometric_crossings"],
                    "random_torus_crossings": tx["geometric_crossings"],
                    "random_dot_crossings": dx["geometric_crossings"],
                    "random_diff": tx["geometric_crossings"]
                    - dx["geometric_crossings"],
                    "diff_of_diffs": (
                        tr["geometric_crossings"] - dr["geometric_crossings"]
                    )
                    - (tx["geometric_crossings"] - dx["geometric_crossings"]),
                }
            )
    _write_csv(
        out_dir / "cycle_control_paired.csv",
        cyc_rows,
        [
            "skeleton_id",
            "nodes",
            "edges",
            "ring_torus_crossings",
            "ring_dot_crossings",
            "ring_diff",
            "random_torus_crossings",
            "random_dot_crossings",
            "random_diff",
            "diff_of_diffs",
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dot", default="dot")
    parser.add_argument("--solve-seconds", type=float, default=10.0)
    parser.add_argument("--case-seconds", type=float, default=180.0)
    parser.add_argument("--local-license", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    out_dir = args.output
    out_dir.mkdir(parents=True, exist_ok=True)
    cases = generate_cases(args.smoke)

    settings = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "gurobi": ".".join(map(str, gurobi.version())),
        "license": "local" if args.local_license else "wls",
        "solve_seconds": args.solve_seconds,
        "case_seconds": args.case_seconds,
        "smoke": args.smoke,
        "total_cases": len(cases),
        "balance_method": DEFAULT_CONFIG.balance_method,
        "seam_method": DEFAULT_CONFIG.seam_method,
        "rounds": DEFAULT_CONFIG.rounds,
    }
    (out_dir / "settings.json").write_text(
        json.dumps(settings, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    with (out_dir / "inputs.jsonl").open("w", encoding="utf-8") as stream:
        for case in cases:
            stream.write(json.dumps(case, ensure_ascii=False) + "\n")

    rows_path = out_dir / "rows.jsonl"
    existing_rows: list[dict] = []
    done_keys: set[tuple[str, str]] = set()
    if args.resume and rows_path.exists():
        for line in rows_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                existing_rows.append(rec)
                done_keys.add((rec["case_id"], rec["method"]))

    all_rows = list(existing_rows)
    torus_layouts: dict[str, object] = {}
    log_path = out_dir / "run.log"
    with (
        rows_path.open("a" if args.resume else "w", encoding="utf-8") as r_stream,
        log_path.open("a" if args.resume else "w", encoding="utf-8") as l_stream,
    ):
        for idx, case in enumerate(cases, 1):
            graph = _graph_from(case)
            cid = case["id"]
            if (cid, "torus") not in done_keys or (cid, "cylinder") not in done_keys:
                t_row, c_row, t_layout = _run_periodic(
                    case,
                    graph,
                    args.solve_seconds,
                    args.case_seconds,
                    local_license=args.local_license,
                )
                if t_layout is not None:
                    torus_layouts[cid] = t_layout
                for row in (t_row, c_row):
                    if (cid, row["method"]) not in done_keys:
                        all_rows.append(row)
                        r_stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                        done_keys.add((cid, row["method"]))
                r_stream.flush()
            if (cid, "dot") not in done_keys:
                d_row = _run_dot(case, graph, args.dot, 60.0)
                all_rows.append(d_row)
                r_stream.write(json.dumps(d_row, ensure_ascii=False) + "\n")
                r_stream.flush()
                done_keys.add((cid, "dot"))
            if (cid, "radial") not in done_keys:
                rad_row = _run_radial(case, graph, args.case_seconds)
                all_rows.append(rad_row)
                r_stream.write(json.dumps(rad_row, ensure_ascii=False) + "\n")
                r_stream.flush()
                done_keys.add((cid, "radial"))
            msg = f"[{idx}/{len(cases)}] {cid} completed"
            print(msg, flush=True)
            l_stream.write(msg + "\n")
            l_stream.flush()

    fieldnames = [
        "case_id",
        "cohort",
        "family",
        "nodes",
        "density",
        "edges",
        "seed",
        "skeleton_id",
        "largest_scc",
        "method",
        "status",
        "solver_optimal",
        "step1_optimal",
        "step2_optimal",
        "seam_method_used",
        "geometric_crossings",
        "crossing_edge_pairs",
        "overlapping_edge_pairs",
        "embedding_crossings",
        "reverse_direction_edges",
        "reverse_direction_fraction",
        "bends",
        "total_edge_length",
        "length_per_frame_diagonal",
        "mean_length_per_frame_diagonal",
        "model_layers",
        "used_layers",
        "dummy_nodes",
        "x_seam_edges",
        "x_seam_fraction",
        "y_seam_edges",
        "y_seam_fraction",
        "y_seam_events",
        "fundamental_area",
        "search_seconds",
        "balance_seconds",
        "subdivision_seconds",
        "crossing_seconds",
        "coordinate_seconds",
        "layout_seconds",
        "wall_seconds",
        "detail",
    ]
    _write_csv(out_dir / "results.csv", all_rows, fieldnames)
    summarize(cases, all_rows, out_dir)

    # Generate representative figures
    by_case = defaultdict(dict)
    for row in all_rows:
        by_case[row["case_id"]][row["method"]] = row
    case_by_id = {c["id"]: c for c in cases}

    def _get_torus_layout(case: dict):
        cid = case["id"]
        if cid in torus_layouts:
            return torus_layouts[cid]
        with _trace_solver(args.solve_seconds, [], local_license=args.local_license):
            return pipeline.run_pipeline(_graph_from(case), DEFAULT_CONFIG)

    def _pick_median_case(family: str) -> dict | None:
        cands = [
            c
            for c in cases
            if c["family"] == family
            and c["nodes"] == 20
            and c["density"] == 2
            and all(by_case[c["id"]].get(m, {}).get("status") == "ok" for m in METHODS)
        ]
        if not cands:
            return None
        diffs = [
            by_case[c["id"]]["torus"]["geometric_crossings"]
            - by_case[c["id"]]["dot"]["geometric_crossings"]
            for c in cands
        ]
        med = median(diffs)
        return min(
            cands,
            key=lambda c: abs(
                (
                    by_case[c["id"]]["torus"]["geometric_crossings"]
                    - by_case[c["id"]]["dot"]["geometric_crossings"]
                )
                - med
            ),
        )

    ws_rep = _pick_median_case("ws_ring")
    if ws_rep is not None:
        ws_layout = _get_torus_layout(ws_rep)
        _draw_four_method_panel(
            ws_rep,
            ws_layout,
            by_case[ws_rep["id"]],
            args.dot,
            out_dir / "compare_ws_ring.png",
        )
        rand_id = ws_rep["id"].replace("ws_ring-", "ws_random-")
        if (
            rand_id in case_by_id
            and by_case[rand_id].get("torus", {}).get("status") == "ok"
        ):
            _draw_ws_orientation_panel(
                ws_rep,
                ws_layout,
                case_by_id[rand_id],
                _get_torus_layout(case_by_id[rand_id]),
                args.dot,
                out_dir / "compare_ws_orientation.png",
            )

    scc_rep = _pick_median_case("scc_chain")
    if scc_rep is not None:
        _draw_four_method_panel(
            scc_rep,
            _get_torus_layout(scc_rep),
            by_case[scc_rep["id"]],
            args.dot,
            out_dir / "compare_scc_chain.png",
        )

    _draw_summary_chart(all_rows, out_dir / "summary_crossings_tradeoff.png")


if __name__ == "__main__":
    main()

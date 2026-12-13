"""Compare a zero-winding cylinder with the current torus on matched ranks."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, replace
from itertools import pairwise
import json
import platform
from pathlib import Path
import signal
from statistics import median
from subprocess import run
from time import perf_counter
from typing import Any, cast
from unittest.mock import patch

from gurobipy import GRB, GurobiError, gurobi

from prepare_cylinder_torus_inputs import FAMILIES, read_rows
from run_torus_study import append, write_csv
from torus_layout import pipeline
from torus_layout.crossing import count_crossings, global_sifting
from torus_layout.layering import search as layer_search
from torus_layout.layering.balance import diff_square
from torus_layout.models import (
    Graph,
    LayerAssignmentResult,
    LayerSearchResult,
    PipelineConfig,
    PipelineResult,
)
from torus_study.framework import graphviz
from torus_study.geometry import route_metrics, torus_routes
from torus_study.stages import (
    assignment_metrics,
    coordinate_metrics,
    record_solver,
    subdivision_metrics,
)

DEFAULT = PipelineConfig(sifting_method="global")
CYLINDER = replace(DEFAULT, unwind_levels=False, optimize_seams=False)
PERIODIC_METHODS = ("cylinder", "torus")
METRICS = (
    "geometric_crossings",
    "y_seam_edges",
    "y_seam_fraction",
    "y_seam_events",
    "x_seam_edges",
    "bends",
    "fundamental_area",
    "layout_seconds",
)


class LayoutTimeout(Exception):
    pass


@contextmanager
def time_limit(seconds):
    def timeout(*_):
        raise LayoutTimeout()

    previous = signal.signal(signal.SIGALRM, timeout)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def graph_from(case):
    return Graph(
        tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
    )


def certified_search(trace, search, node_count):
    candidates = [row for row in trace if "candidate_layers" in row]
    if not candidates:
        return False
    upper = candidates[0]
    bound = upper.get("bound")
    target = search.torus_count
    if upper["candidate_layers"] != node_count or upper.get("objective") != target:
        return False
    if upper["status"] != GRB.OPTIMAL and (bound is None or bound <= target - 1 + 1e-6):
        return False
    return search.layer_count == 1 or any(
        row["candidate_layers"] == search.layer_count - 1
        and (row["status"] == GRB.INFEASIBLE or row.get("bound", -1) > target + 1e-6)
        for row in candidates
    )


@contextmanager
def seed_from_search():
    """Pass a feasible search result to the production square-span model."""
    candidates = {}
    solve_fixed = layer_search.solve_fixed_layers
    add_constraints = diff_square.add_layer_variables_and_constraints

    def capture(nodes, edges, layers, *args, **kwargs):
        solved = solve_fixed(nodes, edges, layers, *args, **kwargs)
        candidates[layers] = solved
        return solved

    def add_seed(model, nodes, edges, layers, spans, wrap_count, **kwargs):
        ranks, wraps = add_constraints(
            model, nodes, edges, layers, spans, wrap_count, **kwargs
        )
        solved = candidates[layers]
        if solved.torus_count != wrap_count:
            raise ValueError("the search seed does not meet the selected wrap budget")
        seed = solved.assignment
        model.setAttr(
            "Start",
            [ranks[node] for node in nodes],
            [seed.node_to_layer[node] for node in nodes],
        )
        model.setAttr(
            "Start",
            [wraps[edge] for edge in edges],
            [int(seed.torus_flags[edge]) for edge in edges],
        )
        return ranks, wraps

    with (
        patch.object(layer_search, "solve_fixed_layers", capture),
        patch.object(diff_square, "add_layer_variables_and_constraints", add_seed),
    ):
        yield


def acquire_assignment(case, graph, args, trace):
    if "replay_assignment" in case:
        return case["replay_assignment"]
    stored = case.get("archived_assignment")
    if stored is not None:
        return stored
    with ExitStack() as stack:
        stack.enter_context(record_solver(args, trace))
        if args.warm_start:
            stack.enter_context(seed_from_search())
        result = pipeline.assign_layers(graph, DEFAULT.balance_method)
    if result is None:
        return None
    search, assigned = result
    last = trace[-1]
    objective, bound = last.get("objective"), last.get("bound")
    balance_certified = last["status"] == GRB.OPTIMAL or (
        objective is not None
        and bound is not None
        and bound > round(objective) - 1 + 1e-6
    )
    return {
        "layers": search.layer_count,
        "ranks": list(assigned.node_to_layer.items()),
        "wrap_edges": [edge for edge, wraps in assigned.torus_flags.items() if wraps],
        "search_certified": certified_search(trace, search, len(graph.nodes)),
        "balance_certified": balance_certified,
        "origin": "new_local" if args.local_license else "new_wls",
        "warm_start": args.warm_start,
    }


def decode_assignment(graph, stored):
    wraps = set(map(tuple, stored["wrap_edges"]))
    if not wraps.issubset(graph.edges):
        raise ValueError("wrap flags contain an edge absent from the input")
    search = LayerSearchResult(stored["layers"], len(wraps), 0.0)
    assigned = LayerAssignmentResult(
        dict(stored["ranks"]),
        {edge: edge in wraps for edge in graph.edges},
        0.0,
    )
    metrics = assignment_metrics(
        graph, assigned, search.layer_count, search.torus_count
    )
    if metrics["assignment_violations"]:
        raise ValueError(f"invalid shared assignment: {metrics}")
    return (search, assigned), metrics


def method_metrics(routes, bounds, witness) -> dict[str, Any]:
    result: dict[str, Any] = route_metrics(routes, bounds)
    if witness:
        by_edge = {route.edge: route for route in routes}
        cycle = [by_edge[edge] for edge in pairwise(witness)]
        result.update(
            cycle_x_seam_edges=sum(bool(route.x_wraps) for route in cycle),
            cycle_y_seam_edges=sum(bool(route.y_wraps) for route in cycle),
            cycle_reverse_edges=sum(
                route.points[-1][0] < route.points[0][0] for route in cycle
            ),
            cycle_same_rank_edges=sum(
                route.points[-1][0] == route.points[0][0] for route in cycle
            ),
        )
    return result


def periodic_layout(graph, assigned, sub, paths, method, witness, budget):
    stage = "sifting_and_boundary"
    attempts = 0
    metrics: dict[str, Any]

    def place(*args, **kwargs):
        nonlocal stage, attempts
        stage = "coordinates"
        attempts += 1
        return assign_coordinates(*args, **kwargs)

    def reduce(*args, **kwargs):
        nonlocal stage
        stage = "sifting_and_boundary"
        return reduce_crossings(*args, **kwargs)

    def fixed_winding(order, winding, pair, segments, _variable, **options):
        return score(order, winding, pair, segments, set(), **options)

    assign_coordinates, reduce_crossings = (
        pipeline.assign_coordinates,
        pipeline.reduce_crossings,
    )
    score = global_sifting._strip_score
    cylinder = method == "cylinder"
    started = perf_counter()
    try:
        with ExitStack() as stack:
            stack.enter_context(time_limit(budget))
            stack.enter_context(
                patch.object(pipeline, "assign_layers", return_value=assigned)
            )
            stack.enter_context(
                patch.object(pipeline, "insert_dummy_nodes", return_value=sub)
            )
            stack.enter_context(patch.object(pipeline, "reduce_crossings", reduce))
            stack.enter_context(patch.object(pipeline, "assign_coordinates", place))
            if cylinder:
                stack.enter_context(
                    patch.object(global_sifting, "_strip_score", fixed_winding)
                )
            result = cast(
                PipelineResult,
                pipeline.run_pipeline(graph, CYLINDER if cylinder else DEFAULT),
            )
            stage = "geometry"
            routes, bounds = torus_routes(
                paths, sub, result.crossing, result.coordinates
            )
            checks = coordinate_metrics(sub, result.crossing, result.coordinates)
            if any(
                value for key, value in checks.items() if key.endswith("violations")
            ):
                raise ValueError(f"invalid coordinates: {checks}")
            if any(b[0] <= a[0] for route in routes for a, b in pairwise(route.points)):
                raise ValueError("an original edge fails positive lifted x progress")
            if {route.edge for route in routes if route.x_wraps} != {
                edge for edge, wraps in assigned[1].torus_flags.items() if wraps
            }:
                raise ValueError("the original edges crossing the x boundary changed")
            if cylinder and any(route.y_wraps for route in routes):
                raise ValueError("a cylinder edge winds vertically")
            metrics = method_metrics(routes, bounds, witness)
            metrics["embedding_crossings"] = count_crossings(sub, result.crossing)
            metrics.update(
                status="ok",
                seam_method=result.seam_method_used,
                reverse_direction_edges=0,
                layout_seconds=result.crossing_time + result.coordinate_time,
            )
        drawing = (
            routes,
            bounds,
            {node: result.coordinates.positions[node] for node in graph.nodes},
        )
    except LayoutTimeout:
        metrics = {"status": "layout_timeout", "stop_stage": stage}
        drawing = None
    except ValueError as error:
        metrics = {
            "status": "layout_failure",
            "stop_stage": stage,
            "detail": str(error),
        }
        drawing = None
    metrics.update(coordinate_attempts=attempts, wall_seconds=perf_counter() - started)
    return metrics, drawing


def evaluate(case, args, index):
    graph = graph_from(case)
    witness = case["witness_cycle"] if case["family"] == "real" else []
    rows, drawings, trace = {}, {}, []
    stored = None
    common = {
        "case": case["id"],
        "family": case["family"],
        "nodes": case["nodes"],
        "edges": case["edges"],
    }
    try:
        stored = acquire_assignment(case, graph, args, trace)
    except GurobiError as error:
        assignment_error = {"status": "solver_error", "solver_errno": error.errno}
    else:
        assignment_error = {"status": "no_assignment"}
    if stored is None:
        rows.update(
            {
                method: {**assignment_error, "stop_stage": "shared_layering"}
                for method in PERIODIC_METHODS
            }
        )
    else:
        assigned, ranks = decode_assignment(graph, stored)
        sub = pipeline.insert_dummy_nodes(graph, assigned[1])
        paths, subdivision = subdivision_metrics(graph, sub)
        if subdivision["unit_span_violations"]:
            raise ValueError("subdivision contains a non-unit span")
        methods = PERIODIC_METHODS if index % 2 == 0 else PERIODIC_METHODS[::-1]
        for method in methods:
            metrics, drawing = periodic_layout(
                graph, assigned, sub, paths, method, witness, args.layout_seconds
            )
            rows[method] = {
                **ranks,
                **subdivision,
                **metrics,
                "search_certified": stored["search_certified"],
                "balance_certified": stored["balance_certified"],
            }
            if drawing is not None:
                drawings[method] = drawing
    if case["family"] == "real":
        metrics, (routes, _) = graphviz(graph, args.dot, 30, measure_geometry=False)
        positions = {
            node: point
            for route in routes
            for node, point in zip(
                route.edge, (route.points[0], route.points[-1]), strict=True
            )
        }
        rows["dot"] = {
            "status": "ok",
            **metrics,
            **method_metrics(routes, None, witness),
        }
        drawings["dot"] = routes, None, positions
    for method, row in rows.items():
        row.update(common, method=method)
        if row["status"] == "ok":
            row["y_seam_fraction"] = row["y_seam_edges"] / case["edges"]
    previous_crossings = case.get("archived_geometric_crossings")
    if rows["torus"]["status"] == "ok" and previous_crossings is not None:
        rows["torus"]["archived_delta_crossings"] = (
            rows["torus"]["geometric_crossings"] - previous_crossings
        )
    return rows, drawings, stored, trace


def paired(case, rows):
    cylinder, torus = (rows[m] for m in PERIODIC_METHODS)
    result = {
        "case": case["id"],
        "family": case["family"],
        "nodes": case["nodes"],
        "edges": case["edges"],
        "cylinder_status": cylinder["status"],
        "torus_status": torus["status"],
    }
    if cylinder["status"] == torus["status"] == "ok":
        for key in METRICS:
            result[f"cylinder_{key}"] = cylinder[key]
            result[f"torus_{key}"] = torus[key]
            result[f"delta_{key}"] = torus[key] - cylinder[key]
        result["torus_seam_method"] = torus["seam_method"]
        result["shared_assignment_certified"] = (
            torus["search_certified"] and torus["balance_certified"]
        )
    return result


def summarize(pairs):
    for family in (*FAMILIES, "real"):
        group = [row for row in pairs if row["family"] == family]
        complete = [row for row in group if "delta_geometric_crossings" in row]
        deltas = [row["delta_geometric_crossings"] for row in complete]
        changes = Counter((delta > 0) - (delta < 0) for delta in deltas)
        row = {
            "family": family,
            "total": len(group),
            "paired": len(complete),
            "cylinder_completed": sum(r["cylinder_status"] == "ok" for r in group),
            "torus_completed": sum(r["torus_status"] == "ok" for r in group),
            "certified_pairs": sum(r["shared_assignment_certified"] for r in complete),
            "crossings_decrease": changes[-1],
            "crossings_equal": changes[0],
            "crossings_increase": changes[1],
            "torus_legacy": sum(r["torus_seam_method"] == "legacy" for r in complete),
        }
        if complete:
            row.update(
                {
                    f"median_delta_{key}": median(r[f"delta_{key}"] for r in complete)
                    for key in METRICS
                }
            )
        yield row


def write_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--case", action="append", help="Only use the named case, repeatable"
    )
    parser.add_argument(
        "--assignments", type=Path, help="Replay saved ranks without a new solve"
    )
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--solver-seconds", type=float, default=60)
    parser.add_argument("--layout-seconds", type=float, default=300)
    parser.add_argument("--local-license", action="store_true")
    parser.add_argument(
        "--warm-start", action="store_true", help="Seed a new square-span solve"
    )
    parser.add_argument("--dot", default="dot")
    args = parser.parse_args()
    cases = read_rows(args.inputs)
    if args.case:
        selected = set(args.case)
        cases = [case for case in cases if case["id"] in selected]
        if {case["id"] for case in cases} != selected:
            parser.error("unknown case id")
    if args.assignments:
        ranks = {row["case"]: row["assignment"] for row in read_rows(args.assignments)}
        for case in cases:
            if case["id"] not in ranks:
                parser.error(f"no stored assignment record for {case['id']}")
            case["replay_assignment"] = ranks[case["id"]]
    args.output.mkdir(parents=True)
    for case in cases:
        append(args.output / "inputs.jsonl", case)
    dot = run([args.dot, "-V"], check=True, capture_output=True, text=True)
    write_json(
        args.output / "settings.json",
        {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "gurobi": gurobi.version(),
            "dot": dot.stderr.strip(),
            "workers": args.workers,
            "model_limit_seconds": args.solver_seconds,
            "post_layering_limit_seconds": args.layout_seconds,
            "license": "local" if args.local_license else "WLS",
            "solver_threads": 1,
            "solver_seed": 0,
            "warm_start": args.warm_start,
            "torus": asdict(DEFAULT),
            "cylinder": asdict(CYLINDER),
        },
    )
    pairs, measurements, drawings = [], [], {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(evaluate, case, args, i): case for i, case in enumerate(cases)
        }
        for future in as_completed(futures):
            case = futures[future]
            rows, panels, assigned, trace = future.result()
            print(
                case["id"],
                {name: row["status"] for name, row in rows.items()},
                flush=True,
            )
            append(
                args.output / "assignments.jsonl",
                {"case": case["id"], "assignment": assigned},
            )
            for row in trace:
                append(args.output / "solver.jsonl", {"case": case["id"], **row})
            for row in rows.values():
                append(args.output / "measurements.jsonl", row)
                measurements.append(row)
            pairs.append(paired(case, rows))
            drawings[case["id"]] = panels
    order = {case["id"]: index for index, case in enumerate(cases)}
    measurements.sort(key=lambda row: (order[row["case"]], row["method"]))
    pairs.sort(key=lambda row: order[row["case"]])
    write_csv(args.output / "results.csv", measurements, lineterminator="\n")
    write_csv(args.output / "paired.csv", pairs, lineterminator="\n")
    write_csv(args.output / "summary.csv", list(summarize(pairs)), lineterminator="\n")
    from plot_cylinder_torus_comparison import plot_report

    plot_report(args.output, cases, pairs, measurements, drawings)


if __name__ == "__main__":
    main()

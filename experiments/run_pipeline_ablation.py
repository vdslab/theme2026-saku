"""Measure matched pipeline ablations without changing production algorithms."""

import argparse
import json
import math
import platform
import signal
from dataclasses import asdict, replace
from pathlib import Path
from statistics import median, pvariance
from time import perf_counter
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import patch

from compare_pipeline_postprocessing import (
    BUDGET,
    DEFAULT,
    SOLVER_SECONDS,
    BudgetExceeded,
    load_inputs,
    snapshot,
    timeout,
    write_json,
)
from compare_global_sifting import (
    assignment_metrics,
    coordinate_metrics,
    record_solver,
    subdivision_metrics,
)
from gurobipy import GRB, gurobi
import networkx as nx
from torus_layout import pipeline
from torus_layout.coordinates.periodic import drawing_period
from torus_layout.crossing import api
from torus_layout.drawing import DrawingOptions, create_context_image
from torus_layout.layering import search
from torus_layout.layering.router import balance_layers
from torus_layout.models import (
    CoordinateResult,
    Graph,
    LayerAssignmentResult,
    LayerSearchResult,
)
from torus_layout.reporting import boundary_metrics
from torus_study.drawing import load_panel, save_comparison
from torus_study.geometry import route_metrics, torus_routes


CONFIGS = {
    "full": DEFAULT,
    "linear": DEFAULT,
    "no_balance": DEFAULT,
    "no_sifting": replace(DEFAULT, rounds=0),
    "no_dp": replace(DEFAULT, optimize_seams=False),
    "bk": replace(DEFAULT, coordinate_method="brandes_koepf"),
    "no_dp_bk": replace(
        DEFAULT, optimize_seams=False, coordinate_method="brandes_koepf"
    ),
}


def rank_metrics(graph, assignment, layers, wraps=None):
    metrics = assignment_metrics(graph, assignment, layers, wraps)
    ranks = assignment.node_to_layer
    spans = [
        ranks[v] - ranks[u] + layers * assignment.torus_flags[u, v]
        for u, v in graph.edges
    ]
    return {**metrics, "span_variance": pvariance(spans) if spans else 0}


def find_layers(graph, *, linear=False):
    candidates, solver = {}, []
    args = SimpleNamespace(local_license=True, solver_seconds=SOLVER_SECONDS)
    result = None
    with record_solver(args, solver):
        solve = search.solve_fixed_layers

        def capture(nodes, edges, layers, *extra):
            solved = solve(nodes, edges, layers, *extra)
            candidates[layers] = solved
            return solved

        started = perf_counter()
        with patch.object(search, "solve_fixed_layers", capture):
            if linear:
                nodes, edges = list(graph.nodes), list(set(graph.edges))
                upper = len(nodes)
                target = capture(nodes, edges, upper).torus_count
                if target is not None:
                    for layers in range(1, upper + 1):
                        solved = capture(nodes, edges, layers)
                        if (
                            solved.torus_count is not None
                            and solved.torus_count <= target
                        ):
                            result = search.LayerSearchResult(
                                layers,
                                solved.torus_count,
                                0,
                                solver_status=solved.status,
                            )
                            break
            else:
                result = search.find_minimum_configuration(graph)
        seconds = perf_counter() - started
    selected = candidates.get(result.layer_count) if result else None
    upper_solution = candidates[len(graph.nodes)]

    def metrics(solution, layers):
        if solution is None or solution.torus_count is None:
            return None
        return rank_metrics(graph, solution.assignment, layers, solution.torus_count)

    record = {
        "seconds": seconds,
        "calls": len(solver),
        "solver": solver,
        "all_trials_decided": all(
            s["status"] in (GRB.OPTIMAL, GRB.INFEASIBLE) for s in solver
        ),
        "upper": metrics(upper_solution, len(graph.nodes)),
        "selected": metrics(selected, cast(LayerSearchResult, result).layer_count)
        if selected
        else None,
    }
    return result, selected, record


def geometry(sub, paths, embedding, coordinates):
    constraints = coordinate_metrics(sub, embedding, coordinates)
    if any(value for key, value in constraints.items() if key.endswith("violations")):
        raise ValueError(f"invalid coordinates: {constraints}")
    routes, bounds = torus_routes(paths, sub, embedding, coordinates)
    lengths = [
        sum(math.dist(a, b) for a, b in zip(route.points, route.points[1:]))
        for route in routes
    ]
    return {
        **constraints,
        **route_metrics(routes, bounds),
        "drawn_edge_length_variance": pvariance(lengths) if lengths else 0,
    }


def measure(graph, assigned, method, upstream_seconds):
    config = CONFIGS[method]
    attempts = []
    stage = "subdivision"
    observed_seconds = 0.0
    reduce = api.sift_blocks
    boundaries = api._process_boundaries
    coordinates = pipeline.assign_coordinates
    subdivide = pipeline.insert_dummy_nodes
    subdivision = {}

    def insert(*args):
        nonlocal observed_seconds
        sub = subdivide(*args)
        started = perf_counter()
        _, metrics = subdivision_metrics(graph, sub)
        subdivision.update(metrics)
        observed_seconds += perf_counter() - started
        if metrics["unit_span_violations"]:
            raise ValueError(f"invalid subdivision: {metrics}")
        return sub

    def sift(sub, order, layers, rounds):
        nonlocal stage, observed_seconds
        stage = "sifting"
        started = perf_counter()
        initial = reduce(sub, order, layers, 0)
        attempt = {"sub": sub, "sifting_before": snapshot(*initial)}
        attempts.append(attempt)
        attempt["sifting_probe_seconds"] = perf_counter() - started
        observed_seconds += attempt["sifting_probe_seconds"]
        started = perf_counter()
        output = reduce(sub, order, layers, rounds)
        attempt["sifting_seconds"] = perf_counter() - started
        return output

    def seam(sub, embedding, *args, **kwargs):
        nonlocal stage
        stage = "boundary"
        attempt = attempts[-1]
        attempt["boundary_before"] = embedding
        started = perf_counter()
        try:
            result = boundaries(sub, embedding, *args, **kwargs)
            attempt["boundary_after"] = result
            return result
        finally:
            attempt["boundary_seconds"] = perf_counter() - started

    def place(sub, embedding, **kwargs):
        nonlocal stage
        stage = "coordinate"
        attempt = attempts[-1]
        started = perf_counter()
        try:
            output = coordinates(sub, embedding, **kwargs)
            attempt["coordinate_status"] = "ok"
            return output
        except Exception as error:
            attempt["coordinate_status"] = type(error).__name__
            raise
        finally:
            attempt["coordinate_seconds"] = perf_counter() - started

    record: dict[str, Any] = {"status": "ok"}
    result = None
    previous = signal.signal(signal.SIGALRM, timeout)
    started = perf_counter()
    signal.setitimer(signal.ITIMER_REAL, BUDGET)
    try:
        with (
            patch.object(pipeline, "assign_layers", lambda *_: assigned),
            patch.object(pipeline, "insert_dummy_nodes", insert),
            patch.object(api, "sift_blocks", sift),
            patch.object(api, "_process_boundaries", seam),
            patch.object(pipeline, "assign_coordinates", place),
        ):
            result = pipeline.run_pipeline(graph, config)
    except Exception as error:
        record.update(
            status="timeout" if isinstance(error, BudgetExceeded) else "error",
            failure_stage=stage,
            error_type=type(error).__name__,
            error=str(error),
        )
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
    record["subdivision"] = subdivision
    record["pipeline_seconds"] = (
        upstream_seconds + perf_counter() - started - observed_seconds
    )
    record["attempts"] = []
    for attempt in attempts:
        sub = attempt.pop("sub")
        for name in ("sifting_before", "boundary_before", "boundary_after"):
            embedding = attempt.get(name)
            if embedding is not None:
                dummy = sub.dummy_nodes
                winding = embedding.winding_numbers
                attempt[name] = {
                    "embedding_crossings": api.count_crossings(sub, embedding),
                    "inner_y_seam_segments": sum(
                        u in dummy and v in dummy and bool(winding.get((u, v)))
                        for u, v in sub.graph.edges
                    ),
                    **boundary_metrics(sub, embedding.winding_numbers),
                }
        record["attempts"].append(attempt)
    return record, result


def finish(graph, record, result):
    sub, embedding = result.subdivided, result.crossing
    paths, _ = subdivision_metrics(graph, sub)
    baseline = CoordinateResult(
        {
            node: (float(i), float(j))
            for i, layer in enumerate(sorted(embedding.order))
            for j, node in enumerate(embedding.order[layer])
        },
        drawing_period(embedding.order, 1),
    )
    record.update(
        seam_used=result.seam_method_used,
        coordinate_before=geometry(sub, paths, embedding, baseline),
        final=geometry(sub, paths, embedding, result.coordinates),
    )
    return sub, embedding, result.coordinates


def bk_comparison(full_record, full, graph):
    # Use exactly the embedding retained by full, including a legacy fallback if taken.
    record = {**full_record, "attempts": [dict(row) for row in full_record["attempts"]]}
    started = perf_counter()
    alternative = pipeline.assign_coordinates(
        full.subdivided, full.crossing, method="brandes_koepf"
    )
    seconds = perf_counter() - started
    record["attempts"][-1]["coordinate_seconds"] = seconds
    record["attempts"][-1]["coordinate_status"] = "ok"
    record["pipeline_seconds"] = (
        full_record["pipeline_seconds"] - full.coordinate_time + seconds
    )
    final = geometry(
        full.subdivided,
        subdivision_metrics(graph, full.subdivided)[0],
        full.crossing,
        alternative,
    )
    record["final"] = final
    return record, (full.subdivided, full.crossing, alternative)


def run_case(row):
    graph = Graph(
        tuple(row["graph"]["nodes"]), tuple(map(tuple, row["graph"]["edges"]))
    )
    directed = nx.DiGraph()
    directed.add_nodes_from(graph.nodes)
    directed.add_edges_from(graph.edges)
    record = {
        **row,
        "nodes": len(graph.nodes),
        "edges": len(graph.edges),
        "density": nx.density(directed),
        "scc_sizes": sorted(
            map(len, nx.strongly_connected_components(directed)), reverse=True
        ),
        "search": {},
        "outcomes": {},
    }
    searches, drawings, balanced = {}, {}, {}
    full = None
    for kind in ("binary", "linear") if len(graph.nodes) == 12 else ("binary",):
        try:
            result, chosen, details = find_layers(graph, linear=kind == "linear")
            record["search"][kind] = details
            if chosen is not None:
                searches[kind] = (result, chosen)
        except Exception as error:
            record["search"][kind] = {
                "error_type": type(error).__name__,
                "error": str(error),
            }
    for method in CONFIGS:
        kind = "linear" if method == "linear" else "binary"
        if kind == "linear" and len(graph.nodes) != 12:
            continue
        outcome: dict[str, Any] = {"status": "error", "failure_stage": "layer_search"}
        outcomes = record["outcomes"]
        outcomes[method] = outcome
        try:
            if kind not in searches:
                continue
            result, chosen = searches[kind]
            upstream = record["search"][kind]["seconds"]
            if method == "bk" and full is not None:
                outcome, drawings[method] = bk_comparison(outcomes["full"], full, graph)
                outcomes[method] = outcome
                continue
            if method == "bk" and full is None:
                outcome["failure_stage"] = "full_embedding_unavailable"
                continue
            outcome["failure_stage"] = "layer_assignment"
            assignment = chosen.assignment
            assignment_seconds = 0.0
            if method != "no_balance":
                if kind not in balanced:
                    trace = []
                    started = perf_counter()
                    with record_solver(
                        SimpleNamespace(
                            local_license=True, solver_seconds=SOLVER_SECONDS
                        ),
                        trace,
                    ):
                        improved = balance_layers(
                            graph, result.torus_count, result.layer_count
                        )
                    balanced[kind] = improved, perf_counter() - started, trace
                assignment, assignment_seconds, trace = balanced[kind]
                outcome["balance_solver"] = trace
            stats = rank_metrics(
                graph, assignment, result.layer_count, result.torus_count
            )
            if stats["assignment_violations"]:
                raise ValueError(f"assignment violates layer constraints: {stats}")
            upstream += assignment_seconds
            measured, drawing = measure(graph, (result, assignment), method, upstream)
            outcome.pop("failure_stage")
            outcome.update(
                measured,
                assignment=stats,
                balance_seconds=assignment_seconds,
                ranks=list(assignment.node_to_layer.items()),
                wrap_edges=[
                    edge for edge, wraps in assignment.torus_flags.items() if wraps
                ],
            )
            if drawing is not None:
                try:
                    drawings[method] = finish(graph, outcome, drawing)
                except Exception:
                    outcome["failure_stage"] = "geometry"
                    raise
            if method == "full":
                full = drawing
        except Exception as error:
            outcome.update(
                status="error", error_type=type(error).__name__, error=str(error)
            )
    return record, drawings


def summarize(records):
    audits = []
    for row in records:
        searches = row["search"]
        if "linear" not in searches:
            continue
        binary, linear = searches["binary"], searches["linear"]
        keys = ("layers", "rank_wrap_edges")
        selected = [
            tuple(s["selected"][k] for k in keys) if s.get("selected") else None
            for s in (binary, linear)
        ]
        audits.append(
            {
                "case": row["case"],
                "binary": selected[0],
                "linear": selected[1],
                "match": selected[0] is not None and selected[0] == selected[1],
                "decided": all(
                    s.get("all_trials_decided", False) for s in (binary, linear)
                ),
                "binary_calls": binary.get("calls"),
                "linear_calls": linear.get("calls"),
                "binary_seconds": binary.get("seconds"),
                "linear_seconds": linear.get("seconds"),
            }
        )
    summary = {}
    for method in CONFIGS:
        rows = [r["outcomes"] for r in records if method in r["outcomes"]]
        reference = "bk" if method == "no_dp_bk" else "full"
        pairs = [
            (row[reference], row[method])
            for row in rows
            if row[reference]["status"] == row[method]["status"] == "ok"
        ]
        comparisons = {}
        for section in ("assignment", "final"):
            if not pairs:
                continue
            for key in pairs[0][0][section]:
                deltas = [b[section][key] - a[section][key] for a, b in pairs]
                comparisons[section + "." + key] = delta_summary(deltas)
        if pairs:
            comparisons["pipeline_seconds"] = delta_summary(
                [b["pipeline_seconds"] - a["pipeline_seconds"] for a, b in pairs]
            )
        summary[method] = {
            "attempted": len(rows),
            "completed": sum(row[method]["status"] == "ok" for row in rows),
            "reference": reference,
            "paired": len(pairs),
            "deltas": comparisons,
        }
    transitions = {
        "search": [
            metric_pair(row["search"]["binary"], "upper", "selected") for row in records
        ],
        "balance": [
            (
                row["search"]["binary"].get("selected"),
                row["outcomes"]["full"].get("assignment"),
            )
            for row in records
        ],
        "sifting": [
            metric_pair(attempt, "sifting_before", "boundary_before")
            for row in records
            for attempt in row["outcomes"]["full"].get("attempts", [])[:1]
        ],
        "boundary": [
            metric_pair(attempt, "boundary_before", "boundary_after")
            for row in records
            for attempt in row["outcomes"]["full"].get("attempts", [])[:1]
        ],
        "coordinates": [
            metric_pair(row["outcomes"]["full"], "coordinate_before", "final")
            for row in records
        ],
    }
    stages = {}
    for stage, rows in transitions.items():
        pairs = [
            (before, after)
            for before, after in rows
            if before is not None and after is not None
        ]
        keys = set(pairs[0][0]) & set(pairs[0][1]) if pairs else set()
        stages[stage] = {
            "paired": len(pairs),
            "deltas": {
                key: delta_summary(
                    [after[key] - before[key] for before, after in pairs]
                )
                for key in sorted(keys)
            },
        }
    failures = [
        {
            "case": row["case"],
            "condition": method,
            **{
                key: v
                for key, v in outcome.items()
                if key in ("status", "failure_stage", "error_type", "error")
            },
        }
        for row in records
        for method, outcome in row["outcomes"].items()
        if outcome["status"] != "ok"
    ]
    return {
        "conditions": summary,
        "search_audit": audits,
        "full_stage_deltas": stages,
        "failures": failures,
    }


def metric_pair(record, before, after):
    return record.get(before), record.get(after)


def delta_summary(deltas):
    return {
        "median": median(deltas),
        "lower": sum(d < -1e-7 for d in deltas),
        "higher": sum(d > 1e-7 for d in deltas),
        "min": min(deltas),
        "max": max(deltas),
    }


def example_cases(records):
    for reference, method, key in (
        ("full", "no_sifting", "geometric_crossings"),
        ("full", "no_dp", "y_seam_events"),
        ("bk", "no_dp_bk", "y_seam_events"),
        ("full", "bk", "total_edge_length"),
        ("full", "no_balance", "fundamental_area"),
    ):
        eligible = [
            row
            for row in records
            if all(
                row["outcomes"][variant]["status"] == "ok"
                for variant in (reference, method)
            )
        ]
        if not eligible:
            continue

        def difference(row):
            outcomes = row["outcomes"]
            return outcomes[method]["final"][key] - outcomes[reference]["final"][key]

        yield (
            (min if method == "bk" else max)(eligible, key=difference),
            reference,
            method,
            key,
        )


def examples(output, records, drawings):
    # Show each case in landscape while using the same x/y scales for its variants.
    selections = list(example_cases(records))
    tallest = {}
    for case, reference, method, _ in selections:
        name = case["case"]
        tallest[name] = max(
            tallest.get(name, 0),
            *(drawings[name][v][2].period for v in (reference, method)),
        )
    y_inches = 0.13
    for case, reference, method, key in selections:
        name = case["case"]
        panels = []
        for variant in (reference, method):
            path = output / f"{name}_{variant}.png"
            if not path.exists():
                graph, crossing, coordinates = drawings[name][variant]
                x_inches = max(
                    0.35, 1.25 * tallest[name] * y_inches / len(graph.layers)
                )
                options = DrawingOptions(
                    dpi=120,
                    node_size=49,
                    font_size=4.5,
                    edge_width=0.45,
                    figsize=(
                        x_inches * len(graph.layers),
                        y_inches * coordinates.period,
                    ),
                    display_aspect=y_inches / x_inches,
                )
                image = create_context_image(
                    graph, crossing, coordinates, options=options
                )
                width, height = image.width // 2, image.height // 2
                x, y = (width + 1) // 2, (height + 1) // 2
                band = round(0.3 * options.dpi)
                image.crop(
                    (
                        max(0, x - band),
                        max(0, y - band),
                        min(image.width, x + width + band),
                        min(image.height, y + height + band),
                    )
                ).save(path)
            value = case["outcomes"][variant]["final"][key]
            panels.append(
                (load_panel(path), f"{name} | {variant}\n{key} = {value:.2f}")
            )
        save_comparison(output / f"compare_{method}.png", panels, vertical=True)


def replay_examples(records):
    """Reconstruct only the figure inputs from saved assignments, without a solver."""
    drawings = {}
    for row, reference, method, _ in example_cases(records):
        graph = Graph(
            tuple(row["graph"]["nodes"]), tuple(map(tuple, row["graph"]["edges"]))
        )
        cached = drawings.setdefault(row["case"], {})
        outcomes = row["outcomes"]
        for variant in (reference, method):
            if variant in cached:
                continue
            saved = outcomes[variant]
            if variant == "bk" and "full" in cached:
                sub, embedding, _ = cached["full"]
                coordinates = pipeline.assign_coordinates(
                    sub, embedding, method="brandes_koepf"
                )
            else:
                ranks = dict(saved["ranks"])
                wraps = set(map(tuple, saved["wrap_edges"]))
                assignment = LayerAssignmentResult(
                    ranks, {edge: edge in wraps for edge in graph.edges}, 0
                )
                stats = saved["assignment"]
                found = search.LayerSearchResult(
                    stats["layers"], stats["rank_wrap_edges"], 0
                )
                # Reuse full's boundary constraints and fallback when replaying BK.
                config = CONFIGS["full" if variant == "bk" else variant]
                with patch.object(
                    pipeline, "assign_layers", lambda *_: (found, assignment)
                ):
                    result = pipeline.run_pipeline(graph, config)
                if result is None:
                    raise ValueError(f"Cannot replay {row['case']} | {variant}")
                sub, embedding, coordinates = (
                    result.subdivided,
                    result.crossing,
                    result.coordinates,
                )
                if variant == "bk":
                    coordinates = pipeline.assign_coordinates(
                        sub, embedding, method="brandes_koepf"
                    )
            paths, _ = subdivision_metrics(graph, sub)
            actual = geometry(sub, paths, embedding, coordinates)
            if any(
                not math.isclose(actual[key], value, rel_tol=1e-9, abs_tol=1e-7)
                for key, value in saved["final"].items()
            ):
                raise ValueError(
                    f"Figure metrics differ from saved data: {row['case']} | {variant}"
                )
            cached[variant] = sub, embedding, coordinates
            print(f"Verified figure metrics: {row['case']} | {variant}", flush=True)
    return drawings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument(
        "--render-from",
        type=Path,
        metavar="MEASUREMENTS",
        help="Rebuild only the example PNGs from a measurements.jsonl file",
    )
    args = parser.parse_args()
    if args.render_from:
        with args.render_from.open() as stream:
            records = [json.loads(line) for line in stream]
        args.output.mkdir(parents=True)
        examples(args.output, records, replay_examples(records))
        return
    inputs = load_inputs()
    if args.smoke:
        inputs = [r for r in inputs if r["case"] in ("ws-12-17-ring", "sampson-time-1")]
    args.output.mkdir(parents=True)
    write_json(
        args.output / "settings.json",
        {
            "configurations": {key: asdict(config) for key, config in CONFIGS.items()},
            "solver_seconds": SOLVER_SECONDS,
            "solver_threads": 1,
            "solver_seed": 0,
            "post_layering_seconds": BUDGET,
            "license": "local restricted",
            "python": platform.python_version(),
            "gurobi": gurobi.version(),
            "platform": platform.platform(),
            "input_count": len(inputs),
            "smoke": args.smoke,
        },
    )
    records, drawings = [], {}
    with (args.output / "measurements.jsonl").open("w") as stream:
        for row in inputs:
            record, drawings[row["case"]] = run_case(row)
            records.append(record)
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
            stream.flush()
            print(
                row["case"],
                {k: v["status"] for k, v in record["outcomes"].items()},
                flush=True,
            )
    write_json(args.output / "summary.json", summarize(records))
    examples(args.output, records, drawings)


if __name__ == "__main__":
    main()

"""Compare two span objectives on matched torus inputs with a shared MIP start."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import ExitStack, contextmanager, nullcontext
from csv import DictWriter
from dataclasses import asdict
from hashlib import sha256
from itertools import pairwise, product
import json
from math import ceil
import os
from pathlib import Path
import platform
from random import Random
import signal
from statistics import median, pvariance
from subprocess import check_output
from time import perf_counter
from typing import cast
from unittest.mock import patch

from gurobipy import GRB, GurobiError, gurobi
import networkx as nx

from run_torus_study import append, source_fingerprint
from torus_layout import pipeline
from torus_layout.crossing import count_crossings
from torus_layout.drawing import DrawingOptions
from torus_layout.layering import balance_layers, minimize_wraps, search
from torus_layout.layering.balance import diff, diff_square
from torus_layout.layering.lib.solver import create_gurobi_env, use_local_license
from torus_layout.models import (
    Graph,
    LayerAssignmentResult,
    LayerSearchResult,
    PipelineConfig,
    PipelineResult,
)
from torus_study.drawing import save_comparison, torus_panel
from torus_study.geometry import route_metrics, torus_routes
from torus_study.inputs import Case, generate, public_cases
from torus_study.stages import (
    assignment_metrics,
    coordinate_metrics,
    record_solver,
    subdivision_metrics,
)


METHODS = ("diff", "diff_square")
MODELS = (diff, diff_square)
FAMILIES = ("dag", "random", "scc_chain", "ws_ring", "ws_random", "eulerian", "hub")
CONFIG = PipelineConfig()
ASSIGNMENT_METRICS = (
    "span_sum",
    "span_square_sum",
    "span_variance",
    "span_p95",
    "max_span",
    "predicted_dummies",
    "layer_max_size",
    "layer_size_variance",
    "allocation_seconds",
)
DRAWING_METRICS = (
    "geometric_crossings",
    "bends",
    "fundamental_area",
    "y_seam_edges",
    "total_edge_length",
    "max_edge_length",
    "layout_seconds",
    "pipeline_seconds",
)


class LayoutTimeout(Exception):
    pass


@contextmanager
def time_limit(seconds):
    def on_timeout(*_):
        raise LayoutTimeout()

    previous = signal.signal(signal.SIGALRM, on_timeout)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def bench_inputs():
    root = Path("output/torus_experiment_20261120/benchmark_sources/raw")
    for family in ("att", "dagmar", "rome"):
        cases, _ = public_cases(root / family, family)
        for n in (12, 20):
            candidates = sorted(
                (case for case in cases if len(case.graph.nodes) == n),
                key=lambda case: case.id,
            )
            if len(candidates) < 2:
                raise ValueError(f"{family} lacks two archived inputs of order {n}")
            for case in candidates[:2]:
                yield {**case.manifest(), "cohort": "benchmark"}


def synthetic_case(family, n, density, replicate):
    seed = 612_000 + 100 * n + 10 * density + replicate
    rng = Random(seed)
    identifier = f"{family}-{n}-{density}-{replicate}"
    nodes = tuple(range(n))
    if family in ("ws_ring", "ws_random"):
        ring = generate("watts_strogatz", n, density, seed).graph
        edges = ring.edges
        if family == "ws_random":
            edges = tuple(
                (u, v) if rng.randrange(2) else (v, u)
                for u, v in sorted(tuple(sorted(edge)) for edge in edges)
            )
    elif family == "eulerian":
        steps = [1, *rng.sample(range(2, n), density - 1)]
        edges = tuple((u, (u + step) % n) for u in nodes for step in steps)
    elif family == "hub":
        ring = {(u, (u + 1) % n) for u in nodes}
        hubs = set(rng.sample(nodes, 3))
        candidates = [
            (u, v)
            for u in nodes
            for v in nodes
            if u != v and (u, v) not in ring and (u in hubs or v in hubs)
        ]
        edges = tuple(sorted(ring | set(rng.sample(candidates, n * (density - 1)))))
    else:
        edges = generate(family, n, density, seed).graph.edges
    if family in ("eulerian", "hub"):
        labels = list(nodes)
        rng.shuffle(labels)
        edges = tuple(
            (labels[u], labels[v]) for u, v in cast(tuple[tuple[int, int], ...], edges)
        )
    case = Case(identifier, family, seed, Graph(nodes, edges))
    return {**case.manifest(), "cohort": "synthetic", "nominal_edges_per_node": density}


def read_jsonl(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def write_csv(path, rows):
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", encoding="utf-8", newline="") as stream:
        if fields:
            writer = DictWriter(stream, fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


def inputs(args):
    if args.input_manifest:
        cases = read_jsonl(args.input_manifest)
    else:
        cases = [
            synthetic_case(*condition)
            for condition in product(FAMILIES, (20, 40, 70), (2, 4), range(2))
        ]
        real = Path("output/torus_goal_20261126/public/inputs.jsonl")
        cases += [{**row, "cohort": "real"} for row in read_jsonl(real)]
        cases += list(bench_inputs())
    if args.smoke:
        by_id = {case["id"]: case for case in cases}
        cases = [
            by_id[name]
            for name in (
                "dag-20-2-0",
                "ws_random-20-2-0",
                "eulerian-20-4-0",
                "sampson-time-1",
            )
        ]
    return cases


def to_graph(case):
    return Graph(
        tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
    )


def assignment_snapshot(assignment):
    return {
        "ranks": list(assignment.node_to_layer.items()),
        "wrap_edges": [edge for edge, wraps in assignment.torus_flags.items() if wraps],
    }


def assignment_stats(graph, assignment, layers, wraps):
    metrics = assignment_metrics(graph, assignment, layers, wraps)
    if metrics["assignment_violations"]:
        raise ValueError("assignment violates the shared layer or wrap constraints")
    ranks, flags = assignment.node_to_layer, assignment.torus_flags
    spans = sorted(ranks[v] - ranks[u] + layers * flags[u, v] for u, v in graph.edges)
    return {
        **metrics,
        "span_p95": spans[ceil(0.95 * len(spans)) - 1],
        "span_variance": pvariance(spans),
    }


def search_once(graph, args, trace):
    captured = {}
    with record_solver(
        argparse.Namespace(
            local_license=args.local_license, solver_seconds=args.search_seconds
        ),
        trace,
    ):
        solve = search.solve_fixed_layers

        def capture(nodes, edges, layer_count, *extra):
            trial = solve(nodes, edges, layer_count, *extra)
            captured[layer_count] = trial
            return trial

        with patch.object(search, "solve_fixed_layers", capture):
            result = search.find_minimum_configuration(graph)
    if result.layer_count is None:
        return result, None, False
    target = cast(int, result.torus_count)
    upper = trace[0]
    target_proven = (
        upper["status"] == GRB.OPTIMAL or upper.get("bound", -1) > target - 1 + 1e-6
    )
    layers_proven = result.layer_count == 1 or any(
        row["candidate_layers"] == result.layer_count - 1
        and (row["status"] == GRB.INFEASIBLE or row.get("bound", -1) > target + 1e-6)
        for row in trace
    )
    return (
        result,
        captured[result.layer_count].assignment,
        target_proven and layers_proven,
    )


@contextmanager
def shared_environment(local):
    with use_local_license(local), create_gurobi_env() as env, ExitStack() as stack:
        for module in (minimize_wraps, *MODELS):
            stack.enter_context(
                patch.object(module, "create_gurobi_env", return_value=nullcontext(env))
            )
        yield


def integer_objective_certified(record):
    objective, bound = record.get("objective"), record.get("bound")
    return (
        objective is not None
        and bound is not None
        and bound > round(objective) - 1 + 1e-6
    )


def solve_balance(graph, configuration, seed, method, args):
    module = MODELS[METHODS.index(method)]
    add_constraints = module.add_layer_variables_and_constraints

    def seeded_constraints(model, nodes, edges, *parameters, **options):
        ranks, wraps = add_constraints(model, nodes, edges, *parameters, **options)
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

    trace = []
    started = perf_counter()
    try:
        with (
            record_solver(
                argparse.Namespace(
                    local_license=args.local_license,
                    solver_seconds=args.allocation_seconds,
                ),
                trace,
            ),
            patch.object(
                module, "add_layer_variables_and_constraints", seeded_constraints
            ),
        ):
            assignment = balance_layers(
                graph, configuration.torus_count, configuration.layer_count, method
            )
    except GurobiError as error:
        status = (
            "model_size_limit"
            if error.errno == GRB.Error.SIZE_LIMIT_EXCEEDED
            else "solver_error"
        )
        return {
            "allocation_status": status,
            "solver_errno": error.errno,
            "solver": trace,
        }, None
    elapsed = perf_counter() - started
    row = {"allocation_seconds": elapsed, "solver": trace}
    if not assignment.node_to_layer:
        return {**row, "allocation_status": "no_incumbent"}, None
    metrics = assignment_stats(
        graph, assignment, configuration.layer_count, configuration.torus_count
    )
    last = trace[-1]
    certified = integer_objective_certified(last)
    objective_field = "span_sum" if method == "diff" else "span_square_sum"
    if abs(last["objective"] - metrics[objective_field]) > 1e-5:
        raise ValueError("solver objective differs from the returned ranks")
    return {
        **row,
        **metrics,
        "allocation_status": "ok",
        "allocation_certified": certified,
        "assignment": assignment_snapshot(assignment),
    }, assignment


def draw(graph, configuration, assignment, dummies, budget):
    stage = "pipeline"
    pipeline_started = perf_counter()
    try:
        with (
            time_limit(budget),
            patch.object(
                pipeline, "assign_layers", return_value=(configuration, assignment)
            ),
        ):
            result = cast(PipelineResult, pipeline.run_pipeline(graph, CONFIG))
            layout_seconds = perf_counter() - pipeline_started
            stage = "geometry"
            paths, subdivision = subdivision_metrics(graph, result.subdivided)
            if (
                subdivision["unit_span_violations"]
                or subdivision["dummy_nodes"] != dummies
            ):
                raise RuntimeError(
                    "subdivision differs from predicted dummy count or unit span"
                )
            health = coordinate_metrics(
                result.subdivided, result.crossing, result.coordinates
            )
            if any(
                value for key, value in health.items() if key.endswith("violations")
            ):
                raise RuntimeError("layout coordinate constraints violated")
            routes, bounds = torus_routes(
                paths, result.subdivided, result.crossing, result.coordinates
            )
            if {route.edge for route in routes if route.x_wraps} != {
                edge for edge, flag in assignment.torus_flags.items() if flag
            }:
                raise RuntimeError("horizontal seam edges differ from the assignment")
            if any(b[0] <= a[0] for route in routes for a, b in pairwise(route.points)):
                raise RuntimeError("edge reverses along the hierarchy")
            measures = route_metrics(routes, bounds)
            measures["embedding_crossings"] = count_crossings(
                result.subdivided, result.crossing
            )
    except LayoutTimeout:
        return {
            "drawing_status": "timeout",
            "drawing_stop_stage": stage,
            "drawing_attempt_seconds": perf_counter() - pipeline_started,
        }, None
    except ValueError as error:
        return {
            "drawing_status": "error",
            "drawing_stop_stage": stage,
            "drawing_attempt_seconds": perf_counter() - pipeline_started,
            "drawing_detail": str(error),
        }, None
    return {
        **subdivision,
        **measures,
        "drawing_status": "ok",
        "layout_seconds": layout_seconds,
        "drawing_attempt_seconds": perf_counter() - pipeline_started,
        "seam_method": result.seam_method_used,
    }, result


def evaluate(case, args, index):
    graph = to_graph(case)
    trace = []
    order = METHODS if index % 2 == 0 else METHODS[::-1]
    record = {
        "case": case["id"],
        "cohort": case["cohort"],
        "family": case["family"],
        "nodes": case["nodes"],
        "edges": case["edges"],
        "edges_per_node": case["edges"] / case["nodes"],
        "scc_count": case["scc_count"],
        "largest_scc_fraction": case["largest_scc_fraction"],
        "has_cycle": case["cyclic_node_fraction"] > 0,
        "balanced_degrees": case["in_degrees"] == case["out_degrees"],
        "method_order": order,
        "search_solver": trace,
        "methods": {},
    }
    try:
        with shared_environment(args.local_license):
            configuration, seed, certified = search_once(graph, args, trace)
            record.update(
                search_seconds=configuration.runtime,
                search_certified=certified,
                L=configuration.layer_count,
                T=configuration.torus_count,
                search_status="ok" if seed else "no_incumbent",
            )
            if seed is None:
                return record
            seed_metrics = assignment_stats(
                graph, seed, configuration.layer_count, configuration.torus_count
            )
            record["search_assignment"] = assignment_snapshot(seed)
            record["search_span_sum"] = seed_metrics["span_sum"]
            record["search_span_square_sum"] = seed_metrics["span_square_sum"]
            for method in order:
                row, assignment = solve_balance(
                    graph, configuration, seed, method, args
                )
                record["methods"][method] = row
                if assignment is not None:
                    stats, _ = draw(
                        graph,
                        configuration,
                        assignment,
                        row["predicted_dummies"],
                        args.layout_seconds,
                    )
                    row.update(stats)
                    if stats["drawing_status"] == "ok":
                        row["pipeline_seconds"] = (
                            row["allocation_seconds"] + row["layout_seconds"]
                        )
    except GurobiError as error:
        if record["methods"]:
            raise
        record.update(search_status="solver_error", solver_errno=error.errno)

    a, b = (record["methods"].get(method, {}) for method in METHODS)
    if a.get("allocation_status") == b.get("allocation_status") == "ok":
        if record["balanced_degrees"] and (
            a["span_sum"] != record["L"] * record["T"] or a["span_sum"] != b["span_sum"]
        ):
            raise RuntimeError("balanced-degree span identity failed")
        if a["allocation_certified"] and a["span_sum"] > b["span_sum"]:
            raise RuntimeError(
                "certified linear objective is worse than a feasible alternative"
            )
        if b["allocation_certified"] and b["span_square_sum"] > a["span_square_sum"]:
            raise RuntimeError(
                "certified square objective is worse than a feasible alternative"
            )
    return record


def group_records(records):
    buckets = defaultdict(list)
    for record in records:
        keys = [
            ("all", "all"),
            ("cohort", record["cohort"]),
            ("family", record["family"]),
            ("nodes", record["nodes"]),
            ("has_cycle", record["has_cycle"]),
        ]
        if record["cohort"] == "synthetic":
            keys.append(("synthetic_density", record["edges_per_node"]))
        for key in keys:
            buckets[key].append(record)
    return buckets


def summarize(records):
    flat, completion, paired = [], [], []
    for record in records:
        base = {
            key: value
            for key, value in record.items()
            if not isinstance(value, (list, dict, tuple))
        }
        for method in METHODS:
            row = record["methods"].get(method, {})
            stats = {
                key: value
                for key, value in row.items()
                if not isinstance(value, (list, dict))
            }
            flat.append(
                {
                    **base,
                    "method": method,
                    "allocation_status": "not_run",
                    "drawing_status": "not_run",
                    **stats,
                }
            )
    for (group, value), rows in group_records(records).items():
        for method in METHODS:
            method_rows = [row["methods"].get(method, {}) for row in rows]
            balance_counts = Counter(
                r.get("allocation_status", "not_run") for r in method_rows
            )
            drawing_counts = Counter(
                r.get("drawing_status", "not_run") for r in method_rows
            )
            completion.append(
                {
                    "group": group,
                    "value": value,
                    "method": method,
                    "attempted": len(rows),
                    "search_ok": sum(r["search_status"] == "ok" for r in rows),
                    "search_certified": sum(
                        r.get("search_certified", False) for r in rows
                    ),
                    "allocation_ok": balance_counts["ok"],
                    "allocation_certified": sum(
                        r.get("allocation_certified", False) for r in method_rows
                    ),
                    "drawing_ok": drawing_counts["ok"],
                    "allocation_statuses": dict(balance_counts),
                    "drawing_statuses": dict(drawing_counts),
                }
            )
        for subset in ("available", "both_certified"):
            pairs = [
                (row["methods"].get("diff", {}), row["methods"].get("diff_square", {}))
                for row in rows
            ]
            pairs = [
                (a, b)
                for a, b in pairs
                if a.get("allocation_status") == b.get("allocation_status") == "ok"
            ]
            if subset == "both_certified":
                pairs = [
                    (a, b)
                    for a, b in pairs
                    if a.get("allocation_certified") and b.get("allocation_certified")
                ]
            for field in (*ASSIGNMENT_METRICS, *DRAWING_METRICS):
                usable = [
                    (a[field], b[field]) for a, b in pairs if field in a and field in b
                ]
                diffs = [b - a for a, b in usable]
                if diffs:
                    lower = sum(d < -1e-8 for d in diffs)
                    higher = sum(d > 1e-8 for d in diffs)
                    relative = [(b - a) / a * 100 for a, b in usable if a != 0]
                    paired.append(
                        {
                            "group": group,
                            "value": value,
                            "subset": subset,
                            "metric": field,
                            "pairs": len(diffs),
                            "lower": lower,
                            "equal": len(diffs) - lower - higher,
                            "higher": higher,
                            "median_delta": median(diffs),
                            "median_percent_when_diff_nonzero": median(relative)
                            if relative
                            else None,
                        }
                    )
    return flat, completion, paired


def draw_examples(cases, records, directory, budget):
    available = [
        r
        for r in records
        if r["nodes"] <= 24
        and all(
            r["methods"].get(method, {}).get("drawing_status") == "ok"
            for method in METHODS
        )
    ]

    def delta(record, field):
        a, b = (record["methods"][method][field] for method in METHODS)
        return b - a

    selections = []
    for name, condition in (
        ("crossings_decrease", lambda d: d < 0),
        ("crossings_increase", lambda d: d > 0),
    ):
        candidates = [
            record
            for record in available
            if delta(record, "span_p95") < 0
            and condition(delta(record, "geometric_crossings"))
        ]
        if candidates:
            selections.append(
                (
                    name,
                    max(candidates, key=lambda r: abs(delta(r, "geometric_crossings"))),
                )
            )
    candidates = [
        record
        for record in available
        if record["balanced_degrees"] and delta(record, "max_span") < 0
    ]
    if candidates:
        selections.append(
            ("same_dummies", max(candidates, key=lambda r: -delta(r, "max_span")))
        )
    if not selections and available:
        selections.append(("matched_example", available[0]))

    case_by_id = {case["id"]: case for case in cases}
    examples = []
    for name, record in selections:
        graph = to_graph(case_by_id[record["case"]])
        panels = []
        for method in METHODS:
            row = record["methods"][method]
            stored = row["assignment"]
            flags = set(map(tuple, stored["wrap_edges"]))
            assignment = LayerAssignmentResult(
                dict(stored["ranks"]), {edge: edge in flags for edge in graph.edges}, 0
            )
            configuration = LayerSearchResult(record["L"], record["T"], 0)
            replay, result = draw(
                graph,
                configuration,
                assignment,
                row["predicted_dummies"],
                max(20, budget),
            )
            for field in (
                "dummy_nodes",
                "geometric_crossings",
                "bends",
                "y_seam_edges",
                "fundamental_area",
            ):
                if replay.get(field) != row[field]:
                    raise RuntimeError(
                        f"{record['case']}: {method} replay differs for {field}"
                    )
            assert result is not None
            image = torus_panel(
                result.subdivided,
                result.crossing,
                result.coordinates,
                options=DrawingOptions(dpi=150, node_size=150, font_size=7),
                inches_per_unit=0.26,
            )
            caption = (
                f"{method}   |   dummies {row['dummy_nodes']}   |   p95 {row['span_p95']}   |   "
                f"max {row['max_span']}\nCrossings {row['geometric_crossings']}   |   bends {row['bends']}"
            )
            panels.append((image, caption))
        filename = f"{name}.png"
        save_comparison(
            directory / filename,
            panels,
            vertical=True,
            title=f"{record['case']}   |   L={record['L']}, T={record['T']}",
        )
        examples.append({"case": record["case"], "figure": filename})
    write_csv(directory / "figures.csv", examples)


def save_summary(directory, cases, records, budget):
    results, completion, paired = summarize(records)
    write_csv(directory / "results.csv", results)
    write_csv(directory / "completion.csv", completion)
    write_csv(directory / "paired.csv", paired)
    draw_examples(cases, records, directory, budget)


def resummarize(directory):
    cases = read_jsonl(directory / "inputs.jsonl")
    measurements = {
        row["case"]: row for row in read_jsonl(directory / "measurements.jsonl")
    }
    if set(measurements) != {case["id"] for case in cases}:
        raise ValueError("resummarization requires a measurement for every input")
    for record in measurements.values():
        for row in record["methods"].values():
            if row.get("allocation_status") == "ok":
                row["allocation_certified"] = integer_objective_certified(
                    row["solver"][-1]
                )
    with (directory / "measurements.jsonl").open("w", encoding="utf-8") as stream:
        for row in measurements.values():
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    settings_path = directory / "settings.json"
    settings = json.loads(settings_path.read_text())
    settings["summary_script_sha256"] = sha256(Path(__file__).read_bytes()).hexdigest()
    settings_path.write_text(json.dumps(settings, indent=2) + "\n")
    save_summary(
        directory,
        cases,
        [measurements[case["id"]] for case in cases],
        settings["layout_seconds"],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    destination = parser.add_mutually_exclusive_group(required=True)
    destination.add_argument("--output", type=Path)
    destination.add_argument("--resummarize", type=Path)
    parser.add_argument("--input-manifest", type=Path)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--search-seconds", type=float, default=2)
    parser.add_argument("--allocation-seconds", type=float, default=3)
    parser.add_argument("--layout-seconds", type=float, default=8)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--local-license", action="store_true")
    args = parser.parse_args()
    if args.resummarize:
        resummarize(args.resummarize)
        return
    if (
        min(
            args.jobs, args.search_seconds, args.allocation_seconds, args.layout_seconds
        )
        <= 0
    ):
        parser.error("jobs and all time budgets must be positive")
    cases = inputs(args)
    if not cases or len({case["id"] for case in cases}) != len(cases):
        parser.error(
            "the input manifest must contain at least one input and unique IDs"
        )
    args.output.mkdir(parents=True)
    for case in cases:
        append(args.output / "inputs.jsonl", case)
    settings = {
        key: value
        for key, value in vars(args).items()
        if key not in ("output", "input_manifest", "resummarize")
    }
    settings.update(
        license="local" if args.local_license else "WLS",
        gurobi=gurobi.version(),
        platform=platform.platform(),
        python=platform.python_version(),
        networkx=nx.__version__,
        solver_seed=0,
        solver_threads=1,
        pythonhashseed=os.getenv("PYTHONHASHSEED"),
        warm_start="shared search assignment",
        pipeline=asdict(CONFIG),
        source_sha256=source_fingerprint(),
        experiment_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
        revision=check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
    )
    (args.output / "settings.json").write_text(json.dumps(settings, indent=2) + "\n")
    records = {}
    started = perf_counter()
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(evaluate, case, args, i) for i, case in enumerate(cases)]
        for future in as_completed(futures):
            row = future.result()
            records[row["case"]] = row
            append(args.output / "measurements.jsonl", row)
            states = [
                "/".join(
                    (
                        row["methods"].get(method, {}).get("allocation_status", "-"),
                        row["methods"].get(method, {}).get("drawing_status", "-"),
                    )
                )
                for method in METHODS
            ]
            print(
                f"{len(records):3d}/{len(cases)} {row['case']} {row['search_status']} {' '.join(states)}",
                flush=True,
            )
    ordered = [records[case["id"]] for case in cases]
    save_summary(args.output, cases, ordered, args.layout_seconds)
    print(
        f"Completed {len(ordered)} inputs in {perf_counter() - started:.1f} s",
        flush=True,
    )


if __name__ == "__main__":
    main()

"""Measure the production pipeline and retain the evidence behind its search."""

from collections import Counter
from contextlib import ExitStack, contextmanager
from functools import wraps
from math import hypot, isfinite
from pathlib import Path
from time import perf_counter
import traceback
from unittest.mock import patch

import gurobipy as gp
from gurobipy import GRB

from plot_framework_examples import node_positions
from run_pipeline_ablation import bk_comparison, finish, measure, rank_metrics
from run_torus_study import append
from torus_layout import pipeline
from torus_layout.layering import minimize_wraps, search
from torus_layout.layering.balance import diff_square
from torus_layout.layering.lib.solver import create_gurobi_env, use_local_license

from . import framework
from .geometry import crossing_metrics, torus_routes
from .stages import subdivision_metrics


def disproves(trial, target):
    return trial["status"] == GRB.INFEASIBLE or (
        trial.get("bound") is not None and trial["bound"] > target + 1e-6
    )


def proves_at_most(trial, target):
    return trial.get("objective") is not None and trial["objective"] <= target + 1e-6


def exact_objective(record):
    objective = record.get("objective")
    bound = record.get("bound")
    # Both objectives in this experiment are integer-valued. A bound strictly
    # above the preceding integer proves optimality even at TIME_LIMIT.
    return (
        objective is not None
        and bound is not None
        and bound > round(objective) - 1 + 1e-6
    )


def search_audit(records, n, result):
    trials = [row for row in records if row["kind"] == "search" and row.get("final")]
    if not trials or result is None or result.layer_count is None:
        return {"search_certified": False, "uncertain_search_trials": len(trials)}
    upper = trials[0]
    target = upper.get("objective")
    if target is None or not exact_objective(upper):
        return {"search_certified": False, "uncertain_search_trials": len(trials)}
    uncertain = [
        t["layers"]
        for t in trials
        if not proves_at_most(t, target) and not disproves(t, target)
    ]
    selected = result.layer_count
    lower_disproved = selected == 1 or any(
        t["layers"] == selected - 1 and disproves(t, target) for t in trials
    )
    attained = any(
        t["layers"] == selected and proves_at_most(t, target) for t in trials
    )
    return {
        "search_certified": upper["layers"] == n and attained and lower_disproved,
        "uncertain_search_trials": len(uncertain),
        "uncertain_layers": uncertain,
    }


class SolverTrace:
    def __init__(self, settings, trace_path):
        self.settings = settings
        self.path = trace_path
        self.records = []
        self.candidates = {}
        self.kind = None
        self.layers = None
        self.target = None
        self.upper = True

    def capture(self, solve):
        @wraps(solve)
        def fixed(nodes, edges, layers, *args, **kwargs):
            self.layers = layers
            solved = solve(nodes, edges, layers, *args, **kwargs)
            self.candidates[layers] = solved
            if self.upper:
                self.target = self.records[-1].get("objective")
                self.upper = False
            return solved

        return fixed

    def traced_optimize(self, optimize, kind):
        def measured(model):
            self.kind = kind
            model.Params.Threads = 1
            model.Params.Seed = 0
            for attempt, limit in enumerate(self.settings["limits"], 1):
                model.Params.TimeLimit = limit
                started = perf_counter()
                try:
                    optimize(model)
                except gp.GurobiError as error:
                    append(
                        self.path,
                        {
                            "kind": kind,
                            "layers": self.layers if kind == "search" else None,
                            "errno": error.errno,
                            "model": model.ModelName,
                            "variables": model.NumVars,
                            "constraints": model.NumConstrs,
                        },
                    )
                    raise
                status = model.Status
                row = {
                    "kind": kind,
                    "layers": self.layers if kind == "search" else None,
                    "model": model.ModelName,
                    "status": status,
                    "solutions": model.SolCount,
                    "objective": model.ObjVal if model.SolCount else None,
                    "bound": finite_attr(model, "ObjBound"),
                    "gap": finite_attr(model, "MIPGap"),
                    "seconds": perf_counter() - started,
                    "gurobi_runtime": model.Runtime,
                    "limit": limit,
                    "attempt": attempt,
                    "variables": model.NumVars,
                    "constraints": model.NumConstrs,
                    "nodes_explored": model.NodeCount,
                }
                decided = (
                    exact_objective(row)
                    if kind == "balance" or self.upper
                    else (
                        self.target is not None
                        and (
                            proves_at_most(row, self.target)
                            or disproves(row, self.target)
                        )
                    )
                )
                row["final"] = (
                    decided
                    or status != GRB.TIME_LIMIT
                    or attempt == len(self.settings["limits"])
                )
                self.records.append(row)
                append(self.path, row)
                if row["final"]:
                    break

        return measured

    @contextmanager
    def active(self):
        with use_local_license(self.settings["local_license"]), ExitStack() as stack:
            # All models in the case use the same licensed environment. Each
            # optimize call retains the production model and its parameters.
            self.kind = "license_environment"
            env = stack.enter_context(create_gurobi_env())
            for module, kind in ((minimize_wraps, "search"), (diff_square, "balance")):
                stack.enter_context(
                    patch.object(module, "create_gurobi_env", lambda: borrowed(env))
                )
                stack.enter_context(
                    patch.object(
                        module, "optimize", self.traced_optimize(module.optimize, kind)
                    )
                )
            stack.enter_context(
                patch.object(
                    search,
                    "solve_fixed_layers",
                    self.capture(search.solve_fixed_layers),
                )
            )
            for stage, name in (
                ("subdivision", "insert_dummy_nodes"),
                ("crossing_and_boundary", "reduce_crossings"),
                ("coordinate_assignment", "assign_coordinates"),
            ):
                stack.enter_context(
                    patch.object(
                        pipeline, name, self.track_stage(stage, getattr(pipeline, name))
                    )
                )
            self.kind = "layering"
            yield

    def track_stage(self, stage, function):
        @wraps(function)
        def call(*args, **kwargs):
            self.kind = stage
            return function(*args, **kwargs)

        return call


@contextmanager
def borrowed(value):
    yield value


def finite_attr(model, name):
    try:
        value = getattr(model, name)
    except (AttributeError, gp.GurobiError):
        return None
    return value if isfinite(value) and abs(value) < GRB.INFINITY else None


def failure(error, stage):
    location = traceback.extract_tb(error.__traceback__)[-1]
    row = {
        "status": "implementation_error",
        "stage": stage,
        "error_type": type(error).__name__,
        "location": f"{Path(location.filename).name}:{location.lineno}",
    }
    if isinstance(error, gp.GurobiError):
        license_errors = {
            GRB.Error.NO_LICENSE,
            GRB.Error.SIZE_LIMIT_EXCEEDED,
            GRB.Error.NETWORK,
            GRB.Error.CLOUD,
        }
        row.update(
            errno=error.errno,
            status=(
                "license_or_network_error"
                if error.errno in license_errors
                else "gurobi_error"
            ),
        )
    return row


def no_layout(trace):
    records = [row for row in trace.records if row["final"]]
    if not records:
        return "assignment_missing"
    trial = records[-1]
    if trial["solutions"]:
        return "implementation_error"
    if trial["status"] == GRB.TIME_LIMIT:
        return "solver_timeout_no_incumbent"
    if trial["status"] == GRB.INFEASIBLE:
        return "unexpected_infeasible"
    return "solver_no_incumbent"


def normalized(metrics, edges):
    keys = {
        "reverse_fraction": "reverse_direction_edges",
        "x_seam_fraction": "x_seam_edges",
        "y_seam_fraction": "y_seam_edges",
        "either_seam_fraction": "either_seam_edges",
        "mean_edge_length_frame": "length_per_frame_diagonal",
    }
    return {
        **metrics,
        **{
            field: metrics[source] / edges
            for field, source in keys.items()
            if source in metrics
        },
    }


def torus_metrics(graph, result, timings, report_partial):
    assignment = rank_metrics(
        graph, result.assignment, result.search.layer_count, result.search.torus_count
    )
    paths, subdivision = subdivision_metrics(graph, result.subdivided)
    if assignment["assignment_violations"] or subdivision["unit_span_violations"]:
        raise ValueError("invalid ranking or dummy subdivision")
    routes, bounds = torus_routes(
        paths, result.subdivided, result.crossing, result.coordinates
    )
    route_directions = sum(
        any(b[0] <= a[0] for a, b in zip(route.points, route.points[1:]))
        for route in routes
    )
    if route_directions:
        raise ValueError("an original edge does not advance through all layers")
    from torus_layout.crossing.api import count_crossings

    partial = normalized(
        {
            **timings,
            **assignment,
            **subdivision,
            **framework.completed_metrics(routes, bounds, geometry=False),
            "reverse_direction_edges": route_directions,
            "same_rank_edges": 0,
            "reduce_crossings_seconds": result.crossing_time,
            "assign_coordinates_seconds": result.coordinate_time,
            "seam_method_used": result.seam_method_used,
        },
        len(graph.edges),
    )
    report_partial(partial)
    return {
        **partial,
        **crossing_metrics(routes, bounds),
        "embedding_crossings": count_crossings(result.subdivided, result.crossing),
    }


def run_torus(graph, case, settings, path, emit):
    trace = SolverTrace(settings, path)
    stage = "layering"
    try:
        start = perf_counter()
        with trace.active():
            license_wall = perf_counter() - start
            result, timings = framework.measured_torus(graph)
        if result is None:
            emit("torus", {"status": no_layout(trace), "stage": trace.kind})
            return
        balance = [
            row for row in trace.records if row["kind"] == "balance" and row["final"]
        ]
        audit = search_audit(trace.records, len(graph.nodes), result.search)
        audit["balance_certified"] = bool(balance and exact_objective(balance[-1]))
        audit["certified"] = audit["search_certified"] and audit["balance_certified"]
        clocks = {
            **timings,
            "license_wall_seconds": license_wall,
            "layout_seconds": timings["layout_seconds"] + license_wall,
        }
        stage = "geometry"
        # The checkpoint distinguishes a valid pipeline return and a geometry evaluation timeout.
        append(
            path,
            {
                "kind": "pipeline_complete",
                "layout_seconds": clocks["layout_seconds"],
                "layers": result.search.layer_count,
                "dummy_nodes": len(result.subdivided.graph.nodes) - len(graph.nodes),
                **audit,
            },
        )
        metrics = torus_metrics(
            graph,
            result,
            clocks,
            lambda partial: append(
                path, {"kind": "geometry_started", **audit, **partial}
            ),
        )
        drawing = {}
        if len(graph.nodes) <= 50:
            drawing = {
                "ranks": list(result.assignment.node_to_layer.items()),
                "wrap_edges": [
                    edge for edge, flag in result.assignment.torus_flags.items() if flag
                ],
            }
        emit("torus", {"status": "ok", **audit, **metrics, **drawing})
    except Exception as error:
        emit("torus", failure(error, trace.kind if stage == "layering" else stage))
        return
    if case["ablation"]:
        run_ablation(graph, result, trace, clocks, emit)
    if case["cohort"] in {"smoke", "oracle"}:
        run_oracle(graph, result.search, settings, path, emit)


def run_oracle(graph, binary, settings, path, emit):
    trace = SolverTrace(settings, path.with_suffix(".oracle.jsonl"))
    nodes, edges = list(graph.nodes), list(set(graph.edges))
    start = perf_counter()
    try:
        with trace.active():
            upper = search.solve_fixed_layers(nodes, edges, len(nodes))
            target = upper.torus_count
            selected = None
            uncertain = False
            for layers in range(1, len(nodes) + 1):
                if target is None:
                    break
                candidate = search.solve_fixed_layers(nodes, edges, layers)
                record = trace.records[-1]
                if (
                    candidate.torus_count is not None
                    and candidate.torus_count <= target
                ):
                    selected = layers
                    break
                uncertain |= not disproves(record, target)
        proof = bool(selected and exact_objective(trace.records[0]) and not uncertain)
        emit(
            "linear_search",
            {
                "status": "ok" if selected else "undecided",
                "layers": selected,
                "torus_count": target,
                "matches": (selected, target)
                == (binary.layer_count, binary.torus_count),
                "certified": proof,
                "solver_calls": sum(r.get("final", False) for r in trace.records),
                "search_seconds": perf_counter() - start,
            },
        )
    except Exception as error:
        emit("linear_search", failure(error, trace.kind))


def run_ablation(graph, full, trace, timings, emit):
    chosen = trace.candidates[full.search.layer_count].assignment
    layer_seconds = timings["assign_layers_seconds"]
    search_seconds = timings["find_minimum_configuration_seconds"]
    measured_full = None
    for method in ("full", "no_balance", "no_sifting", "no_dp", "bk"):
        try:
            if method == "bk":
                if measured_full is None:
                    raise RuntimeError("the full ablation did not produce a layout")
                full_record, instrumented_full = measured_full
                stats, _ = bk_comparison(full_record, instrumented_full, graph)
            else:
                assignment = chosen if method == "no_balance" else full.assignment
                upstream = search_seconds if method == "no_balance" else layer_seconds
                stats, result = measure(
                    graph, (full.search, assignment), method, upstream
                )
                if result is None:
                    emit(method, stats)
                    continue
                stats["assignment"] = rank_metrics(
                    graph, assignment, full.search.layer_count, full.search.torus_count
                )
                finish(graph, stats, result)
                if method == "full":
                    measured_full = stats, result
            emit(method, stats)
        except Exception as error:
            emit(method, failure(error, "ablation"))


def run_baseline(method, graph, case, settings, path, emit):
    def checkpoint(metrics):
        append(path, {"kind": "geometry_started", **normalized(metrics, case["edges"])})

    try:
        if method == "dot":
            metrics, (routes, _) = framework.graphviz(
                graph, settings["dot"], settings["dot_seconds"], measure_geometry=False
            )
            metrics["occupied_layers"] = len(
                {x for x, _ in node_positions(routes, None).values()}
            )
            metrics["layers"] = metrics["occupied_layers"]
            metrics.update(framework.completed_metrics(routes, geometry=False))
            checkpoint(metrics)
            metrics.update(crossing_metrics(routes, None))
        else:
            metrics, (routes, _) = measured_radial(graph, checkpoint)
        if Counter(route.edge for route in routes) != Counter(graph.edges):
            raise ValueError("baseline changed original directed edge set")
        emit(method, {"status": "ok", **normalized(metrics, case["edges"])})
    except Exception as error:
        from subprocess import TimeoutExpired

        row = failure(error, method)
        if isinstance(error, TimeoutExpired):
            row["status"] = "tool_timeout"
        emit(method, row)


def measured_radial(graph, checkpoint):
    """Reuse the baseline evaluator and checkpoint metrics before intersection testing."""
    partial = {}
    completed = framework.completed_metrics
    timed = framework.attempt_time
    drawing = framework.radial_drawing_metrics

    def measure_time(*args, **kwargs):
        result, elapsed = timed(*args, **kwargs)
        proper = result[2]
        partial.update(layout_seconds=elapsed, layers=len(proper.layers))
        return result, elapsed

    def collect(routes, *args, **kwargs):
        metrics = completed(routes, *args, **kwargs)
        radii = {
            round(hypot(*point), 8) for point in node_positions(routes, None).values()
        }
        inward = sum(
            hypot(*route.points[-1]) < hypot(*route.points[0]) - 1e-8
            for route in routes
        )
        partial.update(
            metrics, occupied_layers=len(radii), reverse_direction_edges=inward
        )
        return metrics

    def geometry(*args, **kwargs):
        checkpoint(partial)
        return drawing(*args, **kwargs)

    with (
        patch.object(framework, "attempt_time", measure_time),
        patch.object(framework, "completed_metrics", collect),
        patch.object(framework, "radial_drawing_metrics", geometry),
    ):
        metrics, layout = framework.radial_baseline(graph)
    if metrics["reverse_direction_edges"] != partial["reverse_direction_edges"]:
        raise ValueError("radial cycle removal and observed inward edges disagree")
    return {**metrics, "occupied_layers": partial["occupied_layers"]}, layout

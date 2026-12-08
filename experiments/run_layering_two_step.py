"""Measure both production layering steps on matched inputs."""

import argparse
from collections import Counter
import csv
from dataclasses import asdict
from hashlib import sha256
from itertools import product
import json
from math import ceil, sqrt
from pathlib import Path
import platform
import signal
from statistics import median
import subprocess
from time import perf_counter
from collections.abc import Callable
from typing import cast
from unittest.mock import patch

from gurobipy import GRB, gurobi
import networkx as nx

from run_pipeline_ablation import geometry
from run_torus_study import append, bootstrap
from torus_layout import pipeline
from torus_layout.crossing import count_crossings
from torus_layout.layering import balance_layers, search
from torus_layout.layering.minimize_wraps import solve_fixed_layers
from torus_layout.models import LayerSearchResult, PipelineConfig, PipelineResult
from torus_study.inputs import FAMILIES, generate
from torus_study.stages import assignment_metrics, record_solver, subdivision_metrics


METHODS = ("as_found", "diff", "diff_square", "qp", "barycenter", "fixed_diff_square")
DECIDED = (GRB.OPTIMAL, GRB.INFEASIBLE)
CONFIG = PipelineConfig()
DRAW_SECONDS = 30


def pair(layers, wraps):
    return {"layers": layers, "wrap_edges": wraps}


def fixed(graph, layers, args):
    trace = []
    started = perf_counter()
    with record_solver(args, trace):
        solved = solve_fixed_layers(list(graph.nodes), list(set(graph.edges)), layers)
    return {
        **trace[0],
        **pair(layers, solved.torus_count),
        "model_seconds": trace[0]["seconds"],
        "seconds": perf_counter() - started,
    }


def search_experiment(graph, args):
    trace, candidates = [], []
    with record_solver(args, trace):
        solve = search.solve_fixed_layers

        def capture(nodes, edges, layers, *extra):
            solved = solve(nodes, edges, layers, *extra)
            candidates.append(solved)
            trace[-1]["wrap_edges"] = solved.torus_count
            return solved

        with patch.object(search, "solve_fixed_layers", capture):
            result = search.find_minimum_configuration(graph)
    chosen = pair(result.layer_count, result.torus_count)
    fixed_result = fixed(graph, ceil(sqrt(2 * len(graph.nodes))), args)
    selected = None
    predecessor = None
    certified = False
    if result.layer_count is not None:
        selected = next(
            s.assignment
            for s, row in zip(reversed(candidates), reversed(trace), strict=True)
            if (row["candidate_layers"], s.torus_count)
            == (result.layer_count, result.torus_count)
        )
        predecessor = next(
            (row for row in trace if row["candidate_layers"] == result.layer_count - 1),
            None,
        )
        certified = (
            trace[0]["status"] == GRB.OPTIMAL
            and trace[0]["wrap_edges"] == result.torus_count
            and (
                result.layer_count == 1
                or predecessor is not None
                and (
                    predecessor["status"] == GRB.INFEASIBLE
                    or predecessor.get("bound", -1) > result.torus_count
                )
            )
        )
    sweep = []
    if len(graph.nodes) == 10:
        sweep = [
            fixed(graph, layers, args) for layers in range(1, len(graph.nodes) + 1)
        ]
    exhaustive_match = None
    if sweep and all(row["status"] in DECIDED for row in sweep):
        wraps, layers = min(
            (row["wrap_edges"], row["layers"])
            for row in sweep
            if row["status"] == GRB.OPTIMAL
        )
        exhaustive_match = chosen == pair(layers, wraps)
    return (
        result,
        selected,
        {
            "chosen": chosen,
            "binary_seconds": result.runtime,
            "calls": trace,
            "predecessor": predecessor,
            "certified": certified,
            "fixed": fixed_result,
            "sweep": sweep,
            "exhaustive_match": exhaustive_match,
        },
    )


def drawing_timeout(*_):
    raise TimeoutError(f"drawing and evaluation exceeded {DRAW_SECONDS} seconds")


def draw(graph, found, assignment, stats):
    previous = signal.signal(signal.SIGALRM, drawing_timeout)
    signal.setitimer(signal.ITIMER_REAL, DRAW_SECONDS)
    try:
        with patch.object(pipeline, "assign_layers", return_value=(found, assignment)):
            result = cast(PipelineResult, pipeline.run_pipeline(graph, CONFIG))
        sub = result.subdivided
        paths, checks = subdivision_metrics(graph, sub)
        if checks["unit_span_violations"]:
            raise ValueError(f"invalid subdivision: {checks}")
        if (
            len(sub.layers) == found.layer_count
            and checks["dummy_nodes"] != stats["predicted_dummies"]
        ):
            raise ValueError("dummy count differs from span sum minus input edges")
        metrics = geometry(sub, paths, result.crossing, result.coordinates)
        if metrics["x_seam_edges"] != found.torus_count:
            raise ValueError("left/right crossings differ from assigned wrap count")
        return {
            "status": "ok",
            "layers": len(sub.layers),
            **checks,
            **metrics,
            "embedding_crossings": count_crossings(sub, result.crossing),
            "subdivision_seconds": result.subdivision_time,
            "crossing_seconds": result.crossing_time,
            "coordinate_seconds": result.coordinate_time,
            "seam_method": result.seam_method_used,
        }, result
    except Exception as error:
        return {
            "status": "timeout" if isinstance(error, TimeoutError) else "error",
            "error_type": type(error).__name__,
            "error": str(error),
        }, None
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def evaluate(graph, found, method, args, assignment=None, certified=False):
    if found.torus_count is None:
        return {"status": "blocked_by_search"}, None
    trace = []
    outcome = {"solver": trace, "search_certified": certified}
    try:
        started = perf_counter()
        if assignment is None:
            with record_solver(args, trace):
                assignment = balance_layers(
                    graph, found.torus_count, found.layer_count, method
                )
            outcome["balance_seconds"] = perf_counter() - started
        if not assignment.node_to_layer:
            return {**outcome, "status": "no_solution"}, None
        stats = assignment_metrics(
            graph, assignment, found.layer_count, found.torus_count
        )
        outcome.update(
            assignment=stats,
            ranks=list(assignment.node_to_layer.items()),
            wrap_edges=[edge for edge, flag in assignment.torus_flags.items() if flag],
        )
        if stats["assignment_violations"]:
            return {**outcome, "status": "invalid_assignment"}, None
        final, result = draw(graph, found, assignment, stats)
        return {**outcome, "status": "ok", "drawing": final}, result
    except Exception as error:
        return {
            **outcome,
            "status": "error",
            "error_type": type(error).__name__,
            "error": str(error),
        }, None


def measure(case, args):
    graph = case.graph
    found, selected, audit = search_experiment(graph, args)
    fixed_result = audit["fixed"]
    fixed_found = LayerSearchResult(
        fixed_result["layers"],
        fixed_result["wrap_edges"],
        fixed_result["seconds"],
        solver_status=fixed_result["status"],
    )
    outcomes, drawings = {}, {}
    for method in METHODS:
        use_fixed = method == "fixed_diff_square"
        outcomes[method], drawings[method] = evaluate(
            graph,
            fixed_found if use_fixed else found,
            "diff_square" if use_fixed else method,
            args,
            selected if method == "as_found" else None,
            certified=fixed_result["status"] == GRB.OPTIMAL
            if use_fixed
            else audit["certified"],
        )
    return {**case.manifest(), "search": audit, "outcomes": outcomes}, drawings


def search_contrast(row):
    audit = row["search"]
    control, selected = audit["fixed"], audit["chosen"]
    delta = {
        "binary_seconds": audit["binary_seconds"] - control["seconds"],
        "solver_calls": len(audit["calls"]) - 1,
    }
    if selected["wrap_edges"] is not None and control["wrap_edges"] is not None:
        delta.update(
            {key: selected[key] - control[key] for key in ("layers", "wrap_edges")}
        )
    return delta, not (audit["certified"] and control["status"] == GRB.OPTIMAL)


def balance_contrast(row, variant, reference, key):
    outcomes = row["outcomes"]
    a, b = outcomes[variant], outcomes[reference]
    if a["status"] != "ok" or b["status"] != "ok":
        return {}, False
    left, right = a.get(key, {}), b.get(key, {})
    if key == "drawing" and (left.get("status") != "ok" or right.get("status") != "ok"):
        return {}, False
    delta = {
        metric: value - right[metric]
        for metric, value in left.items()
        if isinstance(value, (float, int))
    }
    uncertain = any(
        not result["search_certified"]
        or any(call["status"] != GRB.OPTIMAL for call in result["solver"])
        for result in (a, b)
    )
    return delta, uncertain


def paired_rows(records):
    comparisons: list[tuple[str, str, str, Callable]] = [
        ("search", "binary", "fixed_sqrt", search_contrast)
    ]
    for variant, reference in [
        *((method, "as_found") for method in METHODS[1:5]),
        ("diff_square", "diff"),
        ("diff_square", "fixed_diff_square"),
    ]:
        for key in ("assignment", "drawing"):

            def compare(row, variant=variant, reference=reference, key=key):
                return balance_contrast(row, variant, reference, key)

            comparisons.append((key, variant, reference, compare))
    for scope in ("all", *FAMILIES, "n10", "n20"):
        rows = [r for r in records if scope in ("all", r["family"], f"n{r['nodes']}")]
        for stage, variant, reference, compare in comparisons:
            pairs = [compare(row) for row in rows]
            for metric in sorted({key for deltas, _ in pairs for key in deltas}):
                values = [deltas[metric] for deltas, _ in pairs if metric in deltas]
                low, high = bootstrap(values, 1000)
                yield {
                    "scope": scope,
                    "stage": stage,
                    "variant": variant,
                    "reference": reference,
                    "metric": metric,
                    "inputs": len(rows),
                    "pairs": len(values),
                    "uncertain_pairs": sum(
                        flag for deltas, flag in pairs if metric in deltas
                    ),
                    "median_delta": median(values),
                    "mean_ci_low": low,
                    "mean_ci_high": high,
                    "decreased": sum(x < -1e-9 for x in values),
                    "unchanged": sum(abs(x) <= 1e-9 for x in values),
                    "increased": sum(x > 1e-9 for x in values),
                }


def summary(records):
    audits = [row["search"] for row in records]
    searches = {
        "binary_incumbents": sum(a["chosen"]["wrap_edges"] is not None for a in audits),
        "binary_certified": sum(a["certified"] for a in audits),
        "binary_seconds_median": median(a["binary_seconds"] for a in audits),
        "binary_calls_median": median(len(a["calls"]) for a in audits),
        "binary_model_status": Counter(
            call["status"] for a in audits for call in a["calls"]
        ),
        "fixed_model_status": Counter(a["fixed"]["status"] for a in audits),
        "fixed_seconds_median": median(a["fixed"]["seconds"] for a in audits),
        "sweep_cases": sum(bool(a["sweep"]) for a in audits),
        "sweep_decided": sum(a["exhaustive_match"] is not None for a in audits),
        "sweep_matches": sum(a["exhaustive_match"] is True for a in audits),
    }
    outcomes = {}
    for method in METHODS:
        rows = [row["outcomes"][method] for row in records]
        times = [row["balance_seconds"] for row in rows if "balance_seconds" in row]
        outcomes[method] = {
            "assignment_status": Counter(row["status"] for row in rows),
            "drawing_status": Counter(
                row.get("drawing", {}).get("status", "not_started") for row in rows
            ),
            "model_status": Counter(
                call["status"] for row in rows for call in row.get("solver", [])
            ),
            "balance_seconds_median": median(times) if times else None,
        }
    return {"inputs": len(records), "search": searches, "outcomes": outcomes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--solver-seconds", type=float, default=3.0)
    args = parser.parse_args()
    if args.solver_seconds <= 0:
        parser.error("--solver-seconds must be positive")
    args.local_license = True
    from plot_layering_two_step import plot_examples, plot_search

    settings = {
        "base_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip(),
        "experiment_sha256": {
            name: sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
            for name in ("run_layering_two_step.py", "plot_layering_two_step.py")
        },
        "license": "local",
        "solver_seconds": args.solver_seconds,
        "solver_seed": 0,
        "solver_threads": 1,
        "drawing_seconds": DRAW_SECONDS,
        "jobs": 1,
        "gurobi": gurobi.version(),
        "python": platform.python_version(),
        "networkx": nx.__version__,
        "platform": platform.platform(),
        "smoke": args.smoke,
        "pipeline": asdict(CONFIG),
    }
    output = args.output
    output.mkdir(parents=True)
    (output / "settings.json").write_text(
        json.dumps(settings, indent=2) + "\n", encoding="utf-8"
    )
    grid = ((10,), (2,), range(1)) if args.smoke else ((10, 20), (2, 3), range(3))
    records, drawings = [], {}
    with (output / "run.log").open("w", encoding="utf-8") as log:
        for i, (family, n, density, seed) in enumerate(product(FAMILIES, *grid), 1):
            case = generate(family, n, density, seed)
            append(output / "inputs.jsonl", case.manifest())
            row, drawings[case.id] = measure(case, args)
            records.append(row)
            append(output / "measurements.jsonl", row)
            audit = row["search"]
            statuses = " ".join(
                f"{m}={r.get('drawing', r)['status']}"
                for m, r in row["outcomes"].items()
            )
            line = (
                f"{i:02d} {case.id} binary={audit['chosen']} "
                f"certified={audit['certified']} {statuses}"
            )
            print(line, flush=True)
            print(line, file=log, flush=True)
    contrasts = list(paired_rows(records))
    with (output / "paired.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, list(contrasts[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(contrasts)
    result = {**summary(records), "examples": plot_examples(output, records, drawings)}
    plot_search(output, records)
    (output / "summary.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()

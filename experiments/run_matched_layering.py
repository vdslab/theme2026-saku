"""Run layer-count and span comparisons on the same 100 graphs."""

import argparse
from dataclasses import asdict
import hashlib
from itertools import product
import json
from pathlib import Path
import platform
from types import SimpleNamespace
from typing import Any

import gurobipy as gp
import networkx as nx

import plot_layering_two_step as plots
from run_layering_two_step import CONFIG, DRAW_SECONDS, evaluate, search_experiment
from run_torus_study import append
from torus_layout.layering import balance_layers
from torus_study.inputs import FAMILIES, generate
from torus_study.stages import record_solver

SIZES = (12, 14, 16, 18, 20)
SEEDS = range(3100, 3105)


def fingerprint():
    files = sorted(Path("src/torus_layout").rglob("*.py"))
    files += sorted(Path("experiments").rglob("*.py"))
    return {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in files}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--smoke", action="store_true")
    cli = parser.parse_args()
    cli.output.mkdir(parents=True)
    args = SimpleNamespace(solver_seconds=3, local_license=True)
    source = fingerprint()
    settings = {
        "source_sha256": source,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "networkx": nx.__version__,
        "gurobi": gp.gurobi.version(),
        "solver_seconds": args.solver_seconds,
        "drawing_seconds": DRAW_SECONDS,
        "solver_threads": 1,
        "solver_seed": 0,
        "license": "local",
        "pipeline": asdict(CONFIG),
        "smoke": cli.smoke,
    }
    (cli.output / "settings.json").write_text(json.dumps(settings, indent=2) + "\n")
    grid = list(product(SIZES, SEEDS, FAMILIES))
    if cli.smoke:
        grid = grid[: len(FAMILIES)]
    examples = {}
    for index, (size, seed, family) in enumerate(grid, 1):
        case = generate(family, size, 2, seed)
        manifest = case.manifest()
        append(cli.output / "inputs.jsonl", manifest)
        graph = case.graph
        found, initial, audit = search_experiment(graph, args)
        baseline_raw, before = evaluate(
            graph, found, "as_found", args, initial, audit["certified"]
        )
        baseline: dict[str, Any] = dict(baseline_raw)
        trace = []
        span: dict[str, Any]
        if initial is None:
            span, after = {"status": "blocked_by_search"}, None
        else:
            assert found.torus_count is not None and found.layer_count is not None
            with record_solver(args, trace):
                balanced = balance_layers(
                    graph,
                    found.torus_count,
                    found.layer_count,
                    "diff",
                    initial_assignment=initial,
                )
            span_raw, after = evaluate(
                graph, found, "diff", args, balanced, audit["certified"]
            )
            span = dict(span_raw)
        span["solver"] = trace
        row = {
            **manifest,
            "search": audit,
            "outcomes": {"as_found": baseline, "diff": span},
        }
        append(cli.output / "measurements.jsonl", row)
        print(
            index,
            case.id,
            audit["certified"],
            audit["chosen"],
            baseline.get("drawing", baseline)["status"],
            span.get("drawing", span)["status"],
            flush=True,
        )
        if before is not None and after is not None:
            delta = (
                span["drawing"]["geometric_crossings"]
                - baseline["drawing"]["geometric_crossings"]
            )
            kind = "crossings-increase" if delta > 0 else "crossings-decrease"
            if kind not in examples or abs(delta) > examples[kind][0]:
                examples[kind] = (abs(delta), row, before, after)
    plots.LABELS["diff"] = "Step 2 (total span)"
    for kind, (_, row, before, after) in examples.items():
        drawings = {row["id"]: {"as_found": before, "diff": after}}
        plots.comparison(cli.output, row, drawings, ("as_found", "diff"), kind)
    if source != fingerprint():
        raise RuntimeError("Experiment or layout sources changed during the run")
    settings["source_verified"] = True
    (cli.output / "settings.json").write_text(json.dumps(settings, indent=2) + "\n")


if __name__ == "__main__":
    main()

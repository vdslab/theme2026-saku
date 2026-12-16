#!/usr/bin/env python3
"""Paired crossing-quality and timing probe on a stratified gallery sample."""

import argparse
import csv
import importlib
import json
import os
import platform
import subprocess
import sys
import warnings
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from statistics import median
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DRAWING_FAMILIES = {
    "elk_ptolemy",
    "elk_ptolemy_scope",
    "utrecht_north",
    "bpmn_textbook",
    "erp_epc",
}
MODES = ("paper", "enumerate", "enumerate_fast")
FAST_FLAGS = {
    "sparse_candidates": True,
    "incremental_orders": True,
    "incremental_scores": True,
    "integer_scoring": True,
    "cache_strip_scores": True,
}


def sample(cases, per_group):
    groups = {"benchmark": [], "road": [], "drawing": [], "other": []}
    for case in cases:
        if case["cohort"] == "benchmark":
            group = "benchmark"
        elif case["family"] == "openstreetmap":
            group = "road"
        elif case["family"] in DRAWING_FAMILIES:
            group = "drawing"
        else:
            group = "other"
        groups[group].append(case)
    selected = []
    for group, members in groups.items():
        members.sort(key=lambda c: (c["edges"] / c["nodes"], c["id"]))
        count = min(per_group, len(members))
        if count:
            for i in range(count):
                selected.append(
                    (group, members[(2 * i + 1) * len(members) // (2 * count)])
                )
    return selected


def evaluate(graph, sub, assigned, mode, config, timeout):
    from run_real_graph_four_methods import CaseTimeout, time_limit
    from torus_layout import pipeline
    from torus_layout.coordinates.blocks import UnsplitBlockOrderError
    from torus_study.geometry import crossing_metrics, route_metrics, torus_routes
    from torus_study.stages import subdivision_metrics

    api = importlib.import_module("torus_layout.crossing.api")
    paper_kernel, enumeration_kernel = api.sift_blocks_paper_54, api.sift_blocks
    elapsed_kernel = 0.0

    def timed_paper(*args, **kwargs):
        nonlocal elapsed_kernel
        start = perf_counter()
        try:
            return paper_kernel(*args, **kwargs)
        finally:
            elapsed_kernel += perf_counter() - start

    def timed_enumeration(*args, **kwargs):
        nonlocal elapsed_kernel
        start = perf_counter()
        try:
            flags = FAST_FLAGS if mode == "enumerate_fast" else {}
            return enumeration_kernel(*args, **kwargs, **flags)
        finally:
            elapsed_kernel += perf_counter() - start

    cfg = config if mode == "paper" else replace(config, sifting_method="global")
    start = perf_counter()
    try:
        with (
            time_limit(timeout),
            patch.object(pipeline, "assign_layers", return_value=assigned),
            patch.object(pipeline, "insert_dummy_nodes", return_value=sub),
            patch.object(api, "sift_blocks", timed_enumeration),
            patch.object(api, "sift_blocks_paper_54", timed_paper),
        ):
            outcome = pipeline.run_pipeline(graph, cfg)
    except CaseTimeout:
        return {"status": "timeout"}
    except (ValueError, UnsplitBlockOrderError) as error:
        return {"status": "layout_error", "detail": str(error)}
    if outcome is None:
        return {"status": "layout_error", "detail": "pipeline returned None"}
    elapsed_layout = perf_counter() - start
    paths, _ = subdivision_metrics(graph, sub)
    routes, bounds = torus_routes(paths, sub, outcome.crossing, outcome.coordinates)
    geom = crossing_metrics(routes, bounds)
    lengths = route_metrics(routes, bounds)
    return {
        "status": "ok",
        "sifting_seconds": elapsed_kernel,
        "post_layering_seconds": elapsed_layout,
        "crossings": geom["geometric_crossings"],
        "bends": lengths["bends"],
        "vertical_wrap_edges": lengths["y_seam_edges"],
        "seam_method": outcome.seam_method_used,
    }


def measure(case, stratum, config, repetitions, timeout):
    from run_real_graph_four_methods import CaseTimeout, _trace_solver, time_limit
    from torus_layout import pipeline
    from torus_layout.models import Graph

    graph = Graph(tuple(case["graph_nodes"]), tuple(map(tuple, case["graph_edges"])))
    base = {
        "id": case["id"],
        "stratum": stratum,
        "family": case["family"],
        "nodes": case["nodes"],
        "edges": case["edges"],
        "dot": case["results"]["dot"]["metrics"]["crossings"],
        "radial": case["results"]["radial"]["metrics"]["crossings"],
    }
    trace = []
    start = perf_counter()
    try:
        with time_limit(120), _trace_solver(10, trace, local_license=False):
            assigned = pipeline.assign_layers(graph, config.balance_method)
    except CaseTimeout:
        assigned = None
    base["layering_seconds"] = perf_counter() - start
    base["all_layer_solves_certified"] = all(r.get("status") in (2, 3) for r in trace)
    if assigned is None:
        return [
            {**base, "method": mode, "status": "assignment_failed"} for mode in MODES
        ]
    search, assignment = assigned
    sub = pipeline.insert_dummy_nodes(graph, assignment)
    base.update(
        layers=search.layer_count,
        dummy_nodes=len(sub.dummy_nodes),
        wraps=search.torus_count,
    )
    observations = {mode: [] for mode in MODES}
    for index in range(repetitions):
        ordered = MODES if index % 2 == 0 else tuple(reversed(MODES))
        for mode in ordered:
            if observations[mode] and observations[mode][-1]["status"] != "ok":
                continue
            observations[mode].append(
                evaluate(graph, sub, assigned, mode, config, timeout)
            )
    rows = []
    for mode, trials in observations.items():
        result = dict(trials[-1])
        if all(trial["status"] == "ok" for trial in trials):
            for key in ("sifting_seconds", "post_layering_seconds"):
                result[key] = median(trial[key] for trial in trials)
            for key in ("crossings", "bends", "vertical_wrap_edges"):
                if len({trial[key] for trial in trials}) != 1:
                    raise ValueError(f"{case['id']} {mode}: nondeterministic {key}")
        rows.append({**base, "method": mode, **result})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--gallery",
        type=Path,
        default=ROOT / "output/real-layout-gallery/manifest.json",
    )
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--per-group", type=int, default=6)
    parser.add_argument("--repetitions", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=18)
    args = parser.parse_args()
    source, output = args.source.resolve(), args.output.resolve()
    raw = args.gallery.read_bytes()
    selected = sample(json.loads(raw)["cases"], args.per_group)
    output.mkdir(parents=True, exist_ok=True)
    os.chdir(source)
    sys.path[:0] = [str(source / "src"), str(source / "experiments")]
    import gurobipy
    from torus_layout.models import PipelineConfig

    def git(*cmd):
        return subprocess.check_output(["git", *cmd], text=True).strip()

    config = PipelineConfig()
    details = {
        "gallery_sha256": sha256(raw).hexdigest(),
        "source_commit": git("rev-parse", "HEAD"),
        "source_tracked_changes": git("status", "--porcelain", "--untracked-files=no"),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "gurobi_version": gurobipy.gurobi.version(),
        "config": asdict(config),
        "same_fixed_assignment": True,
        "timing_repetitions": args.repetitions,
        "timeout_seconds_per_run": args.timeout,
        "parallelism": 1,
        "python_hash_seed": os.getenv("PYTHONHASHSEED"),
        "openblas_num_threads": os.getenv("OPENBLAS_NUM_THREADS"),
        "omp_num_threads": os.getenv("OMP_NUM_THREADS"),
        "solve_seconds_per_model": 10,
        "fast_enumeration_flags": FAST_FLAGS,
        "selected": [
            {"id": c["id"], "stratum": s, "graph_sha256": c["graph_sha256"]}
            for s, c in selected
        ],
    }
    (output / "settings.json").write_text(json.dumps(details, indent=2) + "\n")
    warnings.filterwarnings("ignore", message="同時境界最適化の切れ目では")
    rows = []
    for index, (stratum, case) in enumerate(selected, start=1):
        result = measure(case, stratum, config, args.repetitions, args.timeout)
        rows.extend(result)
        print(
            index,
            case["id"],
            [
                (r["status"], r.get("crossings"), round(r.get("sifting_seconds", 0), 3))
                for r in result
            ],
            flush=True,
        )
        columns = list(dict.fromkeys(key for row in rows for key in row))
        with (output / "measurements.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()

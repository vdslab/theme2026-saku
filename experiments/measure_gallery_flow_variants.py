#!/usr/bin/env python3
"""Compare direction-aware initial orders and layer load balancing on toroidal layouts."""

import argparse
import csv
import json
import os
import platform
import subprocess
import sys
import warnings
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Any
from unittest.mock import patch

from measure_gallery_crossing_search import ROOT, evaluate, sample

VARIANTS = ("baseline", "light_strip_start", "two_sided_barycenter", "degree_balance")


def light_strip_start(by_layer, layers, edges):
    """Start a directed circular sweep immediately after the lightest strip."""
    from torus_layout.crossing.initialization import barycentric_order
    from torus_layout.crossing.lib.embedding import base_order, map_node_layers

    base = base_order(by_layer, layers)
    owners = map_node_layers(base)
    traffic = Counter((owners[u], owners[v]) for u, v in edges)
    index = min(
        range(len(layers)),
        key=lambda i: (traffic[layers[i - 1], layers[i]], i),
    )
    rotated = layers[index:] + layers[:index]
    order = barycentric_order(base, rotated, edges)
    return [{layer: order[layer] for layer in layers}]


def two_sided_barycenter(by_layer, layers, edges):
    """Use both incoming and outgoing directed neighbors in one synchronous pass."""
    import math

    from torus_layout.crossing.initialization import (
        barycenter_angle,
        circular_positions,
    )
    from torus_layout.crossing.lib.embedding import base_order

    base = base_order(by_layer, layers)
    neighbors = defaultdict(list)
    for u, v in edges:
        neighbors[u].append(v)
        neighbors[v].append(u)
    positions = {
        node: xy
        for nodes in base.values()
        for node, xy in circular_positions(nodes).items()
    }
    angles = {
        node: 2 * math.pi * i / len(nodes)
        for nodes in base.values()
        for i, node in enumerate(nodes)
    }
    return [
        {
            layer: sorted(
                nodes,
                key=lambda n: barycenter_angle(n, nodes, neighbors, positions, angles),
            )
            for layer, nodes in base.items()
        }
    ]


def prescreen_starts(sub, layers, edges):
    """Score a fixed set of directed circular starts before running sifting once."""
    from measure_gallery_layer_swaps import cyclic_order
    from torus_layout.crossing.lib.crossings import count_all_crossings
    from torus_layout.subdivision import build_dummy_blocks

    mid = len(layers) // 2
    phases = tuple(
        dict.fromkeys(((0, True), (0, False), (mid, True), (mid, False), (1, True)))
    )
    node_block = {
        node: index
        for index, block in enumerate(build_dummy_blocks(sub))
        for node in block
    }
    zero = dict.fromkeys(edges, 0)

    def score(order):
        blocks = dict.fromkeys(
            node_block[node] for nodes in order.values() for node in nodes
        )
        rank = {block: i for i, block in enumerate(blocks)}
        projected = {
            layer: sorted(order[layer], key=lambda node: rank[node_block[node]])
            for layer in layers
        }
        return count_all_crossings(projected, zero, layers, edges)

    options = [
        cyclic_order(sub.layers, layers, edges, offset, forward)[0]
        for offset, forward in phases
    ]
    return [min(options, key=score)]


def degree_balance(graph, search, initial, seconds):
    """Minimize the maximum degree sum of any layer at the original span budget."""
    import gurobipy as gp
    from gurobipy import GRB
    from torus_layout.layering.lib.model import add_layer_variables_and_constraints
    from torus_layout.layering.lib.results import read_assignment
    from torus_layout.layering.lib.solver import create_gurobi_env
    from torus_layout.models import LayerAssignmentResult

    layers, wraps = search.layer_count, search.torus_count
    nodes, edges = list(graph.nodes), list(graph.edges)
    degrees = Counter(endpoint for e in edges for endpoint in e)

    def peak(ranks):
        loads = Counter()
        for node, rank in ranks.items():
            loads[rank] += degrees[node]
        return max(loads.values(), default=0)

    old_peak = peak(initial.node_to_layer)
    started = perf_counter()
    with create_gurobi_env() as env, gp.Model(env=env) as model:
        model.Params.Threads = 1
        model.Params.Seed = 0
        model.Params.TimeLimit = seconds
        ranks, flags = add_layer_variables_and_constraints(
            model,
            nodes,
            edges,
            layers,
            dict.fromkeys(edges, 1),
            wraps,
            initial_assignment=initial,
        )
        layer_choice = model.addVars(nodes, range(layers), vtype=GRB.BINARY)
        maximum = model.addVar(lb=0, ub=old_peak, vtype=GRB.INTEGER)
        model.addConstrs(layer_choice.sum(v, "*") == 1 for v in nodes)
        model.addConstrs(
            ranks[v] == gp.quicksum(i * layer_choice[v, i] for i in range(layers))
            for v in nodes
        )
        model.addConstrs(
            gp.quicksum(degrees[v] * layer_choice[v, i] for v in nodes) <= maximum
            for i in range(layers)
        )
        rank = initial.node_to_layer
        span_budget = sum(rank[v] - rank[u] for u, v in edges) + layers * wraps
        model.addConstr(
            gp.quicksum(ranks[v] - ranks[u] for u, v in edges) + layers * wraps
            <= span_budget
        )
        for v in nodes:
            for i in range(layers):
                layer_choice[v, i].Start = int(rank[v] == i)
        maximum.Start = old_peak
        model.setObjective(maximum, GRB.MINIMIZE)
        model.optimize()
        new_ranks, new_flags = read_assignment(
            model, nodes, edges, ranks, flags, report_failure=False
        )
        status = model.Status
        elapsed = perf_counter() - started
        if not new_ranks:
            return None, {
                "balance_status": status,
                "balance_seconds": elapsed,
                "peak_degree_before": old_peak,
            }
        assert sum(new_flags.values()) == wraps
        assert (
            sum(new_ranks[v] - new_ranks[u] for u, v in edges) + layers * wraps
            <= span_budget
        )
        assert peak(new_ranks) <= old_peak
        return LayerAssignmentResult(
            new_ranks, new_flags, elapsed, status, model.Runtime
        ), {
            "balance_status": status,
            "balance_seconds": elapsed,
            "peak_degree_before": old_peak,
            "peak_degree_after": peak(new_ranks),
        }


def run_case(case, stratum, seconds, config, modes):
    from run_real_graph_four_methods import CaseTimeout, _trace_solver, time_limit
    from torus_layout import pipeline
    from torus_layout.crossing import api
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
    try:
        with time_limit(80), _trace_solver(10, trace, local_license=False):
            assignment = pipeline.assign_layers(graph, config.balance_method)
    except CaseTimeout:
        assignment = None
    if not assignment:
        return [
            {**base, "method": mode, "status": "assignment_failed"} for mode in modes
        ]
    search, original = assignment
    sub = pipeline.insert_dummy_nodes(graph, original)
    base.update(
        layer_count=search.layer_count,
        wrap_count=search.torus_count,
        layer_solve_certified=all(v.get("status") in (2, 3) for v in trace),
        base_dummies=len(sub.dummy_nodes),
    )
    alt, balancing = (
        degree_balance(graph, search, original, seconds)
        if "degree_balance" in modes
        else (None, {})
    )
    measurements = {}
    for mode in modes:
        if mode == "degree_balance" and alt is None:
            measurements[mode] = {"status": "balance_failed", **balancing}
            continue
        if mode == "degree_balance":
            assert alt is not None
            sub_input = pipeline.insert_dummy_nodes(graph, alt)
            assert len(sub_input.dummy_nodes) <= len(sub.dummy_nodes)
            assigned = (search, alt)
        else:
            sub_input, assigned = sub, assignment
        initializer = {
            "light_strip_start": light_strip_start,
            "two_sided_barycenter": two_sided_barycenter,
            "prescreen": lambda _layers, layers, edges: prescreen_starts(
                sub, layers, edges
            ),
        }.get(mode, api.initial_orders)
        with patch.object(api, "initial_orders", initializer):
            trials = [
                evaluate(graph, sub_input, assigned, "paper", config, 18)
                for _ in range(2)
            ]
        row: dict[str, Any] = dict(trials[-1])
        if all(trial["status"] == "ok" for trial in trials):
            assert trials[0]["crossings"] == row["crossings"]
            for key in ("sifting_seconds", "post_layering_seconds"):
                row[key] = median(float(trial[key]) for trial in trials)
        row["dummies"] = len(sub_input.dummy_nodes)
        if mode == "degree_balance":
            row.update(balancing)
        measurements[mode] = row
    return [{**base, "method": mode, **measurements[mode]} for mode in modes]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--gallery",
        type=Path,
        default=ROOT / "output/real-layout-gallery/manifest.json",
    )
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--per-group", type=int, default=12)
    parser.add_argument("--balance-seconds", type=float, default=2)
    parser.add_argument("--prescreen-only", action="store_true")
    parser.add_argument("--all", dest="all_cases", action="store_true")
    parser.add_argument("--exclude-settings", type=Path, action="append", default=[])
    args = parser.parse_args()
    source, output = args.source.resolve(), args.output.resolve()
    raw = args.gallery.read_bytes()
    exclusions = {
        row["id"]
        for path in args.exclude_settings
        for row in json.loads(path.read_text())["selected"]
    }
    cases = [case for case in json.loads(raw)["cases"] if case["id"] not in exclusions]
    selected = sample(cases, len(cases) if args.all_cases else args.per_group)
    output.mkdir(parents=True, exist_ok=True)
    os.chdir(source)
    sys.path[:0] = [str(source / "src"), str(source / "experiments")]
    from torus_layout.models import PipelineConfig

    config = PipelineConfig()
    modes = ("baseline", "prescreen") if args.prescreen_only else VARIANTS
    settings = {
        "gallery_sha256": sha256(raw).hexdigest(),
        "source_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip(),
        "source_tracked_changes": subprocess.check_output(
            ["git", "status", "--porcelain", "--untracked-files=no"], text=True
        ).strip(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "python_hash_seed": os.getenv("PYTHONHASHSEED"),
        "parallelism": 1,
        "rounds": config.rounds,
        "variants": modes,
        "excluded_case_ids": sorted(exclusions),
        "timing_repetitions": 2,
        "balance_seconds": args.balance_seconds,
        "selected": [
            {"id": c["id"], "stratum": s, "graph_sha256": c["graph_sha256"]}
            for s, c in selected
        ],
    }
    (output / "settings.json").write_text(json.dumps(settings, indent=2) + "\n")
    warnings.filterwarnings("ignore", message="同時境界最適化の切れ目では")
    rows = []
    for index, (stratum, case) in enumerate(selected, start=1):
        new = run_case(case, stratum, args.balance_seconds, config, modes)
        rows.extend(new)
        print(
            index,
            case["id"],
            [
                (r["status"], r.get("crossings"), r.get("peak_degree_after"))
                for r in new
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

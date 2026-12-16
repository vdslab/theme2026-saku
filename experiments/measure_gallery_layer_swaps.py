#!/usr/bin/env python3
"""Compare bounded two-layer component swaps with equal-budget cyclic starts."""

import argparse
import csv
import json
import os
import platform
import subprocess
import sys
import warnings
from collections import Counter
from hashlib import sha256
from itertools import combinations
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from measure_gallery_crossing_search import ROOT, evaluate, sample


def cyclic_order(by_layer, layers, edges, offset, forward):
    from torus_layout.crossing.initialization import barycenter_sweep
    from torus_layout.crossing.lib.embedding import base_order

    shifted = layers[offset:] + layers[:offset]
    order = base_order(by_layer, layers)
    barycenter_sweep(order, shifted, edges, forward=forward)
    return [{layer: order[layer] for layer in layers}]


def component_swaps(graph, assignment, layer_count, wraps, budget):
    """Return best proxy-ranked swaps preserving layer count, wrap count and span budget."""
    import networkx as nx
    from torus_layout.models import LayerAssignmentResult

    initial = assignment.node_to_layer
    span_budget = (
        sum(initial[v] - initial[u] for u, v in graph.edges) + layer_count * wraps
    )
    undirected = nx.Graph(graph.edges)
    undirected.add_nodes_from(graph.nodes)
    degree = Counter(endpoint for edge in graph.edges for endpoint in edge)

    def canonical(ranks):
        origin = ranks[graph.nodes[0]]
        return tuple((ranks[node] - origin) % layer_count for node in graph.nodes)

    seen = {canonical(initial)}
    candidates = []
    for a, b in combinations(range(layer_count), 2):
        induced = undirected.subgraph(v for v in graph.nodes if initial[v] in (a, b))
        for component in nx.connected_components(induced):
            ranks = {
                v: a + b - initial[v] if v in component else initial[v]
                for v in graph.nodes
            }
            key = canonical(ranks)
            if key in seen or len(set(ranks.values())) != layer_count:
                continue
            seen.add(key)
            flags = {edge: ranks[edge[1]] < ranks[edge[0]] for edge in graph.edges}
            if sum(flags.values()) != wraps:
                continue
            spans = {
                (u, v): (ranks[v] - ranks[u]) % layer_count for u, v in graph.edges
            }
            if min(spans.values()) == 0 or sum(spans.values()) > span_budget:
                continue
            strip_load = [0] * layer_count
            for (u, _), span in spans.items():
                for step in range(span):
                    strip_load[(ranks[u] + step) % layer_count] += 1
            vertex_load = Counter()
            for node, layer in ranks.items():
                vertex_load[layer] += degree[node]
            proxy = (
                sum(load**2 for load in strip_load),
                max(vertex_load.values()),
                len(component),
                key,
            )
            candidates.append((proxy, LayerAssignmentResult(ranks, flags, 0.0)))
    candidates.sort(key=lambda pair: pair[0])
    return [a for _, a in candidates[:budget]], len(candidates)


def experiment(case, stratum, budget, config, cyclic_only):
    from run_real_graph_four_methods import CaseTimeout, _trace_solver, time_limit
    from torus_layout import pipeline
    from torus_layout.crossing import api
    from torus_layout.models import Graph

    record = {
        "id": case["id"],
        "family": case["family"],
        "stratum": stratum,
        "nodes": case["nodes"],
        "edges": case["edges"],
        "dot": case["results"]["dot"]["metrics"]["crossings"],
        "radial": case["results"]["radial"]["metrics"]["crossings"],
    }
    graph = Graph(tuple(case["graph_nodes"]), tuple(map(tuple, case["graph_edges"])))
    trace = []
    try:
        with time_limit(80), _trace_solver(10, trace, local_license=False):
            common = pipeline.assign_layers(graph, config.balance_method)
    except CaseTimeout:
        common = None
    if common is None:
        return {**record, "status": "assignment_failed"}
    search, original = common
    assert search.layer_count is not None and search.torus_count is not None
    original_sub = pipeline.insert_dummy_nodes(graph, original)
    base = evaluate(graph, original_sub, common, "paper", config, 18)
    if base["status"] != "ok":
        return {**record, "status": base["status"]}
    record.update(
        status="ok",
        baseline=base["crossings"],
        base_seconds=base["post_layering_seconds"],
        layers=search.layer_count,
        wraps=search.torus_count,
        layer_solve_certified=all(t.get("status") in (2, 3) for t in trace),
    )
    selection_start = perf_counter()
    assignments, available = (
        ([], 0)
        if cyclic_only
        else component_swaps(
            graph, original, search.layer_count, search.torus_count, budget
        )
    )
    selection_seconds = perf_counter() - selection_start

    def choose(trials):
        return min(
            (r for r in (base, *trials) if r["status"] == "ok"),
            key=lambda r: (r["crossings"], r["vertical_wrap_edges"], r["bends"]),
        )

    selected = []
    cyclic = []
    swap_seconds = selection_seconds
    cyclic_seconds = 0.0
    cyclic_times = []
    layer_count = search.layer_count
    assert layer_count is not None
    offsets = sorted(range(1, layer_count), key=lambda i: (abs(i - layer_count / 2), i))
    phases = [(0, False)]
    phases.extend((i, forward) for i in offsets for forward in (True, False))
    phases = phases[:budget]
    for i in range(max(len(assignments), len(phases))):
        variants = ("swap", "cyclic") if i % 2 == 0 else ("cyclic", "swap")
        for variant in variants:
            start = perf_counter()
            if variant == "swap" and i < len(assignments):
                assignment = assignments[i]
                sub = pipeline.insert_dummy_nodes(graph, assignment)
                assert len(sub.dummy_nodes) <= len(original_sub.dummy_nodes)
                selected.append(
                    evaluate(graph, sub, (search, assignment), "paper", config, 18)
                )
                swap_seconds += perf_counter() - start
            elif variant == "cyclic" and i < len(phases):
                offset, forward = phases[i]

                def order(by_layer, layers, edges, offset=offset, forward=forward):
                    return cyclic_order(by_layer, layers, edges, offset, forward)

                with patch.object(api, "initial_orders", order):
                    cyclic.append(
                        evaluate(graph, original_sub, common, "paper", config, 18)
                    )
                cyclic_seconds += perf_counter() - start
                cyclic_times.append(cyclic_seconds)
    swap_best, cyclic_best = choose(selected), choose(cyclic)
    record.update(
        swaps_available=available,
        swaps_tested=len(selected),
        swaps_completed=sum(r["status"] == "ok" for r in selected),
        cyclic_tested=len(cyclic),
        cyclic_completed=sum(r["status"] == "ok" for r in cyclic),
        best_swap=swap_best["crossings"],
        best_cyclic=cyclic_best["crossings"],
        extra_swap_seconds=swap_seconds,
        extra_cyclic_seconds=cyclic_seconds,
        baseline_bends=base["bends"],
        swap_bends=swap_best["bends"],
        cyclic_bends=cyclic_best["bends"],
        baseline_vertical_wraps=base["vertical_wrap_edges"],
        swap_vertical_wraps=swap_best["vertical_wrap_edges"],
        cyclic_vertical_wraps=cyclic_best["vertical_wrap_edges"],
    )
    for count in (1, 2, 4):
        limit = min(count, len(cyclic))
        best = choose(cyclic[:limit])
        record[f"phase_{count}_crossings"] = best["crossings"]
        record[f"phase_{count}_extra_seconds"] = (
            cyclic_times[limit - 1] if limit else 0.0
        )
        record[f"phase_{count}_bends"] = best["bends"]
        record[f"phase_{count}_vertical_wraps"] = best["vertical_wrap_edges"]
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--gallery",
        type=Path,
        default=ROOT / "output/real-layout-gallery/manifest.json",
    )
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--per-group", type=int, default=6)
    parser.add_argument("--budget", type=int, default=4)
    parser.add_argument("--cyclic-only", action="store_true")
    parser.add_argument("--selection-settings", type=Path)
    args = parser.parse_args()
    source, output = args.source.resolve(), args.output.resolve()
    raw = args.gallery.read_bytes()
    cases = json.loads(raw)["cases"]
    if args.selection_settings:
        selection = json.loads(args.selection_settings.read_text())["selected"]
        by_id = {case["id"]: case for case in cases}
        selected = [(row["stratum"], by_id[row["id"]]) for row in selection]
        if any(
            case["graph_sha256"] != row["graph_sha256"]
            for (_, case), row in zip(selected, selection, strict=True)
        ):
            raise ValueError("Selected input does not match saved fingerprint")
    else:
        selected = sample(cases, args.per_group)
    output.mkdir(parents=True, exist_ok=True)
    os.chdir(source)
    sys.path[:0] = [str(source / "src"), str(source / "experiments")]
    from torus_layout.models import PipelineConfig

    config = PipelineConfig()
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
        "candidate_budget": args.budget,
        "cyclic_only": args.cyclic_only,
        "selected": [
            {"id": c["id"], "stratum": s, "graph_sha256": c["graph_sha256"]}
            for s, c in selected
        ],
    }
    (output / "settings.json").write_text(json.dumps(settings, indent=2) + "\n")
    warnings.filterwarnings("ignore", message="同時境界最適化の切れ目では")
    rows = []
    for index, (stratum, case) in enumerate(selected, start=1):
        result = experiment(case, stratum, args.budget, config, args.cyclic_only)
        rows.append(result)
        print(
            index,
            result["id"],
            result["status"],
            [result.get(k) for k in ("baseline", "best_swap", "best_cyclic")],
            flush=True,
        )
        columns = list(dict.fromkeys(key for row in rows for key in row))
        with (output / "measurements.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()

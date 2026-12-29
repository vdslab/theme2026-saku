"""Compare DAG-based and toroidal layer assignment on matched cyclic graphs."""

import argparse
import csv
import json
import os
import platform
import shutil
import subprocess
from collections import Counter
from contextlib import ExitStack, nullcontext
from hashlib import sha256
from math import isfinite
from pathlib import Path
from random import Random
from statistics import mean, median
from time import perf_counter
from typing import cast
from unittest.mock import patch

import gurobipy as gp
import networkx as nx
from benchmark_layer_assignment_runtime import generate
from paper_supplement_common import CaseTimeout, time_limit
from plot_cyclic_layer_assignment import make_figures

from layout_common.cycle_removal import remove_cycles
from radial_layout.layer_assignment import assign_layers as assign_gansner
from torus_layout import constants
from torus_layout.layering import minimize_wraps, router
from torus_layout.layering import search as layer_search
from torus_layout.layering.balance import diff
from torus_layout.layering.lib.solver import (
    create_gurobi_env,
    optimize,
    use_local_license,
)
from torus_layout.models import Edge, Graph, LayerSearchResult

FAMILIES = (
    "cycle",
    "forward_ring",
    "scc_chain",
    "random_ring",
    "reciprocal_ring",
    "sampson",
    "UKfaculty",
    "macaque",
    "tfl",
)
CONDITIONS = ((20, 40), (40, 80), (80, 160), (40, 160))
SEEDS = (701, 702, 703)
RING_SIZES = (12, 20, 40, 80, 160)
REPEATS = 3
ARCHIVES = (
    Path("output/torus_validation_20261120/public/inputs.jsonl"),
    Path("output/cylinder_torus_comparison_20261206/inputs.jsonl"),
)


class IncompleteSolve(Exception):
    pass


def benchmarks(smoke):
    for n in RING_SIZES[:1] if smoke else RING_SIZES:
        yield (
            f"cycle-{n}",
            "cycle",
            None,
            None,
            Graph(tuple(range(n)), tuple((u, (u + 1) % n) for u in range(n))),
        )
    for family in FAMILIES[1:5]:
        for n, m in CONDITIONS[:1] if smoke else CONDITIONS:
            fixed_ring = family == "reciprocal_ring" and m == 2 * n
            for seed in SEEDS[:1] if smoke or fixed_ring else SEEDS:
                if family == "reciprocal_ring":
                    nodes = tuple(range(n))
                    ring = {(u, (u + 1) % n) for u in nodes}
                    pairs = [
                        (u, v)
                        for u in nodes
                        for v in range(u + 2, n)
                        if (v, u) not in ring
                    ]
                    ring.update(Random(seed).sample(pairs, m // 2 - n))
                    graph = Graph(
                        nodes, tuple(sorted(ring | {(v, u) for u, v in ring}))
                    )
                else:
                    graph = generate(family, n, m, seed)
                yield f"{family}-{n}-{m}-{seed}", family, seed, None, graph
    used = set()
    for archive in ARCHIVES:
        for line in archive.read_text().splitlines():
            data = json.loads(line)
            family = "tfl" if data["id"].startswith("tfl-") else data["family"]
            if family not in FAMILIES[5:] or (smoke and family in used):
                continue
            used.add(family)
            graph = data["graph"]
            source = {"archive": str(archive), "upstream": data["source"]}
            yield (
                data["id"],
                family,
                None,
                source,
                Graph(tuple(graph["nodes"]), tuple(map(tuple, graph["edges"]))),
            )


def normalize(graph):
    ids = {node: i for i, node in enumerate(graph.nodes)}
    return Graph(
        tuple(range(len(ids))),
        tuple(sorted({(ids[u], ids[v]) for u, v in graph.edges if u != v})),
    )


def input_metadata(case_id, family, seed, source, graph):
    g = nx.DiGraph()
    g.add_nodes_from(graph.nodes)
    g.add_edges_from(graph.edges)
    scc = sorted(map(len, nx.strongly_connected_components(g)), reverse=True)
    if scc[0] < 2 or not nx.is_weakly_connected(g):
        raise ValueError(f"{case_id} is not cyclic and weakly connected")
    edges = set(graph.edges)
    return {
        "case_id": case_id,
        "family": family,
        "seed": seed,
        "source": source,
        "nodes": len(graph.nodes),
        "edges": len(graph.edges),
        "density": nx.density(g),
        "scc_sizes": scc,
        "reciprocal_pairs": sum((v, u) in edges for u, v in edges) // 2,
    }


def ranked(graph, ranks):
    if set(ranks) != set(graph.nodes):
        raise ValueError("Rank assignment changed the vertex set")
    widths = Counter(ranks.values())
    return {"layers": len(widths), "max_width": max(widths.values()), "ranks": ranks}


def dag_preprocess(graph: Graph):
    dag = remove_cycles(graph.nodes, graph.edges)
    edges = cast(tuple[Edge, ...], tuple(dict.fromkeys(dag.edges)))
    return Graph(graph.nodes, edges), dag.reversed_edges


def dot_source(graph, reversed_edges=(), original_edges=()):
    nodes = "".join(f'{u} [label="{u}"];\n' for u in graph.nodes)
    original = set(original_edges)
    edges = []
    for u, v in graph.edges:
        attributes = ""
        if (v, u) in reversed_edges:
            direction = "both" if (u, v) in original else "back"
            attributes = f' [dir={direction},color="#bd5a3b"]'
        edges.append(f"{u} -> {v}{attributes};\n")
    return "digraph {\n" + nodes + "".join(edges) + "}\n"


def dot_ranks(dot, graph, limit):
    result = subprocess.run(
        [dot, "-Grankdir=LR", "-Gsplines=polyline", "-Tplain"],
        input=dot_source(graph),
        text=True,
        capture_output=True,
        timeout=limit,
        check=True,
    )
    x_by_node = {}
    for line in result.stdout.splitlines():
        fields = line.split()
        if fields and fields[0] == "node":
            x_by_node[int(fields[1])] = float(fields[2])
    rank_by_x = {x: i for i, x in enumerate(sorted(set(x_by_node.values())))}
    return {node: rank_by_x[x] for node, x in x_by_node.items()}


def measure_dag(original, method, dot, case_limit):
    trials, first_result = [], None
    for _ in range(REPEATS):
        started = perf_counter()
        with time_limit(case_limit) if case_limit is not None else nullcontext():
            graph, reversed_edges = dag_preprocess(original)
            dag_seconds = perf_counter() - started
            ranks = (
                assign_gansner(graph.nodes, graph.edges)
                if method == "gansner"
                else dot_ranks(dot, graph, case_limit)
            )
            total = perf_counter() - started
        result = ranked(graph, ranks)
        if any(ranks[v] <= ranks[u] for u, v in graph.edges):
            raise ValueError(f"{method} returned a nonforward DAG edge")
        if first_result is not None and first_result != result:
            raise ValueError(
                f"{method} produced inconsistent repeated layer assignments"
            )
        first_result = result
        trials.append(
            {
                "seconds": total,
                "dag_seconds": dag_seconds,
                "rank_or_dot_seconds": total - dag_seconds,
            }
        )
    return {
        **(first_result or {}),
        "reversed_edges": len(reversed_edges),
        "dag_edges": len(graph.edges),
        "trials": trials,
        **{key: median(trial[key] for trial in trials) for key in trials[0]},
    }


def measure_torus(graph, env, solve_limit, case_limit):
    calls, searches = [], []
    started = perf_counter()
    deadline = started + case_limit if case_limit is not None else None
    search_impl = router.find_minimum_configuration
    fixed_layer_impl = layer_search.solve_fixed_layers
    candidate_layers = None

    def trace_fixed_layers(nodes, edges, layer_count, minimum_spans=None):
        nonlocal candidate_layers
        candidate_layers = layer_count
        return fixed_layer_impl(nodes, edges, layer_count, minimum_spans)

    def trace_search(*args, **kwargs):
        search = search_impl(*args, **kwargs)
        searches.append(search)
        return search

    def trace_optimize(model):
        remaining = deadline - perf_counter() if deadline is not None else None
        if remaining is not None and remaining <= 0:
            raise CaseTimeout()
        limit = min(
            (value for value in (remaining, solve_limit) if value is not None),
            default=None,
        )
        if limit is not None:
            model.Params.TimeLimit = limit
        model.Params.Threads = 1
        model.Params.Seed = 0
        model.Params.MIPGap = 0
        phase = "search" if not searches else "balance"
        call = {
            "phase": phase,
            "candidate_layers": candidate_layers
            if phase == "search"
            else searches[0].layer_count,
            "limit_seconds": limit,
        }
        calls.append(call)
        if limit is None:
            print(f"  {phase}: {call['candidate_layers']} layers", flush=True)
        try:
            optimize(model)
        except gp.GurobiError as error:
            call["error_code"] = error.errno
            raise
        call.update(
            status=model.Status, runtime=model.Runtime, solutions=model.SolCount
        )
        if model.SolCount:
            call["objective"] = model.ObjVal
        if isfinite(model.ObjBound):
            call["bound"] = model.ObjBound
        if model.Status == gp.GRB.OPTIMAL or (
            phase == "search" and model.Status == gp.GRB.INFEASIBLE
        ):
            return
        if model.Status == gp.GRB.TIME_LIMIT:
            if remaining is not None and (
                solve_limit is None or remaining < solve_limit
            ):
                raise CaseTimeout()
            raise IncompleteSolve("solve_timeout")
        raise IncompleteSolve(f"solve_status_{model.Status}")

    row = {"status": "ok", "calls": calls}
    result = None
    try:
        with ExitStack() as stack:
            if case_limit is not None:
                stack.enter_context(time_limit(case_limit))
            stack.enter_context(
                patch.object(layer_search, "solve_fixed_layers", trace_fixed_layers)
            )
            stack.enter_context(
                patch.object(router, "find_minimum_configuration", trace_search)
            )
            for module in (minimize_wraps, diff):
                stack.enter_context(
                    patch.object(module, "create_gurobi_env", lambda: nullcontext(env))
                )
                stack.enter_context(patch.object(module, "optimize", trace_optimize))
            timed_start = perf_counter()
            try:
                result = router.assign_layers(graph)
            finally:
                row["seconds"] = perf_counter() - timed_start
        if result is None:
            row["status"] = "no_assignment"
    except IncompleteSolve as error:
        row["status"] = str(error)
    except CaseTimeout:
        row["status"] = "case_timeout"
    except gp.GurobiError as error:
        row["status"] = f"gurobi_{error.errno}"
    row.setdefault("seconds", perf_counter() - started)
    row["stop_phase"] = (
        None if row["status"] == "ok" else ("balance" if searches else "search")
    )
    if searches:
        search: LayerSearchResult = searches[0]
        row.update(
            period=search.layer_count,
            wraps=search.torus_count,
            search_seconds=search.runtime,
            balance_seconds=row["seconds"] - search.runtime,
        )
    if result is not None:
        search, assignment = result
        period, wraps = search.layer_count, search.torus_count
        ranks, flags = assignment.node_to_layer, assignment.torus_flags
        if (
            period is None
            or set(flags) != set(graph.edges)
            or sum(flags.values()) != wraps
            or not all(0 <= rank < period for rank in ranks.values())
            or any(
                ranks[v] - ranks[u] + period * flags[u, v] < 1 for u, v in graph.edges
            )
        ):
            raise ValueError("Invalid torus layer assignment")
        row.update(
            ranked(graph, ranks),
            wrapped_edges=[edge for edge in graph.edges if flags[edge]],
        )
    return row


def collect_edge_spans(output, graphs, records):
    """Measure each original arc, including both directions of reciprocal pairs."""
    methods = ("gansner", "dot", "torus")
    metrics = ("source_layer", "target_layer", "absolute_gap", "forward_span")
    columns = ["case_id", "source", "target", "torus_wrap"]
    columns.extend(f"{method}_{key}" for method in methods for key in metrics)
    with (output / "edge_spans.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        for case_id, graph in graphs.items():
            rows = records[case_id]
            complete = [name for name in methods if rows[name]["status"] == "ok"]
            wrapped = {tuple(edge) for edge in rows["torus"].get("wrapped_edges", [])}
            spans = {method: [] for method in complete}
            absolute_gaps = {method: [] for method in complete}
            for u, v in graph.edges:
                edge_row = {"case_id": case_id, "source": u, "target": v}
                for method in complete:
                    row = rows[method]
                    rank_u, rank_v = row["ranks"][u], row["ranks"][v]
                    delta = rank_v - rank_u
                    gap = abs(delta)
                    span = gap
                    if method == "torus":
                        wrap = (u, v) in wrapped
                        span = delta + row["period"] * wrap
                        edge_row["torus_wrap"] = int(wrap)
                    if span < 1:
                        raise ValueError(
                            f"{case_id}: nonpositive {method} edge span for {u}->{v}"
                        )
                    values = (rank_u, rank_v, gap, span)
                    edge_row.update(
                        {
                            f"{method}_{key}": value
                            for key, value in zip(metrics, values, strict=True)
                        }
                    )
                    spans[method].append(span)
                    absolute_gaps[method].append(gap)
                writer.writerow(edge_row)
            for method in complete:
                rows[method].update(
                    mean_forward_span=mean(spans[method]),
                    max_forward_span=max(spans[method]),
                    sum_forward_span=sum(spans[method]),
                    mean_absolute_gap=mean(absolute_gaps[method]),
                )


def compare_edge_spans(method, paired):
    metric_columns = {}
    for metric in ("forward_span", "absolute_gap"):
        delta_key = f"{method}_minus_torus_mean_{metric}"
        deltas = [row[delta_key] for row in paired]
        metric_columns.update(
            {
                f"{metric}_torus_shorter": sum(delta > 1e-9 for delta in deltas),
                f"{metric}_equal": sum(abs(delta) <= 1e-9 for delta in deltas),
                f"{metric}_torus_longer": sum(delta < -1e-9 for delta in deltas),
                f"median_saved_mean_{metric}": median(deltas) if deltas else None,
            }
        )
    return metric_columns


def save_tables(output, inputs, records):
    pairs = []
    summaries = []
    for case in inputs:
        graph_id = case["case_id"]
        rows = records[graph_id]
        pair = {k: v for k, v in case.items() if k != "source"}
        pair["largest_scc"] = case["scc_sizes"][0]
        pair["cyclic_sccs"] = sum(size > 1 for size in case["scc_sizes"])
        for method, row in rows.items():
            for key in (
                "status",
                "layers",
                "max_width",
                "seconds",
                "mean_forward_span",
                "max_forward_span",
                "sum_forward_span",
                "mean_absolute_gap",
            ):
                pair[f"{method}_{key}"] = row.get(key)
        torus = rows["torus"]
        pair.update(
            torus_period=torus.get("period"),
            torus_wraps=torus.get("wraps"),
            torus_stop_phase=torus.get("stop_phase"),
            torus_search_seconds=torus.get("search_seconds"),
            torus_balance_seconds=torus.get("balance_seconds"),
            dag_reversed_edges=rows["gansner"].get("reversed_edges"),
            dag_edges=rows["gansner"].get("dag_edges"),
            gansner_rank_seconds=rows["gansner"].get("rank_or_dot_seconds"),
            dag_seconds=rows["gansner"].get("dag_seconds"),
            dot_cli_seconds=rows["dot"].get("rank_or_dot_seconds"),
        )
        for method in ("gansner", "dot"):
            paired = rows[method]["status"] == torus["status"] == "ok"
            pair[f"{method}_minus_torus"] = (
                rows[method]["layers"] - torus["layers"] if paired else None
            )
            for metric in ("forward_span", "absolute_gap"):
                key = f"mean_{metric}"
                pair[f"{method}_minus_torus_{key}"] = (
                    rows[method][key] - torus[key] if paired else None
                )
        pairs.append(pair)

    for family in ("all", "synthetic", "real", *FAMILIES):
        group = [
            r
            for r in pairs
            if family
            in (
                "all",
                r["family"],
                "synthetic" if r["family"] in FAMILIES[:5] else "real",
            )
        ]
        if not group:
            continue
        for method in ("gansner", "dot"):
            paired = [r for r in group if r[f"{method}_minus_torus"] is not None]
            deltas = [r[f"{method}_minus_torus"] for r in paired]
            summaries.append(
                {
                    "family": family,
                    "baseline": method,
                    "inputs": len(group),
                    "baseline_complete": sum(
                        r[f"{method}_status"] == "ok" for r in group
                    ),
                    "torus_complete": sum(r["torus_status"] == "ok" for r in group),
                    "torus_period_proven": sum(
                        r["torus_period"] is not None for r in group
                    ),
                    "paired": len(paired),
                    **compare_edge_spans(method, paired),
                    "torus_smaller": sum(d > 0 for d in deltas),
                    "equal": sum(d == 0 for d in deltas),
                    "torus_larger": sum(d < 0 for d in deltas),
                    "median_saved_layers": median(deltas) if paired else None,
                    "median_saved_fraction": median(
                        r[f"{method}_minus_torus"] / r[f"{method}_layers"]
                        for r in paired
                    )
                    if paired
                    else None,
                    "baseline_median_layers": median(
                        r[f"{method}_layers"] for r in paired
                    )
                    if paired
                    else None,
                    "torus_median_layers": median(r["torus_layers"] for r in paired)
                    if paired
                    else None,
                    "baseline_median_wall_seconds": median(
                        r[f"{method}_seconds"] for r in paired
                    )
                    if paired
                    else None,
                    "torus_median_wall_seconds": median(
                        r["torus_seconds"] for r in paired
                    )
                    if paired
                    else None,
                    "median_torus_over_baseline_wall": median(
                        r["torus_seconds"] / r[f"{method}_seconds"] for r in paired
                    )
                    if paired
                    else None,
                }
            )
    for path, rows in (
        (output / "paired.csv", pairs),
        (output / "summary.csv", summaries),
    ):
        with path.open("w", newline="") as stream:
            writer = csv.DictWriter(
                stream, fieldnames=list(rows[0]), lineterminator="\n"
            )
            writer.writeheader()
            writer.writerows(rows)
    return pairs


def source_fingerprints():
    paths = sorted(Path("src").rglob("*.py"))
    paths += sorted(Path("experiments").rglob("*.py"))
    paths.extend(ARCHIVES)
    return {str(path): sha256(path.read_bytes()).hexdigest() for path in paths}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--solve-limit", type=float, default=5)
    parser.add_argument("--case-limit", type=float, default=30)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument(
        "--no-time-limits",
        action="store_true",
        help="disable per-solve and per-case time limits",
    )
    parser.add_argument(
        "--fingerprint-source",
        action="store_true",
        help="record and verify source hashes without invoking Git",
    )
    args = parser.parse_args()
    dot = shutil.which("dot")
    if dot is None:
        parser.error("Graphviz dot is required on PATH")
    if args.no_time_limits:
        args.solve_limit = args.case_limit = None
    elif min(args.solve_limit, args.case_limit) <= 0:
        parser.error("Time limits must be positive")
    cases = [
        (id_, family, seed, source, normalize(graph))
        for id_, family, seed, source, graph in benchmarks(args.smoke)
    ]
    metadata = [
        input_metadata(id_, family, seed, source, graph)
        for id_, family, seed, source, graph in cases
    ]
    output = args.output
    output.mkdir(parents=True, exist_ok=False)
    if args.fingerprint_source:
        provenance = {"source_sha256": source_fingerprints()}
    else:
        provenance = {
            "source_rev": subprocess.check_output(
                ["git", "rev-parse", "HEAD"], text=True
            ).strip()
        }
    settings = {
        **provenance,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "gurobi": gp.gurobi.version(),
        "gurobi_license": "local",
        "networkx": nx.__version__,
        "graphviz": subprocess.run(
            [dot, "-V"], capture_output=True, text=True, check=True
        ).stderr.strip(),
        "python_hash_seed": os.getenv("PYTHONHASHSEED"),
        "balance_method": constants.DEFAULT_BALANCE_METHOD,
        "threads": 1,
        "gurobi_seed": 0,
        "mip_gap": 0,
        "solve_limit_seconds": args.solve_limit,
        "case_limit_seconds": args.case_limit,
        "dag_repeats": REPEATS,
        "torus_repeats": 1,
        "smoke": args.smoke,
    }
    (output / "settings.json").write_text(json.dumps(settings, indent=2) + "\n")
    with (output / "inputs.jsonl").open("w") as stream:
        for case_info, (_, _, _, _, graph) in zip(metadata, cases, strict=True):
            stream.write(
                json.dumps(
                    {**case_info, "graph": {"nodes": graph.nodes, "edges": graph.edges}}
                )
                + "\n"
            )

    records = {}
    with (
        use_local_license(),
        create_gurobi_env() as env,
        (output / "trials.jsonl").open("w") as stream,
    ):
        for index, (case_id, _, _, _, graph) in enumerate(cases, 1):
            print(f"[{index}/{len(cases)}] {case_id}: start", flush=True)
            rows = {}
            for method in ("gansner", "dot", "torus"):
                started = perf_counter()
                try:
                    row = (
                        measure_torus(graph, env, args.solve_limit, args.case_limit)
                        if method == "torus"
                        else {
                            "status": "ok",
                            **measure_dag(graph, method, dot, args.case_limit),
                        }
                    )
                except (CaseTimeout, subprocess.TimeoutExpired):
                    row = {
                        "status": "case_timeout",
                        "seconds": perf_counter() - started,
                    }
                except (ValueError, subprocess.CalledProcessError) as error:
                    row = {
                        "status": "invalid_result",
                        "detail": str(error),
                        "seconds": perf_counter() - started,
                    }
                rows[method] = row
                stream.write(
                    json.dumps(
                        {"case_id": case_id, "method": method, **row}, allow_nan=False
                    )
                    + "\n"
                )
                stream.flush()
            records[case_id] = rows
            status = rows["torus"]["status"]
            print(
                f"[{index}/{len(cases)}] {case_id}: {status}, "
                f"torus {rows['torus']['seconds']:.3f}s",
                flush=True,
            )

    graphs = {row[0]: row[-1] for row in cases}
    collect_edge_spans(output, graphs, records)
    pairs = save_tables(output, metadata, records)
    make_figures(
        output, pairs, graphs, records, dot, dot_source, dag_preprocess, args.case_limit
    )

    if args.fingerprint_source:
        if source_fingerprints() != provenance["source_sha256"]:
            raise RuntimeError(
                "Experiment sources or input archives changed during the run"
            )
        settings["source_verified"] = True
        (output / "settings.json").write_text(json.dumps(settings, indent=2) + "\n")


if __name__ == "__main__":
    main()

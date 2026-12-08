"""Benchmark the production layer search and default balancing in isolation."""

import argparse
from contextlib import ExitStack, nullcontext
import csv
from itertools import product
import json
from math import isfinite
from pathlib import Path
import platform
from random import Random
from statistics import median
from time import perf_counter
from unittest.mock import patch

import gurobipy as gp
import matplotlib.pyplot as plt
import networkx as nx

from torus_layout import constants
from torus_layout.layering import minimize_wraps
from torus_layout.layering.balance import diff_square
from torus_layout.layering.lib.solver import (
    create_gurobi_env,
    optimize,
    use_local_license,
)
from torus_layout.layering.router import balance_layers
from torus_layout.layering.search import find_minimum_configuration
from torus_layout.models import Graph

FAMILIES = {
    "dag": "DAG",
    "forward_ring": "Ring + forward chords",
    "scc_chain": "Chain of 5-node SCCs",
    "random_ring": "Ring + random arcs",
}
CONDITIONS = [(20, 40), (40, 60), (40, 80), (40, 120), (40, 160), (80, 160)]
SEEDS = range(701, 706)
METHOD = constants.DEFAULT_BALANCE_METHOD


class UnfinishedSolve(Exception):
    pass


def generate(family, n, m, seed):
    nodes = tuple(range(n))
    backbone = set(zip(nodes, nodes[1:]))
    if family == "scc_chain":
        backbone.update((start + 4, start) for start in range(0, n, 5))
    elif family != "dag":
        backbone.add((n - 1, 0))

    candidates = []
    for u, v in product(nodes, repeat=2):
        if u == v or (u, v) in backbone:
            continue
        allowed = {
            "dag": u < v,
            "forward_ring": u < v,
            "scc_chain": u // 5 <= v // 5,
            "random_ring": True,
        }
        if allowed[family]:
            candidates.append((u, v))
    edges = backbone.union(Random(seed).sample(candidates, m - len(backbone)))
    assert len(edges) == m
    return Graph(nodes, tuple(sorted(edges)))


def measure(graph, env, limit):
    calls = []
    phase = "search"
    times = {}
    result = None
    search = None
    status = "complete"

    def instrumented_optimize(model):
        model.Params.TimeLimit = limit
        model.Params.Threads = 1
        model.Params.Seed = 0
        model.Params.MIPGap = 0
        model.update()
        call = {
            "phase": phase,
            "variables": model.NumVars,
            "constraints": model.NumConstrs,
        }
        calls.append(call)
        try:
            optimize(model)
        except gp.GurobiError as error:
            call["errno"] = error.errno
            raise
        call.update(
            status=model.Status,
            seconds=model.Runtime,
            solutions=model.SolCount,
            branch_nodes=model.NodeCount,
        )
        if model.SolCount:
            call["objective"] = model.ObjVal
        if model.Status != gp.GRB.OPTIMAL:
            if phase != "search" or model.Status != gp.GRB.INFEASIBLE:
                raise UnfinishedSolve(model.Status)

    def time_stage(action):
        started = perf_counter()
        try:
            return action()
        finally:
            times[phase] = perf_counter() - started

    with ExitStack() as stack:
        for module in (minimize_wraps, diff_square):
            stack.enter_context(
                patch.object(module, "create_gurobi_env", lambda: nullcontext(env))
            )
            stack.enter_context(patch.object(module, "optimize", instrumented_optimize))
        try:
            search = time_stage(lambda: find_minimum_configuration(graph))
            layers, wraps = search.layer_count, search.torus_count
            assert layers is not None and wraps is not None
            phase = "balance"
            result = time_stage(lambda: balance_layers(graph, wraps, layers, METHOD))
        except UnfinishedSolve as error:
            status = (
                "time_limit"
                if error.args[0] == gp.GRB.TIME_LIMIT
                else f"status_{error.args[0]}"
            )
        except gp.GurobiError as error:
            status = f"gurobi_{error.errno}"
    if result is not None:
        assert layers is not None
        ranks, flags = result.node_to_layer, result.torus_flags
        assert set(ranks) == set(graph.nodes)
        assert set(flags) == set(graph.edges)
        assert max(ranks.values()) - min(ranks.values()) < layers
        assert sum(flags.values()) == wraps
        assert all(
            ranks[v] - ranks[u] + layers * flags[u, v] >= 1 for u, v in graph.edges
        )

    return {
        "status": status,
        "stop_phase": phase if status != "complete" else None,
        "seconds": sum(times.values()),
        "search_seconds": times["search"],
        "balance_seconds": times.get("balance"),
        "layers": search.layer_count if search else None,
        "wraps": search.torus_count if search else None,
        "search_calls": sum(call["phase"] == "search" for call in calls),
    }, calls


def make_figure(rows, output):
    fig, axes = plt.subplots(1, 3, figsize=(14, 4.4), sharey=True)
    panels = [
        (
            axes[0],
            "Nodes at fixed edges / node = 2",
            "Nodes",
            "nodes",
            [row for row in rows if row["edges"] == 2 * row["nodes"]],
            [20, 40, 80],
        ),
        (
            axes[1],
            "Edges at fixed nodes = 40",
            "Edges",
            "edges",
            [row for row in rows if row["nodes"] == 40],
            [60, 80, 120, 160],
        ),
        (
            axes[2],
            "Matched structure controls",
            "Structure",
            "family",
            [row for row in rows if (row["nodes"], row["edges"]) == (40, 80)],
            list(FAMILIES),
        ),
    ]
    for ax, title, xlabel, key, subset, ticks in panels:
        for family_index, (family, label) in enumerate(FAMILIES.items()):
            xs, medians = [], []
            color = f"C{family_index}"
            for tick_index, tick in enumerate(ticks):
                group = [
                    row
                    for row in subset
                    if row[key] == tick and row["family"] == family
                ]
                x = tick_index + (0 if key == "family" else (family_index - 1.5) * 0.16)
                complete = []
                for index, row in enumerate(group):
                    finished = row["status"] == "complete"
                    marker = (
                        "o"
                        if finished
                        else ("^" if row["status"] == "time_limit" else "x")
                    )
                    ax.scatter(
                        x + (index - 2) * 0.023,
                        row["seconds"],
                        marker=marker,
                        color=color,
                        alpha=0.7,
                        s=21,
                    )
                    if finished:
                        complete.append(row["seconds"])
                if complete:
                    xs.append(x)
                    medians.append(median(complete))
            ax.plot(
                xs,
                medians,
                marker="_",
                linestyle="none",
                markersize=12,
                markeredgewidth=2.2,
                color=color,
                label=label,
            )
        ax.set(
            title=title,
            xlabel=xlabel,
            yscale="log",
            xticks=range(len(ticks)),
            xticklabels=["DAG", "Forward\nring", "SCC\nchain", "Random\nring"]
            if key == "family"
            else ticks,
        )
        ax.grid(axis="y", which="both", alpha=0.22)
    axes[0].set_ylabel("Wall time (seconds, log scale)")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(
        handles, labels, ncols=4, loc="lower center", bbox_to_anchor=(0.5, 0.055)
    )
    fig.text(
        0.5,
        0.025,
        "Circle: completed   Bar: completed median   "
        "Triangle: stopped at a solve time limit   Cross: other stop",
        ha="center",
    )
    fig.tight_layout(rect=(0, 0.13, 1, 1))
    fig.savefig(output / "runtime.png", dpi=160)
    plt.close(fig)


def make_completion_figure(rows, baseline, output, limit):
    with (baseline / "results.csv").open(newline="") as stream:
        earlier_rows = list(csv.DictReader(stream))
    if (baseline / "inputs.jsonl").read_bytes() != (
        output / "inputs.jsonl"
    ).read_bytes():
        raise ValueError("Baseline and current inputs differ")
    earlier_limit = json.loads((baseline / "settings.json").read_text())[
        "per_solve_limit_seconds"
    ]
    conditions = sorted({(row["nodes"], row["edges"]) for row in rows})
    categories = (
        ("Completed", "#397f79", lambda row: row["status"] == "complete"),
        ("Search stopped", "#dc8a37", lambda row: row["stop_phase"] == "search"),
        ("Balance stopped", "#8470ac", lambda row: row["stop_phase"] == "balance"),
    )
    fig, axes = plt.subplots(2, 2, figsize=(12, 7), sharey=True)
    for ax, (family, label) in zip(axes.flat, FAMILIES.items()):
        for index, (n, m) in enumerate(conditions):
            for sample, offset, hatch in (
                (earlier_rows, -0.19, "///"),
                (rows, 0.19, ""),
            ):
                group = [
                    row
                    for row in sample
                    if (int(row["nodes"]), int(row["edges"]), row["family"])
                    == (n, m, family)
                ]
                bottom = 0
                for name, color, matches in categories:
                    count = sum(matches(row) for row in group)
                    ax.bar(
                        index + offset,
                        count,
                        bottom=bottom,
                        width=0.33,
                        color=color,
                        edgecolor="white",
                        hatch=hatch,
                        label=name,
                    )
                    bottom += count
        ax.set(
            title=label,
            xticks=range(len(conditions)),
            xticklabels=[f"{n}, {m}" for n, m in conditions],
            yticks=range(len(SEEDS) + 1),
        )
        ax.grid(axis="y", alpha=0.2)
        ax.set_axisbelow(True)
    for ax in axes[:, 0]:
        ax.set_ylabel("Number of inputs")
    for ax in axes[1]:
        ax.set_xlabel("Nodes, edges")
    handles, labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(
        handles[:3], labels[:3], ncols=3, loc="lower center", bbox_to_anchor=(0.5, 0.04)
    )
    fig.text(
        0.5,
        0.025,
        f"Left (hatched): {earlier_limit:g} s per solve   "
        f"Right (solid): {limit:g} s per solve",
        ha="center",
    )
    fig.tight_layout(rect=(0, 0.12, 1, 1))
    fig.savefig(output / "completion_comparison.png", dpi=160)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--local-license", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--solve-limit", type=float, default=0.5)
    parser.add_argument(
        "--compare-with", type=Path, help="Output directory from an earlier run"
    )
    args = parser.parse_args()
    if not isfinite(args.solve_limit) or args.solve_limit <= 0:
        parser.error("--solve-limit must be a positive finite number")
    output = args.output
    conditions = [(20, 40)] if args.smoke else CONDITIONS
    seeds = [701] if args.smoke else list(SEEDS)
    limit = args.solve_limit
    assert METHOD == "diff_square"
    rows = []
    with use_local_license(args.local_license), create_gurobi_env() as env:
        output.mkdir(parents=True)
        settings = {
            "conditions": conditions,
            "seeds": seeds,
            "method": METHOD,
            "per_solve_limit_seconds": limit,
            "threads": 1,
            "solver_seed": 0,
            "mip_gap": 0,
            "license": "local" if args.local_license else "WLS",
            "python": platform.python_version(),
            "gurobi": gp.gurobi.version(),
            "platform": platform.platform(),
        }
        (output / "settings.json").write_text(json.dumps(settings, indent=2) + "\n")
        cases = list(product(conditions, FAMILIES, seeds))
        Random(20261203).shuffle(cases)
        with (
            (output / "inputs.jsonl").open("w") as inputs,
            (output / "calls.jsonl").open("w") as solves,
        ):
            for (n, m), family, seed in cases:
                case = f"{family}-{n}-{m}-{seed}"
                graph = generate(family, n, m, seed)
                directed = nx.DiGraph()
                directed.add_nodes_from(graph.nodes)
                directed.add_edges_from(graph.edges)
                scc_sizes = sorted(
                    map(len, nx.strongly_connected_components(directed)), reverse=True
                )
                inputs.write(
                    json.dumps(
                        {"case": case, "nodes": graph.nodes, "edges": graph.edges}
                    )
                    + "\n"
                )
                result, calls = measure(graph, env, limit)
                for number, call in enumerate(calls, 1):
                    solves.write(
                        json.dumps({"case": case, "call": number, **call}) + "\n"
                    )
                row = {
                    "case": case,
                    "family": family,
                    "nodes": n,
                    "edges": m,
                    "seed": seed,
                    "sccs": len(scc_sizes),
                    "largest_scc": scc_sizes[0],
                    **result,
                }
                rows.append(row)
                print(f"{case} {row['status']} {row['seconds']:.6f}s", flush=True)
        with (output / "results.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(
                stream, fieldnames=list(rows[0]), lineterminator="\n"
            )
            writer.writeheader()
            writer.writerows(rows)
        make_figure(rows, output)
        if args.compare_with is not None:
            make_completion_figure(rows, args.compare_with, output, limit)


if __name__ == "__main__":
    main()

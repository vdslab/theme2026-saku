"""Sequential per-stage runtime scaling benchmark for the new default torus pipeline."""

from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import ExitStack, contextmanager
import csv
import json
from pathlib import Path
import platform
from random import Random
import resource
import signal
from statistics import median
import sys
from time import perf_counter
from unittest.mock import patch

from gurobipy import GurobiError, gurobi
from matplotlib import pyplot as plt
import networkx as nx

from torus_layout import pipeline
from torus_layout.crossing import api as crossing_api
from torus_layout.layering import minimize_wraps, router as layering_router
from torus_layout.layering.balance import diff as diff_balance
from torus_layout.models import Graph, PipelineConfig
from torus_study.framework import graphviz, radial_baseline
from torus_study.stages import subdivision_metrics

FAMILIES = ("ws_ring", "scc_chain", "random", "dag")
FAMILY_LABELS = {
    "ws_ring": "Ring-oriented WS",
    "scc_chain": "SCC chain",
    "random": "General random",
    "dag": "DAG (control)",
}
FAMILY_COLORS = {
    "ws_ring": "#0e7c7b",
    "scc_chain": "#c25539",
    "random": "#4578a8",
    "dag": "#6b7280",
}


class CaseTimeout(Exception):
    pass


@contextmanager
def time_limit(seconds: float):
    def _handle(*_):
        raise CaseTimeout()

    previous = signal.signal(signal.SIGALRM, _handle)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def _peak_rss_mib() -> float:
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss / (1024**2 if sys.platform == "darwin" else 1024)


def _has_directed_cycle(nodes: list[int], edges: list[tuple[int, int]]) -> bool:
    g = nx.DiGraph()
    g.add_nodes_from(nodes)
    g.add_edges_from(edges)
    return not nx.is_directed_acyclic_graph(g)


def _shuffle_graph(
    nodes: list[int], edges: list[tuple[int, int]], rng: Random
) -> Graph:
    labels = nodes.copy()
    rng.shuffle(labels)
    relabeled = [(labels[u], labels[v]) for u, v in edges]
    rng.shuffle(relabeled)
    return Graph(tuple(nodes), tuple(relabeled))


def _make_graph(family: str, n: int, density: int, seed: int) -> Graph:
    nodes = list(range(n))
    m = n * density
    if family == "ws_ring":
        attempt = 0
        while True:
            rng = Random(seed * 100 + attempt)
            base = nx.connected_watts_strogatz_graph(n, 2 * density, 0.15, seed=rng)
            edges = [
                (u, v) if (v - u) % n <= (u - v) % n else (v, u)
                for u, v in sorted(base.edges)
            ]
            if _has_directed_cycle(nodes, edges):
                break
            attempt += 1
    elif family == "scc_chain":
        rng = Random(seed)
        blocks = [nodes[i : i + 5] for i in range(0, n, 5)]
        bidx = {u: idx for idx, b in enumerate(blocks) for u in b}
        edges = [(u, b[(i + 1) % len(b)]) for b in blocks for i, u in enumerate(b)]
        edges += [(l[-1], r[0]) for l, r in zip(blocks, blocks[1:])]
        present = set(edges)
        candidates = [
            (u, v)
            for u in nodes
            for v in nodes
            if u != v and (u, v) not in present and bidx[u] <= bidx[v]
        ]
        edges += rng.sample(candidates, m - len(edges))
    elif family == "random":
        attempt = 0
        while True:
            rng = Random(seed * 100 + attempt)
            edges = [(rng.randrange(v), v) for v in nodes[1:]]
            edges = [(u, v) if rng.randrange(2) else (v, u) for u, v in edges]
            present = set(edges)
            candidates = [
                (u, v) for u in nodes for v in nodes if u != v and (u, v) not in present
            ]
            edges += rng.sample(candidates, m - len(edges))
            if _has_directed_cycle(nodes, edges):
                break
            attempt += 1
    else:
        rng = Random(seed)
        edges = [(rng.randrange(v), v) for v in nodes[1:]]
        present = set(edges)
        candidates = [
            (u, v) for u in nodes for v in nodes if u < v and (u, v) not in present
        ]
        edges += rng.sample(candidates, m - len(edges))
    return _shuffle_graph(nodes, edges, Random(seed * 37 + hash(family) % 997))


def generate_cases(smoke: bool) -> list[dict]:
    cases: list[dict] = []
    if smoke:
        specs = [(2, (20, 40), (4001,))]
    else:
        specs = [
            (2, (20, 40, 60, 80, 100), (4001, 4002, 4003)),
            (2, (200,), (4001, 4002)),
            (4, (20, 40, 60), (4001, 4002, 4003)),
        ]
    for density, sizes, seeds in specs:
        for n in sizes:
            for seed in seeds:
                for family in FAMILIES:
                    graph = _make_graph(family, n, density, seed)
                    cases.append(
                        {
                            "id": f"{family}-{n}-{density}-{seed}",
                            "family": family,
                            "nodes": n,
                            "density": density,
                            "edges": len(graph.edges),
                            "seed": seed,
                            "graph": {
                                "nodes": list(graph.nodes),
                                "edges": [list(e) for e in graph.edges],
                            },
                        }
                    )
    return cases


@contextmanager
def _trace_solver(solve_seconds: float, *, local_license: bool):
    from torus_layout.layering.lib import solver as solver_lib

    def tracked_optimize(model):
        model.Params.TimeLimit = solve_seconds
        model.Params.Threads = 1
        model.Params.Seed = 0
        model.Params.MIPGap = 0
        model.optimize()

    with ExitStack() as stack:
        if local_license:
            stack.enter_context(solver_lib.use_local_license(True))
        stack.enter_context(patch.object(minimize_wraps, "optimize", tracked_optimize))
        stack.enter_context(patch.object(diff_balance, "optimize", tracked_optimize))
        yield


def measure_case(
    case: dict,
    solve_seconds: float,
    case_seconds: float,
    dot_exec: str,
    *,
    local_license: bool,
) -> dict:
    graph = Graph(
        tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
    )
    row = {
        "case_id": case["id"],
        "family": case["family"],
        "nodes": case["nodes"],
        "density": case["density"],
        "edges": case["edges"],
        "seed": case["seed"],
    }

    current_stage = "search"
    seam_dp_total = 0.0

    orig_search = layering_router.find_minimum_configuration
    orig_balance = layering_router.balance_layers
    orig_sub = pipeline.insert_dummy_nodes
    orig_cross = pipeline.reduce_crossings
    orig_seam = crossing_api._process_boundaries
    orig_coord = pipeline.assign_coordinates

    def wrap_search(*args, **kwargs):
        nonlocal current_stage
        current_stage = "search"
        return orig_search(*args, **kwargs)

    def wrap_balance(*args, **kwargs):
        nonlocal current_stage
        current_stage = "balance"
        return orig_balance(*args, **kwargs)

    def wrap_sub(*args, **kwargs):
        nonlocal current_stage
        current_stage = "subdivision"
        return orig_sub(*args, **kwargs)

    def wrap_cross(*args, **kwargs):
        nonlocal current_stage
        current_stage = "sifting"
        return orig_cross(*args, **kwargs)

    def wrap_seam(*args, **kwargs):
        nonlocal current_stage, seam_dp_total
        current_stage = "seam_dp"
        t0 = perf_counter()
        res = orig_seam(*args, **kwargs)
        seam_dp_total += perf_counter() - t0
        return res

    def wrap_coord(*args, **kwargs):
        nonlocal current_stage
        current_stage = "coordinates"
        return orig_coord(*args, **kwargs)

    started = perf_counter()
    try:
        with ExitStack() as stack:
            stack.enter_context(time_limit(case_seconds))
            stack.enter_context(
                _trace_solver(solve_seconds, local_license=local_license)
            )
            stack.enter_context(
                patch.object(layering_router, "find_minimum_configuration", wrap_search)
            )
            stack.enter_context(
                patch.object(layering_router, "balance_layers", wrap_balance)
            )
            stack.enter_context(patch.object(pipeline, "insert_dummy_nodes", wrap_sub))
            stack.enter_context(patch.object(pipeline, "reduce_crossings", wrap_cross))
            stack.enter_context(
                patch.object(crossing_api, "_process_boundaries", wrap_seam)
            )
            stack.enter_context(
                patch.object(pipeline, "assign_coordinates", wrap_coord)
            )
            result = pipeline.run_pipeline(graph, PipelineConfig())
        wall = perf_counter() - started
        if result is None:
            row.update(
                torus_status="no_solution",
                stop_stage=current_stage,
                total_torus_seconds=wall,
            )
        else:
            _, sub_stats = subdivision_metrics(graph, result.subdivided)
            sifting_sec = max(0.0, result.crossing_time - seam_dp_total)
            row.update(
                torus_status="ok",
                stop_stage="completed",
                seam_method_used=result.seam_method_used,
                model_layers=result.search.layer_count,
                used_layers=len(
                    {result.assignment.node_to_layer[u] for u in graph.nodes}
                ),
                dummy_nodes=sub_stats["dummy_nodes"],
                segments=len(result.subdivided.graph.edges),
                max_layer_width=max(
                    len(nodes) for nodes in result.subdivided.layers.values()
                ),
                search_seconds=round(result.search.runtime, 6),
                balance_seconds=round(max(0.0, result.balance_time), 6),
                subdivision_seconds=round(result.subdivision_time, 6),
                sifting_seconds=round(sifting_sec, 6),
                seam_dp_seconds=round(seam_dp_total, 6),
                coordinate_seconds=round(result.coordinate_time, 6),
                total_torus_seconds=round(wall, 6),
            )
    except CaseTimeout:
        row.update(
            torus_status="timeout",
            stop_stage=current_stage,
            total_torus_seconds=round(perf_counter() - started, 6),
        )
    except GurobiError as exc:
        row.update(
            torus_status="solver_error",
            stop_stage=current_stage,
            detail=str(exc),
            total_torus_seconds=round(perf_counter() - started, 6),
        )
    except Exception as exc:
        row.update(
            torus_status="error",
            stop_stage=current_stage,
            detail=str(exc),
            total_torus_seconds=round(perf_counter() - started, 6),
        )

    row["peak_rss_mib"] = round(_peak_rss_mib(), 2)

    # Graphviz dot
    try:
        dot_m, _ = graphviz(graph, dot_exec, 60.0, engine="dot", measure_geometry=False)
        row.update(dot_status="ok", dot_seconds=round(dot_m["layout_seconds"], 6))
    except Exception as exc:
        row.update(dot_status="error", dot_detail=str(exc))

    # Radial baseline
    try:
        with time_limit(case_seconds):
            t0 = perf_counter()
            from layout_common.cycle_removal import remove_cycles
            from layout_common.hierarchy import insert_dummy_nodes as rad_sub
            from radial_layout import (
                coordinate_assignment as rad_coord,
                crossing_reduction as rad_cross,
            )
            from radial_layout.layer_assignment import assign_layers as rad_assign

            acyclic = remove_cycles(graph.nodes, graph.edges)
            layout_edges = tuple(dict.fromkeys(acyclic.edges))
            ranks = rad_assign(acyclic.nodes, layout_edges)
            proper = rad_sub(acyclic.nodes, layout_edges, ranks)
            emb = rad_cross.reduce_crossings(proper.layers, proper.edges)
            rad_coord.assign_coordinates(emb)
            row.update(radial_status="ok", radial_seconds=round(perf_counter() - t0, 6))
    except CaseTimeout:
        row.update(radial_status="timeout")
    except Exception as exc:
        row.update(radial_status="error", radial_detail=str(exc))

    return row


def _write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(
            stream, fieldnames=fieldnames, extrasaction="ignore", lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)


def summarize(rows: list[dict], out_dir: Path) -> list[dict]:
    groups = defaultdict(list)
    for r in rows:
        groups[(r["density"], r["nodes"])].append(r)

    summary_rows = []
    for (density, nodes), items in sorted(groups.items()):
        ok_torus = [r for r in items if r.get("torus_status") == "ok"]
        ok_dot = [r for r in items if r.get("dot_status") == "ok"]
        ok_rad = [r for r in items if r.get("radial_status") == "ok"]
        rec = {
            "density": density,
            "nodes": nodes,
            "total": len(items),
            "torus_ok": len(ok_torus),
            "dot_ok": len(ok_dot),
            "radial_ok": len(ok_rad),
            "median_dummies": median(r["dummy_nodes"] for r in ok_torus)
            if ok_torus
            else None,
            "median_search_s": round(median(r["search_seconds"] for r in ok_torus), 4)
            if ok_torus
            else None,
            "median_balance_s": round(median(r["balance_seconds"] for r in ok_torus), 4)
            if ok_torus
            else None,
            "median_subdiv_s": round(
                median(r["subdivision_seconds"] for r in ok_torus), 4
            )
            if ok_torus
            else None,
            "median_sifting_s": round(median(r["sifting_seconds"] for r in ok_torus), 4)
            if ok_torus
            else None,
            "median_seam_dp_s": round(median(r["seam_dp_seconds"] for r in ok_torus), 4)
            if ok_torus
            else None,
            "median_coord_s": round(
                median(r["coordinate_seconds"] for r in ok_torus), 4
            )
            if ok_torus
            else None,
            "median_torus_s": round(
                median(r["total_torus_seconds"] for r in ok_torus), 4
            )
            if ok_torus
            else None,
            "median_dot_s": round(median(r["dot_seconds"] for r in ok_dot), 4)
            if ok_dot
            else None,
            "median_radial_s": round(median(r["radial_seconds"] for r in ok_rad), 4)
            if ok_rad
            else None,
            "max_rss_mib": max(r["peak_rss_mib"] for r in items),
        }
        summary_rows.append(rec)

    _write_csv(
        out_dir / "summary.csv",
        summary_rows,
        [
            "density",
            "nodes",
            "total",
            "torus_ok",
            "dot_ok",
            "radial_ok",
            "median_dummies",
            "median_search_s",
            "median_balance_s",
            "median_subdiv_s",
            "median_sifting_s",
            "median_seam_dp_s",
            "median_coord_s",
            "median_torus_s",
            "median_dot_s",
            "median_radial_s",
            "max_rss_mib",
        ],
    )
    return summary_rows


def _draw_charts(rows: list[dict], summary_rows: list[dict], out_dir: Path) -> None:
    # 1. Stage breakdown stacked bar chart
    fig, axes = plt.subplots(1, 2, figsize=(13.2, 5.0), layout="constrained")
    fig.suptitle(
        "Torus Pipeline Stage Breakdown (Median Wall Seconds of Completed Runs)",
        fontsize=13,
        color="#17334a",
    )
    stages = (
        ("median_search_s", "Step 1: Search", "#1f77b4"),
        ("median_balance_s", "Step 2: Balance (diff)", "#2ca02c"),
        ("median_sifting_s", "Step 3: Global Sifting", "#d62728"),
        ("median_seam_dp_s", "Step 3a: Joint Seam DP", "#9467bd"),
        ("median_coord_s", "Step 4: Block BK", "#8c564b"),
    )
    for ax, density, title in (
        (axes[0], 2, "Sparse (E = 2n)"),
        (axes[1], 4, "Dense (E = 4n)"),
    ):
        sub = [r for r in summary_rows if r["density"] == density]
        xs = list(range(len(sub)))
        bottom = [0.0] * len(sub)
        for key, label, color in stages:
            vals = [r[key] or 0.0 for r in sub]
            ax.bar(xs, vals, bottom=bottom, label=label, color=color, width=0.55)
            bottom = [b + v for b, v in zip(bottom, vals)]
        for idx, r in enumerate(sub):
            ax.text(
                idx,
                bottom[idx] + max(bottom) * 0.02 + 0.1,
                f"{r['torus_ok']}/{r['total']}",
                ha="center",
                va="bottom",
                fontsize=9,
            )
        ax.set_xticks(xs)
        ax.set_xticklabels([f"n={r['nodes']}" for r in sub])
        ax.set_ylabel("Median wall time (seconds)")
        ax.set_title(title)
        ax.set_ylim(0, max(bottom, default=1.0) * 1.18)
    axes[0].legend(loc="upper left", frameon=True)
    fig.savefig(out_dir / "scaling_stage_breakdown.png", dpi=160, facecolor="white")
    plt.close(fig)

    # 2. Log scaling comparison curves & dummy vs sifting scatter
    fig, (ax_curve, ax_scat) = plt.subplots(
        1, 2, figsize=(13.4, 5.0), layout="constrained"
    )
    fig.suptitle(
        "Runtime Scaling Comparison (E = 2n) and Sifting Bottleneck",
        fontsize=13,
        color="#17334a",
    )

    sparse_ok = [r for r in rows if r["density"] == 2]
    sizes = sorted({r["nodes"] for r in sparse_ok})
    for fam in FAMILIES:
        meds = []
        valid_sizes = []
        for n in sizes:
            vals = [
                r["total_torus_seconds"]
                for r in sparse_ok
                if r["family"] == fam
                and r["nodes"] == n
                and r.get("torus_status") == "ok"
            ]
            if vals:
                valid_sizes.append(n)
                meds.append(median(vals))
        if valid_sizes:
            ax_curve.plot(
                valid_sizes,
                meds,
                marker="o",
                label=f"Torus: {FAMILY_LABELS[fam]}",
                color=FAMILY_COLORS[fam],
                linewidth=1.8,
            )

    dot_meds = [
        median(
            r["dot_seconds"]
            for r in sparse_ok
            if r["nodes"] == n and r.get("dot_status") == "ok"
        )
        for n in sizes
    ]
    rad_meds = [
        median(
            r["radial_seconds"]
            for r in sparse_ok
            if r["nodes"] == n and r.get("radial_status") == "ok"
        )
        for n in sizes
    ]
    ax_curve.plot(
        sizes,
        dot_meds,
        marker="s",
        linestyle="--",
        color="#111111",
        label="Graphviz dot (all)",
        linewidth=1.6,
    )
    ax_curve.plot(
        sizes,
        rad_meds,
        marker="^",
        linestyle=":",
        color="#8b5cf6",
        label="Radial (all)",
        linewidth=1.6,
    )
    ax_curve.set_xscale("log")
    ax_curve.set_yscale("log")
    ax_curve.set_xlabel("Vertices (n)")
    ax_curve.set_ylabel("Median wall time (s, log scale)")
    ax_curve.set_title("Torus vs baselines (E = 2n)")
    ax_curve.legend(loc="upper left", fontsize=8.5, frameon=True)

    for fam in FAMILIES:
        pts = [
            (r["dummy_nodes"], max(1e-4, r["sifting_seconds"]))
            for r in rows
            if r["family"] == fam and r.get("torus_status") == "ok"
        ]
        if pts:
            ax_scat.scatter(
                [p[0] for p in pts],
                [p[1] for p in pts],
                label=FAMILY_LABELS[fam],
                color=FAMILY_COLORS[fam],
                alpha=0.8,
                s=34,
            )
    ax_scat.set_xscale("log")
    ax_scat.set_yscale("log")
    ax_scat.set_xlabel("Dummy nodes after subdivision (log scale)")
    ax_scat.set_ylabel("Global Sifting time (s, log scale)")
    ax_scat.set_title("Dummy node count vs Global Sifting runtime")
    ax_scat.legend(loc="upper left", fontsize=8.5, frameon=True)

    fig.savefig(out_dir / "scaling_comparison_curves.png", dpi=160, facecolor="white")
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dot", default="dot")
    parser.add_argument("--solve-seconds", type=float, default=10.0)
    parser.add_argument("--case-seconds", type=float, default=90.0)
    parser.add_argument("--local-license", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()

    out_dir = args.output
    out_dir.mkdir(parents=True, exist_ok=True)
    cases = generate_cases(args.smoke)

    settings = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "gurobi": ".".join(map(str, gurobi.version())),
        "license": "local" if args.local_license else "wls",
        "solve_seconds": args.solve_seconds,
        "case_seconds": args.case_seconds,
        "smoke": args.smoke,
        "total_cases": len(cases),
    }
    (out_dir / "settings.json").write_text(
        json.dumps(settings, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    with (out_dir / "inputs.jsonl").open("w", encoding="utf-8") as stream:
        for case in cases:
            stream.write(json.dumps(case, ensure_ascii=False) + "\n")

    rows: list[dict] = []
    log_path = out_dir / "run.log"
    with log_path.open("w", encoding="utf-8") as l_stream:
        for idx, case in enumerate(cases, 1):
            rec = measure_case(
                case,
                args.solve_seconds,
                args.case_seconds,
                args.dot,
                local_license=args.local_license,
            )
            rows.append(rec)
            msg = f"[{idx}/{len(cases)}] {case['id']} -> {rec.get('torus_status')} ({rec.get('total_torus_seconds')}s)"
            print(msg, flush=True)
            l_stream.write(msg + "\n")
            l_stream.flush()

    fieldnames = [
        "case_id",
        "family",
        "nodes",
        "density",
        "edges",
        "seed",
        "torus_status",
        "stop_stage",
        "seam_method_used",
        "model_layers",
        "used_layers",
        "dummy_nodes",
        "segments",
        "max_layer_width",
        "search_seconds",
        "balance_seconds",
        "subdivision_seconds",
        "sifting_seconds",
        "seam_dp_seconds",
        "coordinate_seconds",
        "total_torus_seconds",
        "peak_rss_mib",
        "dot_status",
        "dot_seconds",
        "radial_status",
        "radial_seconds",
        "detail",
        "dot_detail",
        "radial_detail",
    ]
    _write_csv(out_dir / "results.csv", rows, fieldnames)
    summary_rows = summarize(rows, out_dir)
    _draw_charts(rows, summary_rows, out_dir)


if __name__ == "__main__":
    main()

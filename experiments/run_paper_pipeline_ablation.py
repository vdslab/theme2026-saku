"""Run pipeline ablation and small-scale search oracle verification for the paper."""

from __future__ import annotations

import argparse
from collections import defaultdict
from collections.abc import Callable
from contextlib import ExitStack, contextmanager
import csv
import json
import math
from pathlib import Path
import platform
from random import Random
import signal
from statistics import median
from time import perf_counter
from unittest.mock import patch

from gurobipy import GRB, GurobiError, gurobi
from matplotlib import pyplot as plt
import networkx as nx

from torus_layout import pipeline
from torus_layout.coordinates import assign_coordinates
from torus_layout.drawing import DrawingOptions
from torus_layout.layering import (
    minimize_wraps,
    router as layering_router,
    search as layer_search,
)
from torus_layout.layering.balance import (
    diff as diff_balance,
    diff_square as diff_square_balance,
)
from torus_layout.models import (
    BalanceMethod,
    Graph,
    LayerSearchResult,
    PipelineConfig,
    PipelineResult,
)
from torus_study.drawing import show_panel, torus_panel
from torus_study.geometry import crossing_metrics, route_metrics, torus_routes
from torus_study.stages import assignment_metrics, subdivision_metrics

VARIANTS = (
    "full",
    "fixed_layers",
    "no_balance",
    "diff_square",
    "no_warm_start",
    "no_sifting",
    "no_dp",
    "standard_bk",
)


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


@contextmanager
def _trace_solver(solve_seconds: float, trace: list[dict], *, local_license: bool):
    from torus_layout.layering.lib import solver as solver_lib

    def tracked_optimize(model):
        model.Params.TimeLimit = solve_seconds
        model.Params.Threads = 1
        model.Params.Seed = 0
        model.Params.MIPGap = 0
        try:
            model.optimize()
        except GurobiError as error:
            trace.append({"model": model.ModelName, "error": str(error)})
            raise
        entry = {
            "model": model.ModelName,
            "status": model.Status,
            "sol_count": model.SolCount,
            "runtime": model.Runtime,
        }
        if model.SolCount > 0:
            entry["objective"] = model.ObjVal
        try:
            entry["bound"] = model.ObjBound
        except GurobiError:
            pass
        trace.append(entry)

    with ExitStack() as stack:
        if local_license:
            stack.enter_context(solver_lib.use_local_license(True))
        stack.enter_context(patch.object(minimize_wraps, "optimize", tracked_optimize))
        stack.enter_context(patch.object(diff_balance, "optimize", tracked_optimize))
        stack.enter_context(
            patch.object(diff_square_balance, "optimize", tracked_optimize)
        )
        yield


def _evaluate_result(graph: Graph, result, layout_seconds: float) -> dict:
    paths, sub_stats = subdivision_metrics(graph, result.subdivided)
    routes, bounds = torus_routes(
        paths, result.subdivided, result.crossing, result.coordinates
    )
    geom = crossing_metrics(routes, bounds)
    rm = route_metrics(routes, bounds)
    _, _, bw, bh = bounds
    return {
        "status": "ok",
        "seam_method_used": result.seam_method_used,
        "model_layers": result.search.layer_count,
        "used_layers": len({result.assignment.node_to_layer[u] for u in graph.nodes}),
        "x_seam_edges": rm["x_seam_edges"],
        "y_seam_edges": rm["y_seam_edges"],
        "y_seam_events": rm["y_seam_events"],
        "dummy_nodes": sub_stats["dummy_nodes"],
        "geometric_crossings": geom["geometric_crossings"],
        "bends": rm["bends"],
        "total_edge_length": rm["total_edge_length"],
        "fundamental_area": bw * bh,
        "search_seconds": result.search.runtime,
        "balance_seconds": max(0.0, result.balance_time),
        "crossing_seconds": result.crossing_time,
        "coordinate_seconds": result.coordinate_time,
        "layout_seconds": layout_seconds,
    }


def run_ablation_case(
    case: dict, solve_seconds: float, case_seconds: float, *, local_license: bool
) -> tuple[list[dict], dict]:
    graph = Graph(
        tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
    )
    base_meta = {
        "case_id": case["id"],
        "family": case["family"],
        "nodes": case["nodes"],
        "edges": case["edges"],
        "seed": case["seed"],
    }
    rows: list[dict] = []
    layouts: dict[str, PipelineResult] = {}

    def _run_variant(variant: str, fn: Callable[[], PipelineResult | None]):
        row = {**base_meta, "variant": variant}
        trace: list[dict] = []
        try:
            with ExitStack() as stack:
                stack.enter_context(time_limit(case_seconds))
                stack.enter_context(
                    _trace_solver(solve_seconds, trace, local_license=local_license)
                )
                t0 = perf_counter()
                result = fn()
                elapsed = perf_counter() - t0
            if result is None:
                row["status"] = "no_solution"
            else:
                row.update(_evaluate_result(graph, result, elapsed))
                if variant in ("full", "no_sifting", "no_dp", "standard_bk"):
                    layouts[variant] = result
        except CaseTimeout:
            row["status"] = "timeout"
        except Exception as exc:
            row["status"] = "error"
            row["detail"] = str(exc)
        rows.append(row)
        return layouts.get(variant)

    # 1. full
    full_res = _run_variant(
        "full", lambda: pipeline.run_pipeline(graph, PipelineConfig())
    )

    # 2. fixed_layers: L = min(n, ceil(sqrt(2n)))
    def _fixed_search(g, w=None, lam=None):
        n = len(g.nodes)
        fixed_l = min(n, math.ceil(math.sqrt(2 * n)))
        t0 = perf_counter()
        solved = minimize_wraps.solve_fixed_layers(
            list(g.nodes), list(set(g.edges)), fixed_l, lam
        )
        return LayerSearchResult(
            fixed_l if solved.torus_count is not None else None,
            solved.torus_count,
            perf_counter() - t0,
            solver_time=solved.assignment.runtime,
            solver_status=solved.status,
            initial_assignment=solved.assignment,
        )

    def _run_fixed():
        with patch.object(layering_router, "find_minimum_configuration", _fixed_search):
            return pipeline.run_pipeline(graph, PipelineConfig())

    _run_variant("fixed_layers", _run_fixed)

    # 3. no_balance: skip Step 2 re-optimization, reuse search.initial_assignment
    if full_res is not None and full_res.search.initial_assignment is not None:
        shared_nb = (full_res.search, full_res.search.initial_assignment)

        def _run_no_balance():
            with patch.object(pipeline, "assign_layers", return_value=shared_nb):
                return pipeline.run_pipeline(graph, PipelineConfig())

        _run_variant("no_balance", _run_no_balance)
    else:
        rows.append({**base_meta, "variant": "no_balance", "status": "skipped"})

    # 4. diff_square
    _run_variant(
        "diff_square",
        lambda: pipeline.run_pipeline(
            graph, PipelineConfig(balance_method="diff_square")
        ),
    )

    # 5. no_warm_start: disable initial_assignment in balance_layers
    orig_balance = layering_router.balance_layers

    def _balance_no_ws(
        g,
        tc,
        lc,
        method: BalanceMethod = "diff",
        *,
        w=None,
        lam=None,
        initial_assignment=None,
    ):
        return orig_balance(g, tc, lc, method, w=w, lam=lam, initial_assignment=None)

    def _run_no_ws():
        with patch.object(layering_router, "balance_layers", _balance_no_ws):
            return pipeline.run_pipeline(graph, PipelineConfig())

    _run_variant("no_warm_start", _run_no_ws)

    # Downstream variants sharing full's layering + subdivision
    if full_res is not None:
        shared_assign = (full_res.search, full_res.assignment)
        shared_sub = full_res.subdivided

        def _run_no_sifting():
            with (
                patch.object(pipeline, "assign_layers", return_value=shared_assign),
                patch.object(pipeline, "insert_dummy_nodes", return_value=shared_sub),
            ):
                return pipeline.run_pipeline(graph, PipelineConfig(rounds=0))

        _run_variant("no_sifting", _run_no_sifting)

        def _run_no_dp():
            with (
                patch.object(pipeline, "assign_layers", return_value=shared_assign),
                patch.object(pipeline, "insert_dummy_nodes", return_value=shared_sub),
            ):
                return pipeline.run_pipeline(
                    graph, PipelineConfig(optimize_seams=False, unwind_levels=True)
                )

        _run_variant("no_dp", _run_no_dp)

        def _run_standard_bk():
            with (
                patch.object(pipeline, "assign_layers", return_value=shared_assign),
                patch.object(pipeline, "insert_dummy_nodes", return_value=shared_sub),
                patch.object(
                    pipeline, "reduce_crossings", return_value=full_res.crossing
                ),
            ):
                return pipeline.run_pipeline(
                    graph, PipelineConfig(coordinate_method="brandes_koepf")
                )

        _run_variant("standard_bk", _run_standard_bk)
    else:
        for v in ("no_sifting", "no_dp", "standard_bk"):
            rows.append({**base_meta, "variant": v, "status": "skipped"})

    return rows, layouts


def _generate_12node_oracles(smoke: bool) -> list[dict]:
    seeds = (3001,) if smoke else (3001, 3002)
    families = (
        ("ws_ring", "dag")
        if smoke
        else ("ws_ring", "ws_random", "scc_chain", "random", "dag")
    )
    cases = []
    n, density = 12, 2
    for family in families:
        for seed in seeds:
            rng = Random(seed)
            nodes = list(range(n))
            m = n * density
            if family in ("ws_ring", "ws_random"):
                base = nx.connected_watts_strogatz_graph(
                    n, 2 * density, 0.15, seed=Random(seed * 101)
                )
                skel = sorted(base.edges)
                if family == "ws_ring":
                    edges = [
                        (u, v) if (v - u) % n <= (u - v) % n else (v, u)
                        for u, v in skel
                    ]
                else:
                    edges = [(u, v) if rng.randrange(2) else (v, u) for u, v in skel]
            elif family == "scc_chain":
                blocks = [nodes[i : i + 4] for i in range(0, n, 4)]
                bidx = {u: i for i, b in enumerate(blocks) for u in b}
                edges = [
                    (u, b[(i + 1) % len(b)]) for b in blocks for i, u in enumerate(b)
                ]
                edges += [(l[-1], r[0]) for l, r in zip(blocks, blocks[1:])]
                pres = set(edges)
                cands = [
                    (u, v)
                    for u in nodes
                    for v in nodes
                    if u != v and (u, v) not in pres and bidx[u] <= bidx[v]
                ]
                edges += rng.sample(cands, m - len(edges))
            elif family == "random":
                edges = [(rng.randrange(v), v) for v in nodes[1:]]
                edges = [(u, v) if rng.randrange(2) else (v, u) for u, v in edges]
                pres = set(edges)
                cands = [
                    (u, v)
                    for u in nodes
                    for v in nodes
                    if u != v and (u, v) not in pres
                ]
                edges += rng.sample(cands, m - len(edges))
            else:
                edges = [(rng.randrange(v), v) for v in nodes[1:]]
                pres = set(edges)
                cands = [
                    (u, v) for u in nodes for v in nodes if u < v and (u, v) not in pres
                ]
                edges += rng.sample(cands, m - len(edges))
            labels = nodes.copy()
            rng.shuffle(labels)
            relabeled = [(labels[u], labels[v]) for u, v in edges]
            rng.shuffle(relabeled)
            cases.append(
                {
                    "id": f"oracle-{family}-12-2-{seed}",
                    "family": family,
                    "nodes": n,
                    "edges": len(relabeled),
                    "seed": seed,
                    "graph": {"nodes": nodes, "edges": relabeled},
                }
            )
    return cases


def run_search_oracles(
    cases: list[dict], solve_seconds: float, *, local_license: bool
) -> list[dict]:
    rows = []
    for case in cases:
        graph = Graph(
            tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
        )
        nodes, edges = list(graph.nodes), list(set(graph.edges))
        bin_trace: list[dict] = []
        with _trace_solver(solve_seconds, bin_trace, local_license=local_license):
            t0 = perf_counter()
            b_res = layer_search.find_minimum_configuration(graph)
            b_sec = perf_counter() - t0

        lin_trace: list[dict] = []
        best = None
        with _trace_solver(solve_seconds, lin_trace, local_license=local_license):
            t0 = perf_counter()
            for L in range(1, len(nodes) + 1):
                solved = minimize_wraps.solve_fixed_layers(nodes, edges, L)
                if solved.torus_count is not None:
                    cand = (solved.torus_count, L)
                    if best is None or cand < best:
                        best = cand
            l_sec = perf_counter() - t0

        rows.append(
            {
                "case_id": case["id"],
                "family": case["family"],
                "nodes": case["nodes"],
                "edges": case["edges"],
                "binary_layers": b_res.layer_count,
                "binary_wraps": b_res.torus_count,
                "binary_calls": len(bin_trace),
                "binary_seconds": round(b_sec, 4),
                "linear_layers": best[1] if best else None,
                "linear_wraps": best[0] if best else None,
                "linear_calls": len(lin_trace),
                "linear_seconds": round(l_sec, 4),
                "exact_match": (b_res.torus_count, b_res.layer_count) == best,
            }
        )
    return rows


def _write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(
            stream, fieldnames=fieldnames, extrasaction="ignore", lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)


def _torus_tile_image(layout):
    options = DrawingOptions(
        dpi=160, tile_surroundings=True, show_legend=False, show_layer_labels=False
    )
    image = torus_panel(
        layout.subdivided, layout.crossing, layout.coordinates, options=options
    )
    width, height = image.width // 2, image.height // 2
    x, y = (width + 1) // 2, (height + 1) // 2
    band = round(0.32 * options.dpi)
    return image.crop(
        (
            max(0, x - band),
            max(0, y - band),
            min(image.width, x + width + band),
            min(image.height, y + height + band),
        )
    )


def _draw_ablation_pair(
    case: dict,
    left_title: str,
    left_layout,
    left_row: dict,
    right_layout,
    right_row: dict,
    out_path: Path,
) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11.6, 5.1), layout="constrained")
    fig.suptitle(
        f"Ablation: {case['id']} (V={case['nodes']}, E={case['edges']})",
        fontsize=13,
        color="#17334a",
    )
    show_panel(
        axes[0],
        _torus_tile_image(left_layout),
        f"{left_title}\n{left_row['geometric_crossings']} crossings | {left_row['bends']} bends | Y-seam {left_row['y_seam_edges']} | area {left_row['fundamental_area']:.0f}",
    )
    show_panel(
        axes[1],
        _torus_tile_image(right_layout),
        f"Full (new default)\n{right_row['geometric_crossings']} crossings | {right_row['bends']} bends | Y-seam {right_row['y_seam_edges']} | area {right_row['fundamental_area']:.0f}",
    )
    fig.savefig(out_path, dpi=160, facecolor="white")
    plt.close(fig)


def summarize(rows: list[dict], out_dir: Path) -> None:
    by_case = defaultdict(dict)
    for r in rows:
        by_case[r["case_id"]][r["variant"]] = r

    summary_rows = []
    for variant in VARIANTS:
        ok_rows = [
            r for r in rows if r["variant"] == variant and r.get("status") == "ok"
        ]
        total = sum(1 for r in rows if r["variant"] == variant)
        if not ok_rows:
            continue
        summary_rows.append(
            {
                "variant": variant,
                "ok": len(ok_rows),
                "total": total,
                "median_crossings": median(r["geometric_crossings"] for r in ok_rows),
                "median_x_seam": median(r["x_seam_edges"] for r in ok_rows),
                "median_y_seam": median(r["y_seam_edges"] for r in ok_rows),
                "median_bends": median(r["bends"] for r in ok_rows),
                "median_length": round(
                    median(r["total_edge_length"] for r in ok_rows), 2
                ),
                "median_area": round(median(r["fundamental_area"] for r in ok_rows), 1),
                "median_dummies": median(r["dummy_nodes"] for r in ok_rows),
                "median_seconds": round(
                    median(r["layout_seconds"] for r in ok_rows), 4
                ),
                "median_balance_seconds": round(
                    median(r["balance_seconds"] for r in ok_rows), 4
                ),
            }
        )
    _write_csv(
        out_dir / "summary.csv",
        summary_rows,
        [
            "variant",
            "ok",
            "total",
            "median_crossings",
            "median_x_seam",
            "median_y_seam",
            "median_bends",
            "median_length",
            "median_area",
            "median_dummies",
            "median_seconds",
            "median_balance_seconds",
        ],
    )

    paired_rows = []
    for variant in VARIANTS:
        if variant == "full":
            continue
        pairs = [
            (m["full"], m[variant])
            for m in by_case.values()
            if m.get("full", {}).get("status") == "ok"
            and m.get(variant, {}).get("status") == "ok"
        ]
        if not pairs:
            continue
        paired_rows.append(
            {
                "baseline": variant,
                "n_pairs": len(pairs),
                "crossings_improved": sum(
                    f["geometric_crossings"] < v["geometric_crossings"]
                    for f, v in pairs
                ),
                "median_crossing_diff": median(
                    f["geometric_crossings"] - v["geometric_crossings"]
                    for f, v in pairs
                ),
                "y_seam_improved": sum(
                    f["y_seam_edges"] < v["y_seam_edges"] for f, v in pairs
                ),
                "median_y_seam_diff": median(
                    f["y_seam_edges"] - v["y_seam_edges"] for f, v in pairs
                ),
                "bends_improved": sum(f["bends"] < v["bends"] for f, v in pairs),
                "median_bend_diff": median(f["bends"] - v["bends"] for f, v in pairs),
                "median_area_diff": round(
                    median(
                        f["fundamental_area"] - v["fundamental_area"] for f, v in pairs
                    ),
                    1,
                ),
                "median_dummies_diff": median(
                    f["dummy_nodes"] - v["dummy_nodes"] for f, v in pairs
                ),
                "median_seconds_diff": round(
                    median(f["layout_seconds"] - v["layout_seconds"] for f, v in pairs),
                    4,
                ),
            }
        )
    _write_csv(
        out_dir / "paired.csv",
        paired_rows,
        [
            "baseline",
            "n_pairs",
            "crossings_improved",
            "median_crossing_diff",
            "y_seam_improved",
            "median_y_seam_diff",
            "bends_improved",
            "median_bend_diff",
            "median_area_diff",
            "median_dummies_diff",
            "median_seconds_diff",
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--inputs", type=Path, default=Path("experiments/paper_ablation_inputs.jsonl")
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--solve-seconds", type=float, default=10.0)
    parser.add_argument("--case-seconds", type=float, default=120.0)
    parser.add_argument("--local-license", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()

    out_dir = args.output
    out_dir.mkdir(parents=True, exist_ok=True)
    cases = [
        json.loads(line)
        for line in args.inputs.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if args.smoke:
        seen = set()
        smoke_cases = []
        for c in cases:
            if c["nodes"] == 20 and c["family"] not in seen:
                smoke_cases.append(c)
                seen.add(c["family"])
        cases = smoke_cases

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

    all_rows: list[dict] = []
    saved_layouts: dict[str, dict[str, object]] = {}
    log_path = out_dir / "run.log"
    with log_path.open("w", encoding="utf-8") as l_stream:
        for idx, case in enumerate(cases, 1):
            rows, layouts = run_ablation_case(
                case,
                args.solve_seconds,
                args.case_seconds,
                local_license=args.local_license,
            )
            all_rows.extend(rows)
            if case["nodes"] == 20 and layouts:
                saved_layouts[case["id"]] = layouts
            msg = f"[{idx}/{len(cases)}] {case['id']} completed"
            print(msg, flush=True)
            l_stream.write(msg + "\n")
            l_stream.flush()

    oracle_cases = _generate_12node_oracles(args.smoke)
    oracle_rows = run_search_oracles(
        oracle_cases, args.solve_seconds, local_license=args.local_license
    )
    _write_csv(
        out_dir / "oracle_search.csv",
        oracle_rows,
        [
            "case_id",
            "family",
            "nodes",
            "edges",
            "binary_layers",
            "binary_wraps",
            "binary_calls",
            "binary_seconds",
            "linear_layers",
            "linear_wraps",
            "linear_calls",
            "linear_seconds",
            "exact_match",
        ],
    )

    fieldnames = [
        "case_id",
        "family",
        "nodes",
        "edges",
        "seed",
        "variant",
        "status",
        "seam_method_used",
        "model_layers",
        "used_layers",
        "x_seam_edges",
        "y_seam_edges",
        "y_seam_events",
        "dummy_nodes",
        "geometric_crossings",
        "bends",
        "total_edge_length",
        "fundamental_area",
        "search_seconds",
        "balance_seconds",
        "crossing_seconds",
        "coordinate_seconds",
        "layout_seconds",
        "detail",
    ]
    _write_csv(out_dir / "results.csv", all_rows, fieldnames)
    summarize(all_rows, out_dir)

    by_case = defaultdict(dict)
    for r in all_rows:
        by_case[r["case_id"]][r["variant"]] = r
    case_by_id = {c["id"]: c for c in cases}

    for variant, label, filename in (
        ("no_sifting", "No Sifting (rounds=0)", "ablation_sifting.png"),
        ("no_dp", "No Joint DP (UNWIND only)", "ablation_dp.png"),
        ("standard_bk", "Standard BK", "ablation_bk.png"),
    ):
        cands = [
            cid
            for cid, lays in saved_layouts.items()
            if "full" in lays
            and variant in lays
            and by_case[cid]["full"].get("status") == "ok"
            and by_case[cid][variant].get("status") == "ok"
        ]
        if not cands:
            continue
        best_cid = max(
            cands,
            key=lambda cid: (
                abs(
                    by_case[cid]["full"]["geometric_crossings"]
                    - by_case[cid][variant]["geometric_crossings"]
                )
                if variant == "no_sifting"
                else (
                    by_case[cid][variant]["y_seam_edges"]
                    - by_case[cid]["full"]["y_seam_edges"]
                )
                if variant == "no_dp"
                else (by_case[cid][variant]["bends"] - by_case[cid]["full"]["bends"])
            ),
        )
        _draw_ablation_pair(
            case_by_id[best_cid],
            label,
            saved_layouts[best_cid][variant],
            by_case[best_cid][variant],
            saved_layouts[best_cid]["full"],
            by_case[best_cid]["full"],
            out_dir / filename,
        )


if __name__ == "__main__":
    main()

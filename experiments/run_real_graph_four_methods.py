"""Compare torus (new default), cylinder, dot, and radial on 82 real graphs + TfL."""

from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import ExitStack, contextmanager
import csv
from dataclasses import replace
import json
from pathlib import Path
import platform
import signal
from statistics import median
from time import perf_counter
from typing import cast
from unittest.mock import patch

from gurobipy import GRB, GurobiError, gurobi
from matplotlib import pyplot as plt
import networkx as nx

from plot_framework_examples import draw
from run_real_graph_benchmarks import prepare
from torus_layout import pipeline
from torus_layout.crossing import count_crossings, global_sifting
from torus_layout.drawing import DrawingOptions
from torus_layout.layering import minimize_wraps
from torus_layout.layering.balance import diff as diff_balance
from torus_layout.models import Graph, PipelineConfig, PipelineResult
from torus_study.drawing import show_panel, torus_panel
from torus_study.framework import graphviz, radial_baseline
from torus_study.geometry import crossing_metrics, route_metrics, torus_routes
from torus_study.stages import assignment_metrics, subdivision_metrics

METHODS = ("torus", "cylinder", "dot", "radial")
DEFAULT_CONFIG = PipelineConfig(sifting_method="global")
CYLINDER_CONFIG = replace(DEFAULT_CONFIG, unwind_levels=False, optimize_seams=False)

CASE_STUDIES = (
    ("iscas89_circuits-s27", "ISCAS'89 s27", "case_s27_4methods.png"),
    (
        "student_government-ask-recall",
        "Student Government ask-recall",
        "case_student_gov_4methods.png",
    ),
    (
        "bank_wiring_room-rdhlp",
        "Bank Wiring Room RDHLP",
        "case_bank_wiring_4methods.png",
    ),
    ("mcgrew_preschool-none", "McGrew preschool", "case_mcgrew_4methods.png"),
    (
        "tfl-circle-hammersmith-city-outbound",
        "TfL Circle & H&C outbound",
        "case_tfl_4methods.png",
    ),
    ("aquanet-arctic-seas", "AquaNet Arctic Seas", "case_aquanet_arctic_4methods.png"),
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
        yield


def _check_optimality(
    trace: list[dict], layer_count: int | None, torus_count: int | None
) -> tuple[bool, bool]:
    search_calls = [e for e in trace if e.get("model") == "Torus_Minimize_Torus_Edges"]
    balance_calls = [e for e in trace if e.get("model") == "Torus_Balance_Diff"]
    if (
        not search_calls
        or not balance_calls
        or layer_count is None
        or torus_count is None
    ):
        return False, False
    first = search_calls[0]
    first_ok = first.get("status") == GRB.OPTIMAL or (
        first.get("objective") == torus_count
        and first.get("bound", -1) > torus_count - 1 + 1e-6
    )
    step1_ok = first_ok and all(
        c.get("status") in (GRB.OPTIMAL, GRB.INFEASIBLE) or c.get("sol_count", 0) > 0
        for c in search_calls
    )
    last_bal = balance_calls[-1]
    step2_ok = last_bal.get("status") == GRB.OPTIMAL or (
        last_bal.get("objective") is not None
        and last_bal.get("bound") is not None
        and last_bal["bound"] > round(last_bal["objective"]) - 1 + 1e-6
    )
    return step1_ok, step2_ok


def load_real_cases(cache: Path, tfl_path: Path) -> list[dict]:
    cases: list[dict] = []
    for row in prepare(cache):
        if row["screen"] != "run":
            continue
        g = nx.DiGraph()
        g.add_nodes_from(range(row["n"]))
        g.add_edges_from(row["edges"])
        cases.append(
            {
                "id": row["id"],
                "name": row["name"],
                "family": row["family"],
                "nodes": row["n"],
                "edges": row["m"],
                "scc_max": row["scc_max"],
                "is_dag": nx.is_directed_acyclic_graph(g),
                "graph_nodes": list(range(row["n"])),
                "graph_edges": [list(e) for e in row["edges"]],
            }
        )
    tfl = json.loads(tfl_path.read_text(encoding="utf-8"))
    g_tfl = nx.DiGraph()
    g_tfl.add_nodes_from(tfl["graph"]["nodes"])
    g_tfl.add_edges_from(tfl["graph"]["edges"])
    sccs_tfl = list(nx.strongly_connected_components(g_tfl))
    cases.append(
        {
            "id": tfl["id"],
            "name": "TfL Circle & H&C outbound",
            "family": "tfl",
            "nodes": len(tfl["graph"]["nodes"]),
            "edges": len(tfl["graph"]["edges"]),
            "scc_max": max(map(len, sccs_tfl)),
            "is_dag": nx.is_directed_acyclic_graph(g_tfl),
            "graph_nodes": list(tfl["graph"]["nodes"]),
            "graph_edges": [list(e) for e in tfl["graph"]["edges"]],
        }
    )
    return cases


def _graph_from(case: dict) -> Graph:
    return Graph(tuple(case["graph_nodes"]), tuple(map(tuple, case["graph_edges"])))


def _base_row(case: dict, method: str) -> dict:
    return {
        "case_id": case["id"],
        "name": case["name"],
        "family": case["family"],
        "category": "dag" if case["is_dag"] else "cyclic",
        "nodes": case["nodes"],
        "edges": case["edges"],
        "scc_max": case["scc_max"],
        "method": method,
    }


def _run_periodic(
    case: dict,
    graph: Graph,
    solve_seconds: float,
    case_seconds: float,
    *,
    local_license: bool,
) -> tuple[dict, dict, object | None]:
    trace: list[dict] = []
    torus_row = _base_row(case, "torus")
    cyl_row = _base_row(case, "cylinder")
    torus_layout_obj = None

    started = perf_counter()
    try:
        with ExitStack() as stack:
            stack.enter_context(time_limit(case_seconds))
            stack.enter_context(
                _trace_solver(solve_seconds, trace, local_license=local_license)
            )
            t0 = perf_counter()
            assigned = pipeline.assign_layers(graph, DEFAULT_CONFIG.balance_method)
            layering_wall = perf_counter() - t0
    except CaseTimeout:
        for row in (torus_row, cyl_row):
            row.update(status="layering_timeout", wall_seconds=perf_counter() - started)
        return torus_row, cyl_row, None
    except GurobiError as exc:
        for row in (torus_row, cyl_row):
            row.update(
                status="solver_error",
                detail=str(exc),
                wall_seconds=perf_counter() - started,
            )
        return torus_row, cyl_row, None

    if assigned is None:
        for row in (torus_row, cyl_row):
            row.update(status="no_assignment", wall_seconds=perf_counter() - started)
        return torus_row, cyl_row, None

    search, assignment = assigned
    step1_opt, step2_opt = _check_optimality(
        trace, search.layer_count, search.torus_count
    )
    assign_stats = assignment_metrics(
        graph, assignment, search.layer_count, search.torus_count
    )
    if assign_stats["assignment_violations"]:
        for row in (torus_row, cyl_row):
            row.update(
                status="invalid_assignment", wall_seconds=perf_counter() - started
            )
        return torus_row, cyl_row, None

    sub_t0 = perf_counter()
    subdivided = pipeline.insert_dummy_nodes(graph, assignment)
    sub_wall = perf_counter() - sub_t0
    paths, sub_stats = subdivision_metrics(graph, subdivided)
    if sub_stats["unit_span_violations"]:
        for row in (torus_row, cyl_row):
            row.update(
                status="invalid_subdivision", wall_seconds=perf_counter() - started
            )
        return torus_row, cyl_row, None

    shared_meta = {
        "search_seconds": search.runtime,
        "balance_seconds": max(0.0, layering_wall - search.runtime),
        "subdivision_seconds": sub_wall,
        "step1_optimal": step1_opt,
        "step2_optimal": step2_opt,
        "solver_optimal": step1_opt and step2_opt,
        "model_layers": search.layer_count,
        "used_layers": len({assignment.node_to_layer[u] for u in graph.nodes}),
        "dummy_nodes": sub_stats["dummy_nodes"],
    }

    score_fn = global_sifting._strip_score

    def _fixed_winding(order, winding, pair, segments, _variable, **options):
        return score_fn(order, winding, pair, segments, set(), **options)

    for method, row, cfg in (
        ("torus", torus_row, DEFAULT_CONFIG),
        ("cylinder", cyl_row, CYLINDER_CONFIG),
    ):
        row.update(shared_meta)
        m_start = perf_counter()
        try:
            with ExitStack() as stack:
                stack.enter_context(time_limit(case_seconds))
                stack.enter_context(
                    patch.object(pipeline, "assign_layers", return_value=assigned)
                )
                stack.enter_context(
                    patch.object(
                        pipeline, "insert_dummy_nodes", return_value=subdivided
                    )
                )
                if method == "cylinder":
                    stack.enter_context(
                        patch.object(global_sifting, "_strip_score", _fixed_winding)
                    )
                result = cast(PipelineResult, pipeline.run_pipeline(graph, cfg))
            routes, bounds = torus_routes(
                paths, result.subdivided, result.crossing, result.coordinates
            )
            reverse_edges = sum(
                any(b[0] <= a[0] for a, b in zip(route.points, route.points[1:]))
                for route in routes
            )
            if reverse_edges != 0:
                raise ValueError(f"reverse direction edge found: {reverse_edges}")
            if method == "cylinder" and any(route.y_wraps for route in routes):
                raise ValueError("cylinder layout produced vertical wraps")
            geom = crossing_metrics(routes, bounds)
            _, _, bw, bh = bounds
            diag = (bw**2 + bh**2) ** 0.5
            rm = route_metrics(routes, bounds)
            row.update(
                status="ok",
                seam_method_used=result.seam_method_used,
                geometric_crossings=geom["geometric_crossings"],
                crossing_edge_pairs=geom["crossing_edge_pairs"],
                overlapping_edge_pairs=geom["overlapping_edge_pairs"],
                embedding_crossings=count_crossings(result.subdivided, result.crossing),
                reverse_direction_edges=0,
                reverse_direction_fraction=0.0,
                bends=rm["bends"],
                total_edge_length=rm["total_edge_length"],
                length_per_frame_diagonal=rm["total_edge_length"] / diag
                if diag > 0
                else None,
                mean_length_per_frame_diagonal=(
                    rm["total_edge_length"] / diag / len(graph.edges)
                )
                if diag > 0
                else None,
                x_seam_edges=rm["x_seam_edges"],
                x_seam_fraction=rm["x_seam_edges"] / len(graph.edges),
                y_seam_edges=rm["y_seam_edges"],
                y_seam_fraction=rm["y_seam_edges"] / len(graph.edges),
                y_seam_events=rm["y_seam_events"],
                fundamental_area=bw * bh,
                crossing_seconds=result.crossing_time,
                coordinate_seconds=result.coordinate_time,
                layout_seconds=layering_wall
                + sub_wall
                + result.crossing_time
                + result.coordinate_time,
                wall_seconds=perf_counter() - m_start,
            )
            if method == "torus":
                torus_layout_obj = result
        except CaseTimeout:
            row.update(status="layout_timeout", wall_seconds=perf_counter() - m_start)
        except Exception as exc:
            row.update(
                status="layout_error",
                detail=str(exc),
                wall_seconds=perf_counter() - m_start,
            )
    return torus_row, cyl_row, torus_layout_obj


def _run_dot(case: dict, graph: Graph, executable: str, timeout: float) -> dict:
    row = _base_row(case, "dot")
    try:
        metrics, (routes, _) = graphviz(graph, executable, timeout, engine="dot")
        xs = {round(route.points[0][0], 3) for route in routes} | {
            round(route.points[-1][0], 3) for route in routes
        }
        row.update(
            status="ok",
            geometric_crossings=metrics["geometric_crossings"],
            crossing_edge_pairs=metrics["crossing_edge_pairs"],
            overlapping_edge_pairs=metrics["overlapping_edge_pairs"],
            reverse_direction_edges=metrics["reverse_direction_edges"],
            reverse_direction_fraction=metrics["reverse_direction_edges"]
            / len(graph.edges),
            bends=metrics["bends"],
            total_edge_length=metrics["total_edge_length"],
            length_per_frame_diagonal=metrics.get("length_per_frame_diagonal"),
            mean_length_per_frame_diagonal=(
                metrics["length_per_frame_diagonal"] / len(graph.edges)
            )
            if metrics.get("length_per_frame_diagonal")
            else None,
            used_layers=len(xs),
            x_seam_edges=0,
            x_seam_fraction=0.0,
            y_seam_edges=0,
            y_seam_fraction=0.0,
            y_seam_events=0,
            layout_seconds=metrics["layout_seconds"],
        )
    except Exception as exc:
        row.update(status="layout_error", detail=str(exc))
    return row


def _run_radial(case: dict, graph: Graph, case_seconds: float) -> dict:
    row = _base_row(case, "radial")
    try:
        with time_limit(case_seconds):
            metrics, _ = radial_baseline(graph)
        row.update(
            status="ok",
            geometric_crossings=metrics["geometric_crossings"],
            crossing_edge_pairs=metrics["crossing_edge_pairs"],
            overlapping_edge_pairs=metrics["overlapping_edge_pairs"],
            reverse_direction_edges=metrics["reverse_direction_edges"],
            reverse_direction_fraction=metrics["reverse_direction_edges"]
            / len(graph.edges),
            bends=metrics["bends"],
            total_edge_length=metrics["total_edge_length"],
            length_per_frame_diagonal=metrics.get("length_per_frame_diagonal"),
            mean_length_per_frame_diagonal=(
                metrics["length_per_frame_diagonal"] / len(graph.edges)
            )
            if metrics.get("length_per_frame_diagonal")
            else None,
            used_layers=metrics["layers"],
            dummy_nodes=metrics["dummy_nodes"],
            x_seam_edges=0,
            x_seam_fraction=0.0,
            y_seam_edges=0,
            y_seam_fraction=0.0,
            y_seam_events=0,
            layout_seconds=metrics["layout_seconds"],
        )
    except CaseTimeout:
        row.update(status="layout_timeout")
    except Exception as exc:
        row.update(status="layout_error", detail=str(exc))
    return row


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


def _recompute_cylinder(graph: Graph, torus_layout_obj):
    assigned = (torus_layout_obj.search, torus_layout_obj.assignment)
    subdivided = torus_layout_obj.subdivided
    score_fn = global_sifting._strip_score

    def _fixed_winding(order, winding, pair, segments, _variable, **options):
        return score_fn(order, winding, pair, segments, set(), **options)

    with (
        patch.object(pipeline, "assign_layers", return_value=assigned),
        patch.object(pipeline, "insert_dummy_nodes", return_value=subdivided),
        patch.object(global_sifting, "_strip_score", _fixed_winding),
    ):
        return pipeline.run_pipeline(graph, CYLINDER_CONFIG)


def _draw_case_study(
    case: dict,
    label: str,
    torus_layout_obj,
    rows_by_method: dict,
    dot_exec: str,
    out_path: Path,
) -> None:
    graph = _graph_from(case)
    cyl_layout_obj = _recompute_cylinder(graph, torus_layout_obj)
    dot_metrics, dot_geom = graphviz(graph, dot_exec, 60, engine="dot")
    rad_metrics, rad_geom = radial_baseline(graph)

    fig, axes = plt.subplots(1, 4, figsize=(18.4, 4.9), layout="constrained")
    fig.suptitle(
        f"{label} ({case['id']})  |  V={case['nodes']}, E={case['edges']}, max SCC={case['scc_max']}",
        fontsize=13,
        color="#17334a",
    )

    t_row = rows_by_method["torus"]
    c_row = rows_by_method["cylinder"]
    show_panel(
        axes[0],
        _torus_tile_image(torus_layout_obj),
        f"Torus (proposed)\n{t_row['geometric_crossings']} crossings | {t_row['bends']} bends\n"
        f"X-seam {t_row['x_seam_edges']}, Y-seam {t_row['y_seam_edges']}, rev 0",
    )
    show_panel(
        axes[1],
        _torus_tile_image(cyl_layout_obj),
        f"Cylinder (1D periodic)\n{c_row['geometric_crossings']} crossings | {c_row['bends']} bends\n"
        f"X-seam {c_row['x_seam_edges']}, Y-seam 0, rev 0",
    )
    draw(
        axes[2],
        "Graphviz dot",
        *dot_geom,
        dot_metrics["geometric_crossings"],
        rows_by_method["dot"]["used_layers"],
    )
    axes[2].set_title(
        f"Graphviz dot\n{dot_metrics['geometric_crossings']} crossings | {dot_metrics['bends']} bends\n"
        f"rev {dot_metrics['reverse_direction_edges']}",
        fontsize=11,
    )
    draw(
        axes[3],
        "Radial",
        *rad_geom,
        rad_metrics["geometric_crossings"],
        rad_metrics["layers"],
    )
    axes[3].set_title(
        f"Radial\n{rad_metrics['geometric_crossings']} crossings | {rad_metrics['bends']} bends\n"
        f"rev {rad_metrics['reverse_direction_edges']}",
        fontsize=11,
    )
    fig.savefig(out_path, dpi=160, facecolor="white")
    plt.close(fig)


def summarize(cases: list[dict], rows: list[dict], out_dir: Path) -> None:
    by_case = defaultdict(dict)
    for row in rows:
        by_case[row["case_id"]][row["method"]] = row

    completion_rows = []
    for cat in ("cyclic", "dag"):
        cat_cases = [c for c in cases if ("dag" if c["is_dag"] else "cyclic") == cat]
        for method in METHODS:
            m_rows = [by_case[c["id"]].get(method, {}) for c in cat_cases]
            ok = sum(1 for r in m_rows if r.get("status") == "ok")
            opt = sum(
                1 for r in m_rows if r.get("status") == "ok" and r.get("solver_optimal")
            )
            completion_rows.append(
                {
                    "category": cat,
                    "method": method,
                    "total": len(cat_cases),
                    "ok": ok,
                    "solver_optimal": opt,
                }
            )
    _write_csv(
        out_dir / "completion.csv",
        completion_rows,
        ["category", "method", "total", "ok", "solver_optimal"],
    )

    summary_rows = []
    for cat in ("cyclic", "dag"):
        cat_cases = [c for c in cases if ("dag" if c["is_dag"] else "cyclic") == cat]
        for method in METHODS:
            ok_rows = [
                by_case[c["id"]][method]
                for c in cat_cases
                if by_case[c["id"]].get(method, {}).get("status") == "ok"
            ]
            if not ok_rows:
                continue
            summary_rows.append(
                {
                    "category": cat,
                    "method": method,
                    "n_ok": len(ok_rows),
                    "median_crossings": median(
                        r["geometric_crossings"] for r in ok_rows
                    ),
                    "median_bends": median(r["bends"] for r in ok_rows),
                    "median_rev_fraction": round(
                        median(r["reverse_direction_fraction"] for r in ok_rows), 4
                    ),
                    "median_used_layers": median(r["used_layers"] for r in ok_rows),
                    "median_norm_edge_len": round(
                        median(
                            r["mean_length_per_frame_diagonal"]
                            for r in ok_rows
                            if r.get("mean_length_per_frame_diagonal") is not None
                        ),
                        5,
                    ),
                    "median_x_seam_frac": round(
                        median(r["x_seam_fraction"] for r in ok_rows), 4
                    ),
                    "median_y_seam_frac": round(
                        median(r["y_seam_fraction"] for r in ok_rows), 4
                    ),
                    "median_seconds": round(
                        median(r["layout_seconds"] for r in ok_rows), 4
                    ),
                }
            )
    _write_csv(
        out_dir / "summary.csv",
        summary_rows,
        [
            "category",
            "method",
            "n_ok",
            "median_crossings",
            "median_bends",
            "median_rev_fraction",
            "median_used_layers",
            "median_norm_edge_len",
            "median_x_seam_frac",
            "median_y_seam_frac",
            "median_seconds",
        ],
    )

    paired_rows = []
    for cat in ("cyclic", "dag"):
        cat_cases = [c for c in cases if ("dag" if c["is_dag"] else "cyclic") == cat]
        for base in ("cylinder", "dot", "radial"):
            pairs = [
                (by_case[c["id"]]["torus"], by_case[c["id"]][base])
                for c in cat_cases
                if by_case[c["id"]].get("torus", {}).get("status") == "ok"
                and by_case[c["id"]].get(base, {}).get("status") == "ok"
            ]
            if not pairs:
                continue
            c_diffs = [
                t["geometric_crossings"] - b["geometric_crossings"] for t, b in pairs
            ]
            b_diffs = [t["bends"] - b["bends"] for t, b in pairs]
            paired_rows.append(
                {
                    "category": cat,
                    "baseline": base,
                    "n_pairs": len(pairs),
                    "torus_fewer_crossings": sum(d < 0 for d in c_diffs),
                    "ties_crossings": sum(d == 0 for d in c_diffs),
                    "torus_more_crossings": sum(d > 0 for d in c_diffs),
                    "median_crossing_diff": median(c_diffs),
                    "torus_fewer_bends": sum(d < 0 for d in b_diffs),
                    "median_bend_diff": median(b_diffs),
                }
            )
    _write_csv(
        out_dir / "paired.csv",
        paired_rows,
        [
            "category",
            "baseline",
            "n_pairs",
            "torus_fewer_crossings",
            "ties_crossings",
            "torus_more_crossings",
            "median_crossing_diff",
            "torus_fewer_bends",
            "median_bend_diff",
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cache", type=Path, default=Path("/private/tmp/saku-real-sources")
    )
    parser.add_argument(
        "--tfl", type=Path, default=Path("experiments/tfl_outbound.json")
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dot", default="dot")
    parser.add_argument("--solve-seconds", type=float, default=10.0)
    parser.add_argument("--case-seconds", type=float, default=120.0)
    parser.add_argument("--local-license", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    out_dir = args.output
    out_dir.mkdir(parents=True, exist_ok=True)
    cases = load_real_cases(args.cache, args.tfl)
    if args.limit is not None:
        cases = cases[: args.limit]

    settings = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "gurobi": ".".join(map(str, gurobi.version())),
        "license": "local" if args.local_license else "wls",
        "solve_seconds": args.solve_seconds,
        "case_seconds": args.case_seconds,
        "total_cases": len(cases),
        "balance_method": DEFAULT_CONFIG.balance_method,
        "seam_method": DEFAULT_CONFIG.seam_method,
        "rounds": DEFAULT_CONFIG.rounds,
    }
    (out_dir / "settings.json").write_text(
        json.dumps(settings, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    rows_path = out_dir / "rows.jsonl"
    existing_rows: list[dict] = []
    done_keys: set[tuple[str, str]] = set()
    if args.resume and rows_path.exists():
        for line in rows_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                existing_rows.append(rec)
                done_keys.add((rec["case_id"], rec["method"]))

    all_rows = list(existing_rows)
    torus_layouts: dict[str, object] = {}
    log_path = out_dir / "run.log"
    with (
        rows_path.open("a" if args.resume else "w", encoding="utf-8") as r_stream,
        log_path.open("a" if args.resume else "w", encoding="utf-8") as l_stream,
    ):
        for idx, case in enumerate(cases, 1):
            graph = _graph_from(case)
            cid = case["id"]
            if (cid, "torus") not in done_keys or (cid, "cylinder") not in done_keys:
                t_row, c_row, t_layout = _run_periodic(
                    case,
                    graph,
                    args.solve_seconds,
                    args.case_seconds,
                    local_license=args.local_license,
                )
                if t_layout is not None:
                    torus_layouts[cid] = t_layout
                for row in (t_row, c_row):
                    if (cid, row["method"]) not in done_keys:
                        all_rows.append(row)
                        r_stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                        done_keys.add((cid, row["method"]))
                r_stream.flush()
            if (cid, "dot") not in done_keys:
                d_row = _run_dot(case, graph, args.dot, 60.0)
                all_rows.append(d_row)
                r_stream.write(json.dumps(d_row, ensure_ascii=False) + "\n")
                r_stream.flush()
                done_keys.add((cid, "dot"))
            if (cid, "radial") not in done_keys:
                rad_row = _run_radial(case, graph, args.case_seconds)
                all_rows.append(rad_row)
                r_stream.write(json.dumps(rad_row, ensure_ascii=False) + "\n")
                r_stream.flush()
                done_keys.add((cid, "radial"))
            msg = f"[{idx}/{len(cases)}] {cid} completed"
            print(msg, flush=True)
            l_stream.write(msg + "\n")
            l_stream.flush()

    fieldnames = [
        "case_id",
        "name",
        "family",
        "category",
        "nodes",
        "edges",
        "scc_max",
        "method",
        "status",
        "solver_optimal",
        "step1_optimal",
        "step2_optimal",
        "seam_method_used",
        "geometric_crossings",
        "crossing_edge_pairs",
        "overlapping_edge_pairs",
        "embedding_crossings",
        "reverse_direction_edges",
        "reverse_direction_fraction",
        "bends",
        "total_edge_length",
        "length_per_frame_diagonal",
        "mean_length_per_frame_diagonal",
        "model_layers",
        "used_layers",
        "dummy_nodes",
        "x_seam_edges",
        "x_seam_fraction",
        "y_seam_edges",
        "y_seam_fraction",
        "y_seam_events",
        "fundamental_area",
        "search_seconds",
        "balance_seconds",
        "subdivision_seconds",
        "crossing_seconds",
        "coordinate_seconds",
        "layout_seconds",
        "wall_seconds",
        "detail",
    ]
    _write_csv(out_dir / "results.csv", all_rows, fieldnames)
    summarize(cases, all_rows, out_dir)

    by_case = defaultdict(dict)
    for row in all_rows:
        by_case[row["case_id"]][row["method"]] = row
    case_by_id = {c["id"]: c for c in cases}

    for cid, label, filename in CASE_STUDIES:
        if cid not in case_by_id:
            continue
        if not all(by_case[cid].get(m, {}).get("status") == "ok" for m in METHODS):
            continue
        layout = torus_layouts.get(cid)
        if layout is None:
            with _trace_solver(
                args.solve_seconds, [], local_license=args.local_license
            ):
                layout = pipeline.run_pipeline(
                    _graph_from(case_by_id[cid]), DEFAULT_CONFIG
                )
        _draw_case_study(
            case_by_id[cid], label, layout, by_case[cid], args.dot, out_dir / filename
        )


if __name__ == "__main__":
    main()

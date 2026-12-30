"""Sequential coordinate-assignment comparison on fixed new-default embeddings (7 methods)."""

from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import ExitStack
import json
import math
from pathlib import Path
import platform
from statistics import median
import sys
from time import perf_counter
from unittest.mock import patch

from gurobipy import GurobiError, gurobi

from paper_supplement_common import optimize_with_retry, write_csv
from torus_layout import pipeline
from torus_layout.coordinates import assign_coordinates, optimization as coord_opt
from torus_layout.coordinates.periodic import center_in_period, drawing_period
from torus_layout.crossing import reduce_crossings
from torus_layout.crossing.seam import seam_score
from torus_layout.layering import minimize_wraps
from torus_layout.layering.balance import diff as diff_balance
from torus_layout.models import CoordinateResult, Graph, PipelineConfig
from torus_study.geometry import (
    crossing_metrics,
    displacement,
    route_metrics,
    torus_routes,
)
from torus_study.stages import subdivision_metrics

COORD_METHODS = (
    "uniform",
    "brandes_koepf",
    "brandes_koepf_blocks",
    "brandes_koepf_blocks_unsplit",
    "torus_lp",
    "torus_lp_bend",
    "torus_qp",
)


def _trace_solver(solve_seconds: float, *, local_license: bool):
    from torus_layout.layering.lib import solver as solver_lib

    def tracked_optimize(model):
        optimize_with_retry(model, solve_seconds=solve_seconds)

    stack = ExitStack()
    if local_license:
        stack.enter_context(solver_lib.use_local_license(True))
    stack.enter_context(patch.object(minimize_wraps, "optimize", tracked_optimize))
    stack.enter_context(patch.object(diff_balance, "optimize", tracked_optimize))
    stack.enter_context(patch.object(coord_opt, "optimize", tracked_optimize))
    return stack


def _uniform_coordinates(sub, crossing) -> CoordinateResult:
    layers = sorted(sub.layers)
    period = drawing_period(sub.layers, 1.0)
    y_by_node = {}
    for layer in layers:
        nodes = crossing.order[layer]
        for j, node in enumerate(nodes):
            y_by_node[node] = float(j)
    y_by_node = center_in_period(y_by_node, period, 1.0)
    positions = {}
    for i, layer in enumerate(layers):
        x = float(i)
        for node in crossing.order[layer]:
            positions[node] = (x, y_by_node[node])
    return CoordinateResult(positions, period)


def _turn_angle_deg(
    a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]
) -> float:
    dx1, dy1 = displacement(a, b)
    dx2, dy2 = displacement(b, c)
    n1 = math.hypot(dx1, dy1)
    n2 = math.hypot(dx2, dy2)
    if n1 <= 1e-12 or n2 <= 1e-12:
        return 0.0
    cos_val = max(-1.0, min(1.0, (dx1 * dx2 + dy1 * dy2) / (n1 * n2)))
    return math.degrees(math.acos(cos_val))


def _evaluate_coords(graph: Graph, sub, crossing, coords: CoordinateResult) -> dict:
    paths, _ = subdivision_metrics(graph, sub)
    routes, bounds = torus_routes(paths, sub, crossing, coords)
    geom = crossing_metrics(routes, bounds)
    rm = route_metrics(routes, bounds)
    _, _, bw, bh = bounds
    diag = math.hypot(bw, bh)

    long_cum_angles: list[float] = []
    sharp_bends = 0
    inner_segs = 0
    inner_horiz = 0
    for r in routes:
        if len(r.points) >= 3:
            cum = 0.0
            for a, b, c in zip(r.points, r.points[1:], r.points[2:]):
                ang = _turn_angle_deg(a, b, c)
                cum += ang
                if ang >= 45.0:
                    sharp_bends += 1
            long_cum_angles.append(cum)
        if len(r.points) >= 4:
            for a, b in zip(r.points[1:-1], r.points[2:-1]):
                inner_segs += 1
                if abs(b[1] - a[1]) <= 1e-6:
                    inner_horiz += 1

    return {
        "geometric_crossings": geom["geometric_crossings"],
        "overlap_edge_pairs": geom.get("overlapping_edge_pairs", 0),
        "bends": rm["bends"],
        "sharp_bends_45": sharp_bends,
        "mean_long_cum_angle": round(sum(long_cum_angles) / len(long_cum_angles), 4)
        if long_cum_angles
        else 0.0,
        "inner_segments": inner_segs,
        "inner_horizontal_ratio": round(inner_horiz / inner_segs, 4)
        if inner_segs > 0
        else 1.0,
        "total_edge_length": round(rm["total_edge_length"], 4),
        "normalized_edge_length": round(rm["total_edge_length"] / diag, 6)
        if diag > 0
        else 0.0,
        "period": round(coords.period, 4),
        "fundamental_area": round(bw * bh, 2),
    }


def _med(items: list[dict], key: str) -> float | str:
    vals = [float(r[key]) for r in items if r.get(key) not in ("", None)]
    return round(median(vals), 4) if vals else ""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--inputs",
        type=Path,
        default=Path("experiments/paper_ablation_inputs.jsonl"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("output/paper_coordinates_comparison_20261209"),
    )
    parser.add_argument("--solve-seconds", type=float, default=15.0)
    parser.add_argument("--local-license", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()

    out_dir = args.output
    out_dir.mkdir(parents=True, exist_ok=True)
    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg, flush=True)
        log_lines.append(msg)

    cases = [
        json.loads(line)
        for line in args.inputs.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if args.smoke:
        cases = cases[:2]

    rows: list[dict] = []
    log(f"=== Coordinates comparison (7 methods) on {len(cases)} graphs ===")
    for idx, case in enumerate(cases, 1):
        graph = Graph(
            tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
        )
        with _trace_solver(args.solve_seconds, local_license=args.local_license):
            res = pipeline.run_pipeline(graph, PipelineConfig())
        assert res is not None
        sub = res.subdivided
        crossing = res.crossing
        seam_used = res.seam_method_used

        for method in COORD_METHODS:
            row: dict = {
                "case_id": case["id"],
                "family": case["family"],
                "nodes": case["nodes"],
                "edges": case["edges"],
                "method": method,
                "seam_method_used": seam_used,
            }
            try:
                reps = 2 if args.smoke else (3 if method.startswith("torus_") else 5)
                timings: list[float] = []
                coords = None
                for _ in range(reps):
                    t0 = perf_counter()
                    if method == "uniform":
                        coords = _uniform_coordinates(sub, crossing)
                    elif method == "torus_lp_bend":
                        with _trace_solver(
                            args.solve_seconds, local_license=args.local_license
                        ):
                            coords = assign_coordinates(
                                sub, crossing, method="torus_lp", bend_weight=1.0
                            )
                    elif method in ("torus_lp", "torus_qp"):
                        with _trace_solver(
                            args.solve_seconds, local_license=args.local_license
                        ):
                            coords = assign_coordinates(
                                sub, crossing, method=method, bend_weight=0.0
                            )
                    else:
                        coords = assign_coordinates(sub, crossing, method=method)
                    timings.append(perf_counter() - t0)
                assert coords is not None
                row["status"] = "ok"
                row["coord_ms"] = round(median(timings) * 1000.0, 4)
                row.update(_evaluate_coords(graph, sub, crossing, coords))
            except (GurobiError, RuntimeError, Exception) as exc:
                row["status"] = "error"
                row["detail"] = str(exc)
            rows.append(row)
        log(f"[D {idx}/{len(cases)}] {case['id']} (seam={seam_used}) done")

    fields = [
        "case_id",
        "family",
        "nodes",
        "edges",
        "method",
        "status",
        "seam_method_used",
        "geometric_crossings",
        "overlap_edge_pairs",
        "bends",
        "sharp_bends_45",
        "mean_long_cum_angle",
        "inner_segments",
        "inner_horizontal_ratio",
        "total_edge_length",
        "normalized_edge_length",
        "period",
        "fundamental_area",
        "coord_ms",
        "detail",
    ]
    write_csv(out_dir / "results.csv", rows, fields)

    summary = []
    for method in COORD_METHODS:
        items = [r for r in rows if r["method"] == method]
        ok = [r for r in items if r["status"] == "ok"]
        summary.append(
            {
                "method": method,
                "ok": len(ok),
                "total": len(items),
                "median_crossings": _med(ok, "geometric_crossings"),
                "median_bends": _med(ok, "bends"),
                "median_sharp_bends_45": _med(ok, "sharp_bends_45"),
                "median_long_cum_angle": _med(ok, "mean_long_cum_angle"),
                "median_inner_horiz_ratio": _med(ok, "inner_horizontal_ratio"),
                "median_norm_length": _med(ok, "normalized_edge_length"),
                "median_area": _med(ok, "fundamental_area"),
                "median_coord_ms": _med(ok, "coord_ms"),
            }
        )
    write_csv(out_dir / "summary.csv", summary, list(summary[0].keys()))

    by_case: dict[str, dict[str, dict]] = defaultdict(dict)
    for r in rows:
        by_case[r["case_id"]][r["method"]] = r
    paired = []
    for method in COORD_METHODS:
        if method == "brandes_koepf_blocks_unsplit":
            continue
        db, da, dl = [], [], []
        for cid, m in by_case.items():
            u, v = m.get("brandes_koepf_blocks_unsplit"), m.get(method)
            if u and v and u.get("status") == "ok" and v.get("status") == "ok":
                db.append(u["bends"] - v["bends"])
                da.append(u["fundamental_area"] / v["fundamental_area"])
                dl.append(u["mean_long_cum_angle"] - v["mean_long_cum_angle"])
        paired.append(
            {
                "baseline": method,
                "n_pairs": len(db),
                "unsplit_fewer_bends": sum(1 for x in db if x < 0),
                "median_bend_diff": round(median(db), 2) if db else "",
                "median_cum_angle_diff": round(median(dl), 2) if dl else "",
                "median_area_ratio": round(median(da), 3) if da else "",
            }
        )
    write_csv(out_dir / "paired.csv", paired, list(paired[0].keys()))

    settings = {
        "python": platform.python_version(),
        "gurobi": ".".join(map(str, gurobi.version())),
        "solve_seconds": args.solve_seconds,
        "smoke": args.smoke,
        "command": " ".join(sys.argv),
    }
    (out_dir / "settings.json").write_text(
        json.dumps(settings, indent=2), encoding="utf-8"
    )
    (out_dir / "run.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

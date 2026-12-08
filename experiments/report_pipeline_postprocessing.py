"""Regenerate paired statistics and fixed-scale figures from saved outcomes."""

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
from statistics import median

from typing import cast

from compare_pipeline_postprocessing import CONFIGS, PREVIOUS, prepare, write_csv
from torus_layout.drawing import DrawingOptions
from torus_layout.models import CoordinateResult, CrossingResult, Graph
from torus_layout.subdivision import insert_dummy_nodes
from torus_study.drawing import save_comparison, torus_panel
from torus_study.geometry import route_metrics, torus_routes

METHODS = tuple(CONFIGS)
TIME_METRICS = (
    "total_seconds",
    "sifting_seconds",
    "algo2_seconds",
    "boundary_seconds",
    "coordinate_seconds",
)
GROUPS = {
    "all": "全体",
    "ring": "円環沿い",
    "random": "ランダム方向",
    "dag": "有向閉路なし",
    "public": "公開ネットワーク",
}
METRICS = {
    "geometric_crossings": "幾何交差",
    "bends": "折れ",
    "either_seam_edges": "境界を通る元辺",
    "total_edge_length": "中心線総延長",
    "dummy_inner_geometric_crossings": "ダミー間線分の幾何交差",
    "total_seconds": "後段全体（秒）",
    "sifting_seconds": "sifting（秒）",
    "algo2_seconds": "Algo2（秒）",
    "boundary_seconds": "境界処理（秒）",
    "coordinate_seconds": "座標割当（秒）",
    "pre": "初回sifting直後の埋め込み交差",
    "post": "最終境界処理後の埋め込み交差",
}


def paired_stats(values):
    return {
        "n": len(values),
        "median_delta": median(values) if values else None,
        "fewer": sum(x < 0 for x in values),
        "tied": sum(x == 0 for x in values),
        "more": sum(x > 0 for x in values),
    }


def data_row(case, method, result):
    attempts = result.get("attempts", [])
    final = next((a for a in reversed(attempts) if "post" in a), {})
    post = final.get("post", {})
    calls = {op["call"] for op in final.get("operations", [])}
    seam_used = (
        "joint"
        if "optimize_joint_seam" in calls
        else "legacy"
        if "optimize_seam" in calls
        else None
    )
    return {
        "case": case["case"],
        "family": case["family"],
        "method": method,
        **{
            k: v
            for k, v in result.items()
            if k not in ("attempts", "drawing", "geometry", "coordinates_attempts")
        },
        **result.get("geometry", {}),
        "seam_used": seam_used,
        "pre": attempts[0].get("pre", {}).get("crossings") if attempts else None,
        "post": post.get("crossings"),
        "post_boundary_edges": post.get("either_seam_edges"),
        "global_rounds": sum(a["global_rounds"] for a in attempts),
        "radial_strip_passes": sum(a["radial_strip_passes"] for a in attempts),
        "fallback_timed_stages_seconds": (
            sum(sum(a["times"].values()) for a in attempts[1:])
            + sum(
                c["seconds"]
                for c in result.get("coordinates_attempts", [])
                if c["attempt"] > 1
            )
            if attempts
            else None
        ),
        "first": bool(case["execution_order"] and case["execution_order"][0] == method),
    }


def recorded_layout(case, sub, outcome):
    """Recover local coordinates from archived lifted routes and winding."""
    saved = outcome["drawing"]
    order = next(
        attempt["post"]
        for attempt in reversed(outcome["attempts"])
        if "post" in attempt
    )
    winding = {(u, v): value for u, v, value in order["winding"]}
    crossing = CrossingResult(
        {int(layer): nodes for layer, nodes in order["order"].items()}, winding
    )
    _, _, width, period = saved["bounds"]
    chains = {tuple(edge): chain for edge, chain in case["shared"]["chains"]}
    if "positions" in saved:
        positions = {node: tuple(point) for node, point in saved["positions"]}
    else:
        positions = {node: tuple(point) for node, point in saved["nodes"]}
        for route in saved["routes"]:
            chain = chains[tuple(route["edge"])]
            x_wrap = y_wrap = 0
            for u, v, (x, y) in zip(
                chain[:-1], chain[1:], route["points"][1:], strict=True
            ):
                x_wrap += sub.torus_flags.get((u, v), False)
                y_wrap += winding.get((u, v), 0)
                positions.setdefault(v, (x - x_wrap * width, y - y_wrap * period))
    coords = CoordinateResult(positions, period)
    routes, bounds = torus_routes(chains, sub, crossing, coords)
    metrics = route_metrics(routes, bounds)
    for key in ("geometric_crossings", "bends", "either_seam_edges"):
        if metrics[key] != outcome["geometry"][key]:
            raise ValueError(
                f"{case['case']}: archived {key} differs from reconstructed layout"
            )
    return crossing, coords


def draw_pair(path, case):
    original = Graph(
        tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
    )
    (_, assignment), _ = prepare(original, cast(dict, case["shared"]))
    sub = insert_dummy_nodes(original, assignment)
    panels = []
    for method, title in zip(
        METHODS, ("Radial + Algo2 + UNWIND", "Current global"), strict=True
    ):
        outcome = case["outcomes"][method]
        metrics = outcome["geometry"]
        crossing, coords = recorded_layout(case, sub, outcome)
        image = torus_panel(
            sub,
            crossing,
            coords,
            inches_per_unit=0.37,
            options=DrawingOptions(dpi=160, node_size=120, font_size=6),
        )
        label = (
            f"{title}\nCrossings {metrics['geometric_crossings']}  |  Bends {metrics['bends']}"
            f"  |  Boundary edges {metrics['either_seam_edges']}"
        )
        panels.append((image, label))
    save_comparison(
        path,
        panels,
        title=case["case"],
        vertical=panels[0][0].width > 1.4 * max(p[0].height for p in panels),
    )


def main(output):
    records = json.loads((output / "inputs.json").read_text())
    cases = [json.loads((output / f"{r['case']}.json").read_text()) for r in records]
    with PREVIOUS.open() as stream:
        previous = {(r["case"], r["method"]): r for r in csv.DictReader(stream)}
    rows, pairs, summary, completion, examples, trial_times = [], [], [], [], [], []
    for case in cases:
        name, family = case["case"], case["family"]
        radial, global_ = (
            data_row(case, method, case["outcomes"][method]) for method in METHODS
        )
        rows.extend((radial, global_))
        complete = radial["status"] == global_["status"] == "ok"
        pair = {
            "case": name,
            "family": family,
            "complete": complete,
            "radial_status": radial["status"],
            "global_status": global_["status"],
        }
        for metric in METRICS:
            if global_.get(metric) is None or radial.get(metric) is None:
                continue
            delta = global_[metric] - radial[metric]
            if metric in TIME_METRICS:
                pair[f"{metric}_all_trials"] = delta
            if complete or metric in ("pre", "post"):
                pair[metric] = delta
        for method_row in (radial, global_):
            method = method_row["method"]
            if method_row["pre"] is not None and method_row["post"] is not None:
                pair[f"{method}_post_change"] = method_row["post"] - method_row["pre"]
        if complete:
            before = [previous[name, m]["geometric_crossings"] for m in METHODS]
            if all(before):
                pair["previous_geometry"] = int(before[1]) - int(before[0])
                pair["geometry_change"] = (
                    pair["geometric_crossings"] - pair["previous_geometry"]
                )
        pairs.append(pair)

    for group in GROUPS:
        subset = [p for p in pairs if group in ("all", p["family"])]
        for metric in (
            *METRICS,
            "previous_geometry",
            "geometry_change",
            "radial_post_change",
            "global_post_change",
        ):
            summary.append(
                {
                    "scope": group,
                    "metric": metric,
                    **paired_stats([p[metric] for p in subset if metric in p]),
                }
            )
        for metric in TIME_METRICS:
            key = f"{metric}_all_trials"
            trial_times.append(
                {
                    "scope": group,
                    "metric": metric,
                    **paired_stats([p[key] for p in subset if key in p]),
                }
            )
        complete = sum(p["complete"] for p in subset)
        completion.append(
            {
                "scope": group,
                "inputs": len(subset),
                "trials": 2 * len(subset),
                "radial_fail": sum(p["radial_status"] != "ok" for p in subset),
                "global_fail": sum(p["global_status"] != "ok" for p in subset),
                "paired_complete": complete,
            }
        )

    candidates = [p for p in pairs if p["complete"]]
    selected = []
    if candidates:
        for key in (
            min(candidates, key=lambda p: p["geometric_crossings"]),
            max(candidates, key=lambda p: p["geometric_crossings"]),
        ):
            if key["case"] not in selected:
                selected.append(key["case"])
    if (
        any(p["case"] == "ws-30-42-ring" for p in candidates)
        and "ws-30-42-ring" not in selected
    ):
        selected.append("ws-30-42-ring")
    for name in selected:
        filename = f"figure_{name}.png"
        draw_pair(output / filename, next(c for c in cases if c["case"] == name))
        examples.append({"case": name, "filename": filename, "pixels_per_layer": 72})

    write_csv(output, "measurements.csv", rows)
    write_csv(output, "paired.csv", pairs)
    write_csv(output, "summary.csv", summary)
    write_csv(output, "completion.csv", completion)
    write_csv(output, "timing_all_trials.csv", trial_times)
    write_csv(output, "examples.csv", examples)
    print("Completion", completion)
    print(
        "Seam",
        Counter((r["method"], r.get("seam_used"), r.get("fallback")) for r in rows),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    main(parser.parse_args().output)

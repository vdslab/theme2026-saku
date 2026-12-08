"""Summarize matched cyclic layouts, including unfinished and uncertified cases."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from random import Random
from statistics import median

from run_cyclic_graph_suitability import METHODS
from run_torus_study import read_lines, write_csv

METRICS = (
    "geometric_crossings",
    "crossing_edge_pairs",
    "occupied_layers",
    "mean_edge_length_frame",
    "layout_seconds",
    "reverse_fraction",
    "x_seam_fraction",
    "y_seam_fraction",
    "either_seam_fraction",
    "overlapping_edge_pairs",
)
ABLATIONS = ("no_balance", "no_sifting", "no_dp", "bk")


def records(root, partial):
    if partial:
        return [
            row
            for path in sorted((root / "workers").glob("*.done"))
            for row in read_lines(path.with_suffix(".jsonl"))
        ]
    return list(read_lines(root / "rows.jsonl"))


def cluster(case):
    # At p=0, the WS skeleton is identical up to labeling for every seed.
    if case.get("rewiring") == 0.0:
        return case["nodes"], case["edges_per_node"], 0
    return case["id"]


def paired_values(pairs, *, bootstrap=0):
    if not pairs:
        return {"pairs": 0}
    values = [left - right for _, left, right in pairs]
    info = {
        "pairs": len(values),
        "left_median": median(left for _, left, _ in pairs),
        "right_median": median(right for _, _, right in pairs),
        "median_delta": median(values),
        "lower": sum(d < -1e-8 for d in values),
        "tied": sum(abs(d) <= 1e-8 for d in values),
        "higher": sum(d > 1e-8 for d in values),
    }
    if bootstrap:
        groups = defaultdict(list)
        for (case, _, _), delta in zip(pairs, values, strict=True):
            groups[cluster(case)].append(delta)
        info["clusters"] = len(groups)
        if len(groups) >= 2:
            rng = Random(20261205)
            groups = tuple(groups.values())
            estimates = sorted(
                median(
                    delta
                    for group in rng.choices(groups, k=len(groups))
                    for delta in group
                )
                for _ in range(bootstrap)
            )
            info["median_ci_low"] = estimates[int((bootstrap - 1) * 0.025)]
            info["median_ci_high"] = estimates[int((bootstrap - 1) * 0.975)]
    return info


def groups(cases):
    items = defaultdict(list)
    for case in cases:
        cohort, family = case["cohort"], case["family"]
        items[cohort, "all"].append(case)
        items[cohort, family].append(case)
        items[cohort, f"{family}/n={case['nodes']}"].append(case)
        items[
            cohort, f"{family}/n={case['nodes']}/m/n={case['edges_per_node']}"
        ].append(case)
        items[cohort, f"n={case['nodes']}"].append(case)
        if "rewiring" in case:
            items[cohort, f"{family}/p={case['rewiring']:g}"].append(case)
    return items


def eligible(row, mode, metric):
    if metric not in row or row["status"] not in {"ok", "geometry_timeout"}:
        return False
    if mode == "certified" and row["method"] == "torus" and not row.get("certified"):
        return False
    return True


def pair_table(cases, index):
    for (cohort, group), sample in groups(cases).items():
        for left, right in (("torus", "dot"), ("torus", "radial"), ("dot", "radial")):
            for mode in (
                ("certified", "all_layouts") if left == "torus" else ("all_layouts",)
            ):
                for metric in METRICS:
                    values = []
                    for case in sample:
                        a = index.get((case["id"], left), {})
                        b = index.get((case["id"], right), {})
                        if eligible(a, mode, metric) and eligible(b, mode, metric):
                            values.append((case, a[metric], b[metric]))
                    reps = 800 if "/" not in group and metric != "layout_seconds" else 0
                    yield {
                        "cohort": cohort,
                        "group": group,
                        "left": left,
                        "right": right,
                        "mode": mode,
                        "metric": metric,
                        "inputs": len(sample),
                        **paired_values(values, bootstrap=reps),
                    }


def ws_contrasts(cases, index):
    matches = defaultdict(dict)
    for case in cases:
        if case["family"].startswith("ws_"):
            matches[
                (case["cohort"], case["nodes"], case["edges_per_node"], case["seed"])
            ][case["family"]] = case
    for key, match in sorted(matches.items()):
        if len(match) != 2:
            continue
        ring, random = match["ws_ring"], match["ws_random"]

        def skeleton(case):
            return {tuple(sorted(edge)) for edge in case["graph"]["edges"]}

        if skeleton(ring) != skeleton(random):
            raise ValueError(f"WS skeleton mismatch for {key}")
        for left, right in (("torus", "dot"), ("torus", "radial")):
            for mode in ("certified", "all_layouts"):
                for metric in METRICS:
                    observations = [
                        index.get((case["id"], method), {})
                        for case in (ring, random)
                        for method in (left, right)
                    ]
                    if not all(eligible(row, mode, metric) for row in observations):
                        continue
                    tr, br, ta, ba = (row[metric] for row in observations)
                    yield {
                        "cohort": key[0],
                        "nodes": key[1],
                        "edges_per_node": key[2],
                        "seed": key[3],
                        "mode": mode,
                        "left": left,
                        "right": right,
                        "metric": metric,
                        "ring_case": ring["id"],
                        "random_case": random["id"],
                        "p": ring["rewiring"],
                        "ring_witness": ring["witness_length"],
                        "random_witness": random["witness_length"],
                        "ring_delta": tr - br,
                        "random_delta": ta - ba,
                        "orientation_effect": (tr - br) - (ta - ba),
                    }


def metric_winners(cases, index):
    """Compare all three methods on the same inputs for each metric."""
    for case in cases:
        comparisons = [index.get((case["id"], method), {}) for method in METHODS]
        for metric in METRICS:
            for mode in ("certified", "all_layouts"):
                if not all(eligible(row, mode, metric) for row in comparisons):
                    continue
                values = {row["method"]: row[metric] for row in comparisons}
                best = min(values.values())
                yield {
                    "case": case["id"],
                    "family": case["family"],
                    "cohort": case["cohort"],
                    "nodes": case["nodes"],
                    "edges": case["edges"],
                    "mode": mode,
                    "metric": metric,
                    **values,
                    "lowest": "+".join(
                        method
                        for method, value in values.items()
                        if abs(value - best) <= 1e-8
                    ),
                }


def status_table(cases, index, methods):
    for (cohort, group), sample in groups(cases).items():
        for method in methods:
            rows = [index.get((case["id"], method), {}) for case in sample]
            counts = Counter(row.get("status", "pending") for row in rows)
            layouts = [
                row for row in rows if row.get("status") in ("ok", "geometry_timeout")
            ]
            elapsed = sorted(
                row["layout_seconds"] for row in layouts if "layout_seconds" in row
            )
            yield {
                "cohort": cohort,
                "group": group,
                "method": method,
                "inputs": len(sample),
                "layout_completed": len(layouts),
                "geometry_completed": counts["ok"],
                "search_certified": sum(
                    bool(row.get("search_certified")) for row in layouts
                ),
                "balance_certified": sum(
                    bool(row.get("balance_certified")) for row in layouts
                ),
                "fully_certified": sum(bool(row.get("certified")) for row in layouts),
                "median_seconds": median(elapsed) if elapsed else None,
                "p90_seconds": elapsed[round((len(elapsed) - 1) * 0.9)]
                if elapsed
                else None,
                "statuses": json.dumps(dict(sorted(counts.items()))),
            }


def solver_rows(root):
    logs = sorted((root / "workers").glob("*.solver*.jsonl"))
    if not logs:
        yield from read_lines(root / "solver.jsonl")
        return
    for path in logs:
        case_id = path.name.split("-torus.solver", 1)[0]
        for row in read_lines(path):
            yield {
                "case": case_id,
                "oracle": ".oracle." in path.name,
                "source": path.name,
                **row,
            }


def collect_solver(root, cases, *, write):
    metadata = {case["id"]: case for case in cases}
    counts = Counter()
    diagnoses = []
    for row in solver_rows(root):
        case_id = row["case"]
        if case_id not in metadata:
            continue
        case = metadata[case_id]
        if write:
            print(json.dumps(row), file=write)
        if row["oracle"] or ".interrupted-" in row["source"] or "status" not in row:
            continue
        status = row["status"]
        disposition = {
            2: "optimal",
            3: "infeasible_proven",
            4: "infeasible_or_unbounded",
            9: "timeout_incumbent" if row["solutions"] else "timeout_no_incumbent",
            13: "suboptimal",
        }.get(status, f"status_{status}")
        counts[
            case["cohort"],
            case["family"],
            case["nodes"],
            row["kind"],
            disposition,
            row["final"],
        ] += 1
        if status != 2:
            diagnoses.append(
                {
                    **row,
                    "cohort": case["cohort"],
                    "family": case["family"],
                    "nodes": case["nodes"],
                    "disposition": disposition,
                }
            )
    fields = ("cohort", "family", "nodes", "stage", "disposition", "final")
    return [
        {**dict(zip(fields, key, strict=True)), "trials": count}
        for key, count in sorted(counts.items())
    ], diagnoses


def ablation_table(cases, index):
    for scope in ("all", *sorted({case["family"] for case in cases})):
        sample = [
            case
            for case in cases
            if case["ablation"] and (scope == "all" or case["family"] == scope)
        ]
        for method in ABLATIONS:
            for section, metric in (
                ("assignment", "span_square_sum"),
                ("assignment", "predicted_dummies"),
                ("final", "geometric_crossings"),
                ("final", "y_seam_edges"),
                ("final", "total_edge_length"),
                ("final", "bends"),
                ("final", "fundamental_area"),
                (None, "pipeline_seconds"),
            ):
                values = []
                for case in sample:
                    full = index.get((case["id"], "full"), {})
                    variant = index.get((case["id"], method), {})
                    if full.get("status") != "ok" or variant.get("status") != "ok":
                        continue
                    a = full.get(section, {}) if section else full
                    b = variant.get(section, {}) if section else variant
                    if metric in a and metric in b:
                        values.append((case, a[metric], b[metric]))
                yield {
                    "group": scope,
                    "method": method,
                    "section": section,
                    "metric": metric,
                    "inputs": len(sample),
                    **paired_values(values),
                }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--partial", action="store_true")
    args = parser.parse_args()
    root = args.root
    cases = list(read_lines(root / "inputs.jsonl"))
    outcomes = records(root, args.partial)
    index = {(row["case"], row["method"]): row for row in outcomes}
    output = root if not args.partial else root / "partial"
    output.mkdir(exist_ok=True)
    methods = json.loads((root / "settings.json").read_text())["methods"]
    write_csv(output / "completion.csv", list(status_table(cases, index, methods)))
    if len(methods) > 1:
        write_csv(output / "paired.csv", list(pair_table(cases, index)))
        write_csv(output / "ws_orientation.csv", list(ws_contrasts(cases, index)))
        write_csv(output / "winners.csv", list(metric_winners(cases, index)))
    if any(case["ablation"] for case in cases):
        write_csv(output / "ablation.csv", list(ablation_table(cases, index)))
    if args.partial or not any((root / "workers").glob("*.solver*.jsonl")):
        solver, diagnoses = collect_solver(root, cases, write=None)
    else:
        with (output / "solver.jsonl").open("w", encoding="utf-8") as file:
            solver, diagnoses = collect_solver(root, cases, write=file)
    write_csv(output / "solver_summary.csv", solver)
    write_csv(output / "solver_nonoptimal.csv", diagnoses)
    print(
        f"{len(cases)} inputs, {len(outcomes)} condition rows, {len(diagnoses)} non-optimal solver records"
    )


if __name__ == "__main__":
    main()

"""Summarize the paired Block BK evaluation and retain per-input contrasts."""

import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
from random import Random
from statistics import median

from run_torus_study import read_lines

METRICS = (
    "bends",
    "mean_long_edge_turn_deg",
    "p90_long_edge_peak_deg",
    "sharp_bends",
    "mean_long_edge_stretch",
    "max_long_edge_peak_deg",
    "endpoint_turn_deg",
    "internal_turn_deg",
    "coordinate_bend2",
    "straight_long_edges",
    "aligned_inner_segments",
    "geometric_crossings",
    "crossing_edge_pairs",
    "overlapping_edge_pairs",
    "x_seam_edges",
    "y_seam_edges",
    "either_seam_edges",
    "total_edge_length",
    "mean_edge_length_frame",
    "fundamental_area",
    "period",
    "coordinate_seconds",
)
EPS = 1e-8
VIEWS = ("joint", "fixed", "pipeline", "split")


def write_csv(path, rows):
    rows = list(rows)
    if not rows:
        return
    keys = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="", encoding="utf-8") as file:
        destination = csv.DictWriter(file, keys, lineterminator="\n")
        destination.writeheader()
        destination.writerows(rows)


def load_runs(roots, *, partial=False):
    for root in roots:
        cases = list(read_lines(root / "inputs.jsonl"))
        if partial and not (root / "records.jsonl").is_file():
            worker = root / "workers"
            for index, case in enumerate(cases):
                recent = {
                    row["variant"]: row
                    for row in read_lines(worker / f"{index:03}.jsonl")
                }
                yield case, {"status": "running", "outcomes": recent}
        else:
            records = {row["case"]: row for row in read_lines(root / "records.jsonl")}
            for case in cases:
                yield case, records[case["id"]]


def conditions(case):
    outcomes = case.get("outcomes", {})
    if outcomes.get("joint_block", {}).get("status") == "block_order_cycle":
        return {
            "joint": ("joint_bk", "joint_block"),
            "fixed": ("legacy_bk", "legacy_block"),
            "pipeline": ("joint_bk", "legacy_block"),
            "split": ("joint_bk", "joint_split"),
        }
    return {view: ("joint_bk", "joint_block") for view in VIEWS if view != "split"}


def alias_status(record, variant):
    row = record["outcomes"].get(variant)
    if row is not None:
        return row["status"]
    early = record["outcomes"].get("worker", {})
    return early.get(
        "status", record["status"] if record["status"] != "finished" else "unrecorded"
    )


def comparisons(runs):
    for case, record in runs:
        for view, (bk, block) in conditions(record).items():
            a, b = (record["outcomes"].get(method, {}) for method in (bk, block))
            metrics = {}
            for key in METRICS:
                first, second = a.get(key), b.get(key)
                if first is not None and second is not None:
                    metrics.update(
                        {
                            f"bk_{key}": first,
                            f"block_{key}": second,
                            f"delta_{key}": second - first,
                        }
                    )
            for key in (
                "fundamental_area",
                "total_edge_length",
                "coordinate_seconds",
                "mean_long_edge_turn_deg",
            ):
                if a.get(key) and b.get(key) is not None:
                    metrics[f"ratio_{key}"] = b[key] / a[key]
            yield {
                "cohort": case["cohort"],
                "family": case["family"],
                "case": case["id"],
                "nodes": case["nodes"],
                "edges": case["edges"],
                "seed": case["seed"],
                "rewiring": case["rewiring"] if "rewiring" in case else None,
                "view": view,
                "bk_variant": bk,
                "block_variant": block,
                "bk_status": alias_status(record, bk),
                "block_status": alias_status(record, block),
                "previous_certified": case.get("previous_certified"),
                "previous_seam": case.get("previous_seam"),
                "max_dummy_chain": a.get("max_dummy_chain", b.get("max_dummy_chain")),
                "long_edges": a.get("long_edges"),
                "inner_segments": a.get("inner_segments"),
                "sifting_seconds": a.get("sifting_seconds"),
                "historical_crossings": case.get("previous_crossings"),
                **metrics,
            }


def grouped(rows):
    scope = defaultdict(list)
    for row in rows:
        cohort = row["cohort"]
        subset = [cohort, f"{cohort}/{row['family']}", f"{cohort}/n={row['nodes']}"]
        chain = row["max_dummy_chain"]
        if chain is not None:
            chain_bin = "0–1" if chain <= 1 else "2–4" if chain <= 4 else "5+"
            subset.append(f"{cohort}/max_dummy_chain={chain_bin}")
        for group in subset:
            scope[(row["view"], group)].append(row)
    return scope


def same_skeleton_key(row):
    if row["rewiring"] == 0.0 and row["family"] in ("ws_ring", "ws_random"):
        return row["family"], row["nodes"], row["edges"]
    return row["case"]


def estimate(rows, metric, repeats):
    data = [(r, r[metric]) for r in rows if metric in r]
    if not data:
        return {"pairs": 0}
    values = [value for _, value in data]
    tie = 1.0 if metric.startswith("ratio_") else 0.0
    merged = {
        "pairs": len(values),
        "median": median(values),
        "lower": sum(x < tie - EPS for x in values),
        "equal": sum(abs(x - tie) <= EPS for x in values),
        "higher": sum(x > tie + EPS for x in values),
    }
    groups = defaultdict(list)
    for row, value in data:
        groups[same_skeleton_key(row)].append(value)
    if repeats and len(groups) >= 2:
        clusters = tuple(groups.values())
        rng = Random(20261205)
        draws = sorted(
            median(
                v for cluster in rng.choices(clusters, k=len(clusters)) for v in cluster
            )
            for _ in range(repeats)
        )
        merged.update(
            clusters=len(clusters),
            ci_low=draws[int(0.025 * (repeats - 1))],
            ci_high=draws[int(0.975 * (repeats - 1))],
        )
    return merged


def summary(rows, partial):
    for (view, scope), sample in sorted(grouped(rows).items()):
        for metric in [
            *(f"delta_{m}" for m in METRICS),
            *(
                f"ratio_{m}"
                for m in (
                    "fundamental_area",
                    "total_edge_length",
                    "coordinate_seconds",
                    "mean_long_edge_turn_deg",
                )
            ),
        ]:
            repeats = 800 if scope.startswith("generated") and not partial else 0
            yield {
                "view": view,
                "scope": scope,
                "metric": metric,
                "inputs": len(sample),
                **estimate(sample, metric, repeats),
            }


def tradeoffs(rows):
    for (view, scope), sample in sorted(grouped(rows).items()):
        quality = [
            r
            for r in sample
            if {
                "delta_bends",
                "delta_mean_long_edge_turn_deg",
                "ratio_fundamental_area",
            }
            <= r.keys()
        ]
        joint = [
            r
            for r in quality
            if r["delta_bends"] < 0 and r["delta_mean_long_edge_turn_deg"] < -EPS
        ]
        bk_states = Counter(r["bk_status"] for r in sample)
        block_states = Counter(r["block_status"] for r in sample)
        yield {
            "view": view,
            "scope": scope,
            "inputs": len(sample),
            "bk_ok": bk_states["ok"],
            "block_ok": block_states["ok"],
            "bk_statuses": json.dumps(bk_states, sort_keys=True),
            "block_statuses": json.dumps(block_states, sort_keys=True),
            "quality_pairs": len(quality),
            "fewer_bends": sum(r["delta_bends"] < 0 for r in quality),
            "fewer_bends_but_more_turn": sum(
                r["delta_bends"] < 0 and r["delta_mean_long_edge_turn_deg"] > EPS
                for r in quality
            ),
            "both_fewer_bends_and_less_total_turn": len(joint),
            "both_with_peak_nonincreasing": sum(
                r["delta_p90_long_edge_peak_deg"] <= EPS for r in joint
            ),
            "both_with_area_at_most_20pct_more": sum(
                r["ratio_fundamental_area"] <= 1.20 + EPS for r in joint
            ),
            "both_with_area_at_most_50pct_more": sum(
                r["ratio_fundamental_area"] <= 1.50 + EPS for r in joint
            ),
            "both_with_area_at_most_100pct_more": sum(
                r["ratio_fundamental_area"] <= 2.00 + EPS for r in joint
            ),
            "both_with_no_area_increase": sum(
                r["ratio_fundamental_area"] <= 1.0 + EPS for r in joint
            ),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--large", type=Path)
    parser.add_argument("--partial", action="store_true")
    args = parser.parse_args()
    roots = [args.root] + ([args.large] if args.large else [])
    runs = list(load_runs(roots, partial=args.partial))
    rows = list(comparisons(runs))
    output = args.root / "partial" if args.partial else args.root
    output.mkdir(exist_ok=True)
    write_csv(output / "paired.csv", rows)
    write_csv(output / "summary.csv", summary(rows, args.partial))
    write_csv(output / "tradeoffs.csv", tradeoffs(rows))
    print(f"{len(runs)} inputs, {len(rows)} pair records")


if __name__ == "__main__":
    main()

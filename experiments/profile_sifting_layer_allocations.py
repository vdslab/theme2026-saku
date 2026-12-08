"""Replay two saved allocations of each graph with identical global sifting."""

import argparse
import json
from pathlib import Path
import platform
from statistics import median

from typing import Any

from run_sifting_boundary_ties import initial_orders, lines, run_start, subdivide
from run_torus_study import append


VARIANTS = ("as_found", "diff_square")
SOURCE = (
    "https://github.com/vdslab/theme2026-saku/blob/bcaba07f71896456932273c51c88f23f166557c4/"
    "output/layering_two_step_20261205/measurements.jsonl"
)


def extract(source):
    for row in lines(source):
        graph = row["graph"]
        ranks = {}
        for label in VARIANTS:
            outcome = row["outcomes"][label]
            rank_of = dict(outcome["ranks"])
            ranks[label] = {
                "ranks": [rank_of[u] for u in graph["nodes"]],
                "wrap_edges": outcome["wrap_edges"],
                "layers": outcome["assignment"]["layers"],
                "span_square_sum": outcome["assignment"]["span_square_sum"],
                "expected_final_crossings": outcome["drawing"]["embedding_crossings"],
            }
        if len({(r["layers"], len(r["wrap_edges"])) for r in ranks.values()}) != 1:
            raise ValueError(f"Layer or wrap budget differs for {row['id']}")
        yield {
            "case": row["id"],
            "graph": graph,
            "family": row["family"],
            "seed": row["seed"],
            "variants": ranks,
        }


def measure(row, repetitions):
    prepared = {}
    samples = {label: [] for label in VARIANTS}
    for label in VARIANTS:
        params = row["variants"][label]
        sub, _, stats = subdivide({**row, **params})
        order = initial_orders(sub.layers, sorted(sub.layers), list(sub.graph.edges))[0]
        prepared[label] = (sub, order, stats)
    for i in range(repetitions):
        for label in VARIANTS if i % 2 == 0 else reversed(VARIANTS):
            sub, order, _ = prepared[label]
            metrics, _, _ = run_start(sub, order, "barycenter")
            samples[label].append(metrics)
    results = {}
    for label in VARIANTS:
        runs = samples[label]
        first = runs[0]
        if any(
            run["crossings"] != first["crossings"]
            or run["trajectory"] != first["trajectory"]
            or run["scored_positions"] != first["scored_positions"]
            for run in runs
        ):
            raise ValueError(f"Repeated sifting varied for {row['case']} {label}")
        expected = row["variants"][label]["expected_final_crossings"]
        results[label] = {
            "status": first["status"]
            if all(run["status"] == "ok" for run in runs)
            else "timeout",
            "dummy_nodes": prepared[label][2]["dummy_nodes"],
            "span_square_sum": row["variants"][label]["span_square_sum"],
            "initial_crossings": first["trajectory"][0],
            "final_crossings": first["crossings"],
            "scored_positions": first["scored_positions"],
            "rounds": len(first["trajectory"]) - 1,
            "trajectory": first["trajectory"],
            "sifting_seconds": median(run["sifting_seconds"] for run in runs),
            "samples_seconds": [run["sifting_seconds"] for run in runs],
            "reference_match": first["crossings"] == expected,
        }
    return {"case": row["case"], "family": row["family"], "variants": results}


def summarize(rows):
    fields = (
        "dummy_nodes",
        "span_square_sum",
        "initial_crossings",
        "final_crossings",
        "scored_positions",
        "rounds",
        "sifting_seconds",
    )
    pairs = [(r["variants"]["as_found"], r["variants"]["diff_square"]) for r in rows]
    complete = [(a, b) for a, b in pairs if a["status"] == b["status"] == "ok"]
    result: dict[str, Any] = {
        "inputs": len(pairs),
        "pairs": len(complete),
        "reference_matches": sum(r["reference_match"] for pair in pairs for r in pair),
    }
    if complete:
        result["median_seconds_ratio"] = median(
            b["sifting_seconds"] / a["sifting_seconds"] for a, b in complete
        )
        for name in fields:
            differences = [b[name] - a[name] for a, b in complete]
            result[name] = {
                "median_delta": median(differences),
                "decreased": sum(d < 0 for d in differences),
                "tied": sum(d == 0 for d in differences),
                "increased": sum(d > 0 for d in differences),
            }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument(
        "--source",
        type=Path,
        help="Measurements from the two-step allocation experiment",
    )
    inputs.add_argument(
        "--replay", type=Path, help="Normalized inputs.jsonl from a prior replay"
    )
    parser.add_argument("--repetitions", type=int, default=3)
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    records = list(extract(args.source) if args.source else lines(args.replay))
    args.output.mkdir(parents=True)
    settings = {
        "source": SOURCE,
        "repetitions": args.repetitions,
        "python": platform.python_version(),
        "workers": 1,
    }
    (args.output / "settings.json").write_text(json.dumps(settings, indent=2) + "\n")
    results = []
    with (args.output / "run.log").open("w") as log:
        for row in records:
            append(args.output / "inputs.jsonl", row)
            result = measure(row, args.repetitions)
            results.append(result)
            append(args.output / "measurements.jsonl", result)
            print(f"{len(results)}/{len(records)} {row['case']}", file=log, flush=True)
    summary = {"all": summarize(results)}
    for family in sorted({r["family"] for r in results}):
        summary[family] = summarize([r for r in results if r["family"] == family])
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()

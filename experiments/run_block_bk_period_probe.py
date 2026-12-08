"""Give ordinary BK the period chosen by Block BK on the same embedding."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import median
from unittest.mock import patch

from run_torus_study import append, read_lines
from summarize_block_bk_study import write_csv
from torus_layout.coordinates.api import compute_positions
from torus_layout.models import CoordinateResult
from torus_study import block_bk
from torus_study.stages import chains_for

METRICS = (
    "bends",
    "mean_long_edge_turn_deg",
    "p90_long_edge_peak_deg",
    "sharp_bends",
    "total_edge_length",
    "fundamental_area",
    "geometric_crossings",
)


def probe(case):
    records = {}

    def record(name, values):
        records[name] = values

    layouts = block_bk.study(case, record, timings=1)
    method = "legacy" if ("legacy", "block") in layouts else "joint"
    sub, embedding, placed = layouts[method, "block"]
    from torus_layout.models import Graph

    graph = Graph(
        tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
    )
    paths = chains_for(graph, sub)

    def enlarged(graph, crossing, **_):
        y = compute_positions(
            crossing.order,
            graph.layers,
            list(graph.graph.edges),
            graph.torus_flags,
            crossing.winding_numbers,
            original_nodes=graph.original_nodes,
            period=placed.period,
        )
        return CoordinateResult(y, placed.period)

    with patch.object(block_bk, "assign_coordinates", enlarged):
        block_bk.evaluate(
            sub, paths, embedding, "bk", {"embedding": "expanded"}, record, timings=1
        )
    return {
        "case": case["id"],
        "family": case["family"],
        "nodes": case["nodes"],
        "edges": case["edges"],
        "embedding": method,
        "bk": records[f"{method}_bk"],
        "block": records[f"{method}_block"],
        "expanded": records["expanded_bk"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    cases = [
        c
        for c in read_lines(args.manifest)
        if c["id"].startswith("explore-") and c["nodes"] == 20 and c["seed"] in (0, 1)
    ]
    if len(cases) != 20:
        raise ValueError("expected the prespecified 20 cases")
    args.output.mkdir(parents=True, exist_ok=False)
    with ProcessPoolExecutor(args.jobs) as pool:
        results = list(pool.map(probe, cases))
    for row in results:
        append(args.output / "records.jsonl", row)
    pairs = []
    for row in results:
        a, b, c = (row[method] for method in ("bk", "expanded", "block"))
        assert b["period"] == c["period"]
        pairs.append(
            {
                "case": row["case"],
                "family": row["family"],
                "embedding": row["embedding"],
                **{
                    f"{method}_status": row[method]["status"]
                    for method in ("bk", "expanded", "block")
                },
                **{
                    f"{field}_{metric}": y[metric] - x[metric]
                    for field, x, y in (
                        ("expanded_minus_bk", a, b),
                        ("block_minus_expanded", b, c),
                    )
                    for metric in METRICS
                    if x.get(metric) is not None and y.get(metric) is not None
                },
            }
        )
    write_csv(args.output / "paired.csv", pairs)
    for prefix in ("expanded_minus_bk", "block_minus_expanded"):
        for metric in METRICS:
            values = [
                r[f"{prefix}_{metric}"] for r in pairs if f"{prefix}_{metric}" in r
            ]
            print(
                prefix,
                metric,
                len(values),
                median(values),
                sum(v < -1e-8 for v in values),
                sum(abs(v) <= 1e-8 for v in values),
                sum(v > 1e-8 for v in values),
            )


if __name__ == "__main__":
    main()

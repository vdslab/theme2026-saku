"""Summarize paired joint seam results and redraw representative cases."""

import argparse
from collections import Counter
from math import isclose
from pathlib import Path
from statistics import median

from run_joint_seam_dp import VARIANTS, boundary, dump, layout, prepare, read_rows
from run_pipeline_ablation import geometry
from torus_layout.drawing import DrawingOptions, create_context_image
from torus_study.drawing import save_comparison

LABELS = {
    "unwind": "UNWIND only",
    "greedy": "Greedy (fixed start)",
    "greedy8": "Greedy (8 starts)",
    "joint": "Joint DP",
}
FINAL_METRICS = (
    "geometric_crossings",
    "crossing_edge_pairs",
    "overlapping_edge_pairs",
    "x_seam_edges",
    "x_seam_segments",
    "x_seam_events",
    "y_seam_edges",
    "y_seam_segments",
    "y_seam_events",
    "total_edge_length",
    "drawn_edge_length_variance",
    "bends",
    "fundamental_area",
    "period",
    "aligned_inner_segments",
)


def distribution(values):
    if not values:
        return {"n": 0}
    return {
        "n": len(values),
        "median": median(values),
        "min": min(values),
        "max": max(values),
        "smaller": sum(value < 0 for value in values),
        "equal": sum(value == 0 for value in values),
        "larger": sum(value > 0 for value in values),
    }


def delta(current, reference):
    difference = current - reference
    return 0 if isclose(difference, 0, abs_tol=1e-7) else difference


def summarize(rows):
    conditions = {}
    for variant in VARIANTS:
        outcomes = [
            r["outcomes"].get(variant, {"status": r.get("status", "missing")})
            for r in rows
        ]
        boundary_pairs = [
            (r["outcomes"][variant], r["outcomes"]["joint"])
            for r in rows
            if r["outcomes"].get(variant, {}).get("boundary_feasible")
            and r["outcomes"]["joint"]["boundary_feasible"]
        ]
        final_pairs = [
            (a["final"], b["final"])
            for a, b in boundary_pairs
            if "final" in a and "final" in b
        ]
        tied_pairs = [
            (a, b)
            for a, b in final_pairs
            if a["y_seam_segments"] == b["y_seam_segments"]
        ]
        times = [
            outcome["boundary_seconds"] * 1000
            for outcome in outcomes
            if "boundary_seconds" in outcome
        ]
        timed_pairs = [
            (
                r["outcomes"][variant]["boundary_seconds"],
                r["outcomes"]["joint"]["boundary_seconds"],
            )
            for r in rows
            if r["outcomes"]
        ]
        conditions[variant] = {
            "boundary_feasible": sum(
                o.get("boundary_feasible", False) for o in outcomes
            ),
            "statuses": Counter(o["status"] for o in outcomes),
            "boundary_ms": distribution(times),
            "boundary_time_ratio_to_joint": distribution(
                [a / b for a, b in timed_pairs]
            ),
            "objective_gap": distribution(
                [a["y_seam_segments"] - b["y_seam_segments"] for a, b in boundary_pairs]
            ),
            "completed_metrics_delta": {
                metric: distribution(
                    [delta(a[metric], b[metric]) for a, b in final_pairs]
                )
                for metric in FINAL_METRICS
            },
            "tied_objective_metrics_delta": {
                metric: distribution(
                    [delta(a[metric], b[metric]) for a, b in tied_pairs]
                )
                for metric in FINAL_METRICS
            },
        }
        if variant == "joint":
            conditions[variant]["legacy_fallback"] = Counter(
                o["legacy_fallback"]["status"]
                for o in outcomes
                if "legacy_fallback" in o
            )
    return {"cases": len(rows), "conditions": conditions}


def default_path(rows):
    statuses = Counter()
    pairs = []
    for row in rows:
        joint = row["outcomes"].get("joint", {})
        fallback = joint.get("legacy_fallback", {})
        completed = joint.get("final", fallback.get("final"))
        if completed is None:
            statuses[joint.get("status", row.get("status", "missing"))] += 1
            continue
        statuses["legacy" if fallback else "joint"] += 1
        unwind = row["outcomes"]["unwind"].get("final")
        if unwind is not None:
            pairs.append((completed, unwind))
    return {
        "statuses": statuses,
        "delta_from_unwind": {
            metric: distribution([delta(a[metric], b[metric]) for a, b in pairs])
            for metric in FINAL_METRICS
        },
    }


def select_examples(rows):
    readable = [r for r in rows if r["edges"] <= 60 and r["nodes"] <= 30]

    def choose(source, variant, predicate, rank):
        paired = [
            (r, r["outcomes"][variant]["final"], r["outcomes"]["joint"]["final"])
            for r in source
            if "final" in r["outcomes"].get(variant, {})
            and "final" in r["outcomes"]["joint"]
        ]
        return max(
            (item for item in paired if predicate(item[1], item[2])),
            key=lambda item: rank(item[1], item[2]),
            default=None,
        )

    for name, variant, source in (
        ("unwind", "unwind", readable),
        ("greedy8_gap", "greedy8", readable),
    ):
        item = choose(
            source,
            variant,
            lambda a, b: a["y_seam_segments"] > b["y_seam_segments"],
            lambda a, b: a["y_seam_segments"] - b["y_seam_segments"],
        )
        if item:
            yield name, variant, item[0]
    item = choose(
        readable,
        "greedy8",
        lambda a, b: (
            a["y_seam_segments"] == b["y_seam_segments"] and a["y_seam_segments"] > 0
        ),
        lambda a, b: (
            abs(a["y_seam_edges"] - b["y_seam_edges"]),
            abs(a["fundamental_area"] - b["fundamental_area"]),
            abs(a["bends"] - b["bends"]),
        ),
    )
    if item:
        yield "same_seam_cost", "greedy8", item[0]


def plot(output, inputs, selections):
    figures = output / "figures"
    figures.mkdir(exist_ok=True)
    metadata = []
    for name, comparison, row in selections:
        sub, paths, raw = prepare(inputs[row["id"]])
        variants = (comparison, "joint")
        drawings = {}
        for variant in variants:
            embedding = boundary(variant, sub, raw)
            status, placed = layout(sub, embedding)
            assert status == "ok"
            measured = geometry(sub, paths, embedding, placed)
            saved = row["outcomes"][variant]["final"]
            assert all(delta(measured[key], saved[key]) == 0 for key in FINAL_METRICS)
            drawings[variant] = embedding, placed
        width = len(sub.layers)
        height = max(placed.period for _, placed in drawings.values())
        x_inches = 2.8 / width
        y_inches = min(2.8 / height, x_inches)
        panels = []
        for variant in variants:
            embedding, placed = drawings[variant]
            options = DrawingOptions(
                dpi=160,
                figsize=(x_inches * width, y_inches * placed.period),
                display_aspect=y_inches / x_inches,
                node_size=49,
                font_size=4.7,
                edge_width=0.48,
            )
            image = create_context_image(sub, embedding, placed, options=options)
            w, h = image.width // 2, image.height // 2
            x, y = (w + 1) // 2, (h + 1) // 2
            band = round(0.2 * options.dpi)
            image = image.crop(
                (
                    max(0, x - band),
                    max(0, y - band),
                    min(image.width, x + w + band),
                    min(image.height, y + h + band),
                )
            )
            values = row["outcomes"][variant]["final"]
            label = (
                f"{LABELS[variant]}\n{values['y_seam_segments']} seam segments"
                f" | {values['y_seam_edges']} affected edges\n"
                f"{values['geometric_crossings']} crossings | area {values['fundamental_area']:.0f}"
            )
            panels.append((image, label))
        path = figures / f"{name}.png"
        save_comparison(path, panels, title=row["id"])
        metadata.append(
            {
                "example": name,
                "file": str(path.relative_to(output)),
                "id": row["id"],
                "variants": {v: row["outcomes"][v]["final"] for v in variants},
            }
        )
    dump(figures / "examples.json", metadata)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    output = args.output
    results = read_rows(output / "measurements.jsonl")
    actual = [r for r in results if r["cohort"] != "stress"]
    stress = [r for r in results if r["cohort"] == "stress"]
    cohorts = {"all": summarize(actual)}
    cohorts["default_path"] = default_path(actual)
    for name in sorted({r["cohort"] for r in actual}):
        cohorts[name] = summarize([r for r in actual if r["cohort"] == name])
    for size in sorted({r["nodes"] for r in actual if r["cohort"] == "generated"}):
        cohorts[f"generated-{size}"] = summarize(
            [r for r in actual if r["cohort"] == "generated" and r["nodes"] == size]
        )
    cohorts["stress_widths"] = {
        width: summarize([r for r in stress if r["id"].split("-")[1] == width])
        for width in ("8", "16", "32", "64", "128")
    }
    inputs = {r["id"]: r for r in read_rows(output / "inputs.jsonl")}
    dump(output / "summary.json", cohorts)
    plot(output, inputs, select_examples(actual))


if __name__ == "__main__":
    main()

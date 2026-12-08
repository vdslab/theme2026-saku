"""Draw matched examples and aggregate trade-offs without rerunning Gurobi."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
from statistics import median
from typing import cast
from unittest.mock import patch

from matplotlib import pyplot as plt

from plot_framework_examples import draw
from run_pipeline_ablation import CONFIGS, geometry
from run_torus_study import read_lines
from summarize_cyclic_graph_suitability import records
from torus_layout import pipeline
from torus_layout.drawing import DrawingOptions
from torus_layout.models import (
    Graph,
    LayerAssignmentResult,
    LayerSearchResult,
    PipelineResult,
)
from torus_study.drawing import show_panel, torus_panel
from torus_study.framework import graphviz, radial_baseline
from torus_study.geometry import crossing_metrics, torus_routes
from torus_study.stages import subdivision_metrics

LABELS = {
    "ws_ring": "Ring-oriented WS",
    "ws_random": "Random-oriented WS",
    "random": "General random",
    "scc_chain": "SCC chain",
    "planted_cycle": "Planted long cycle",
}
COLORS = {
    "ws_ring": "#176c73",
    "ws_random": "#4578a8",
    "random": "#7c7094",
    "scc_chain": "#bb742a",
    "planted_cycle": "#9f5169",
}


def recreate(graph, record, config=None):
    used = LayerSearchResult(record["layers"], record["rank_wrap_edges"], 0)
    wrap = set(map(tuple, record["wrap_edges"]))
    assignment = LayerAssignmentResult(
        dict(record["ranks"]), {edge: edge in wrap for edge in graph.edges}, 0
    )
    with patch.object(pipeline, "assign_layers", return_value=(used, assignment)):
        return cast(PipelineResult, pipeline.run_pipeline(graph, config))


def torus_figure(ax, layout, title):
    options = DrawingOptions(
        dpi=160, tile_surroundings=True, show_legend=False, show_layer_labels=False
    )
    image = torus_panel(
        layout.subdivided, layout.crossing, layout.coordinates, options=options
    )
    width, height = image.width // 2, image.height // 2
    x, y = (width + 1) // 2, (height + 1) // 2
    band = round(0.3 * options.dpi)
    image = image.crop(
        (
            max(0, x - band),
            max(0, y - band),
            min(image.width, x + width + band),
            min(image.height, y + height + band),
        )
    )
    show_panel(ax, image, title)


def matched_example(case, records_by_method, settings, directory):
    graph = Graph(
        tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
    )
    record = records_by_method["torus"]
    layout = recreate(graph, record)
    chains, _ = subdivision_metrics(graph, layout.subdivided)
    routes, bounds = torus_routes(
        chains, layout.subdivided, layout.crossing, layout.coordinates
    )
    crossings = crossing_metrics(routes, bounds)["geometric_crossings"]
    if crossings != record["geometric_crossings"]:
        raise ValueError(f"torus replay mismatch for {case['id']}")
    figure, axes = plt.subplots(1, 3, figsize=(14.4, 5.05), layout="constrained")
    figure.suptitle(
        f"{LABELS[case['family']]}  |  {case['nodes']} vertices, {case['edges']} edges"
        f"  |  cycle witness: {case['witness_length']} vertices",
        size=15,
        color="#17334a",
    )
    torus_figure(
        axes[0],
        layout,
        f"Torus\n{crossings} crossings  |  {record['occupied_layers']} occupied layers",
    )
    for method, title, function, axis in (
        (
            "dot",
            "Graphviz dot",
            lambda: graphviz(graph, settings["dot"], settings["dot_seconds"]),
            axes[1],
        ),
        ("radial", "Radial", lambda: radial_baseline(graph), axes[2]),
    ):
        metrics, geometry_routes = function()
        saved = records_by_method[method]
        if metrics["geometric_crossings"] != saved["geometric_crossings"]:
            raise ValueError(f"{method} replay mismatch for {case['id']}")
        draw(
            axis,
            title,
            *geometry_routes,
            metrics["geometric_crossings"],
            saved["occupied_layers"],
        )
    figure.savefig(directory / f"{case['id']}.png", dpi=160, facecolor="white")
    plt.close(figure)


def choose_cases(cases, index):
    cohort = (
        "cycle_control"
        if cases and cases[0]["cohort"] == "cycle_control"
        else "explore"
    )
    eligible = [
        case
        for case in cases
        if case["nodes"] == 20
        and case["cohort"] == cohort
        and index.get((case["id"], "torus"), {}).get("certified")
        and all(
            index.get((case["id"], method), {}).get("status") == "ok"
            for method in ("torus", "dot", "radial")
        )
    ]
    by_key = {
        (case["family"], case["edges_per_node"], case["seed"]): case
        for case in eligible
    }

    def difference(case):
        return (
            index[case["id"], "torus"]["geometric_crossings"]
            - index[case["id"], "dot"]["geometric_crossings"]
        )

    rings = [
        case
        for case in eligible
        if case["family"] == "ws_ring"
        and case["edges_per_node"] == 2
        and case["rewiring"] > 0
        and ("ws_random", case["edges_per_node"], case["seed"]) in by_key
    ]
    if not rings:
        return []
    middle = median(map(difference, rings))
    typical = min(rings, key=lambda case: (abs(difference(case) - middle), case["id"]))
    adverse = max(eligible, key=lambda case: (difference(case), case["id"]))
    selected = [
        typical,
        by_key["ws_random", typical["edges_per_node"], typical["seed"]],
    ]
    if adverse not in selected and cohort == "explore":
        selected.append(adverse)
    return selected


def ablation_figure(cases, index, directory):
    sample = [
        case
        for case in cases
        if case["nodes"] == 20
        and case["ablation"]
        and all(
            index.get((case["id"], method), {}).get("status") == "ok"
            for method in ("full", "no_sifting", "torus")
        )
    ]
    if not sample:
        return None

    def crossings(case, method):
        return index[case["id"], method]["final"]["geometric_crossings"]

    chosen = max(
        sample,
        key=lambda case: (
            crossings(case, "no_sifting") - crossings(case, "full"),
            case["id"],
        ),
    )
    graph = Graph(
        tuple(chosen["graph"]["nodes"]), tuple(map(tuple, chosen["graph"]["edges"]))
    )
    figure, axes = plt.subplots(1, 2, figsize=(9.6, 4.5), layout="constrained")
    figure.suptitle(
        f"{LABELS[chosen['family']]}  |  {chosen['nodes']} vertices, {chosen['edges']} edges",
        color="#17334a",
        size=14,
    )
    for ax, method, title in zip(
        axes, ("no_sifting", "full"), ("No sifting moves", "Full pipeline"), strict=True
    ):
        result = recreate(graph, index[chosen["id"], "torus"], CONFIGS[method])
        chains, _ = subdivision_metrics(graph, result.subdivided)
        actual = geometry(
            result.subdivided, chains, result.crossing, result.coordinates
        )
        if actual["geometric_crossings"] != crossings(chosen, method):
            raise ValueError(f"ablation replay mismatch for {chosen['id']}/{method}")
        torus_figure(ax, result, f"{title}  |  {crossings(chosen, method)} crossings")
    figure.savefig(directory / "ablation_sifting.png", dpi=160, facecolor="white")
    plt.close(figure)
    return chosen["id"]


def tradeoff_figure(cases, index, directory):
    points = defaultdict(list)
    for case in cases:
        if case["cohort"] != "explore":
            continue
        torus = index.get((case["id"], "torus"), {})
        dot = index.get((case["id"], "dot"), {})
        if (
            not torus.get("certified")
            or torus.get("status") != "ok"
            or dot.get("status") != "ok"
        ):
            continue
        points[case["family"]].append(
            (
                100 * torus["x_seam_fraction"],
                100 * dot["reverse_fraction"],
                (torus["geometric_crossings"] - dot["geometric_crossings"])
                / case["edges"],
            )
        )
    figure, axes = plt.subplots(1, 2, figsize=(10.1, 4.6), layout="constrained")
    for family in LABELS:
        if family not in points:
            continue
        x, reverse, diff = zip(*points[family], strict=True)
        for ax, ys in zip(axes, (reverse, diff), strict=True):
            ax.scatter(
                x,
                ys,
                label=LABELS[family],
                s=21,
                color=COLORS[family],
                alpha=0.62,
                linewidths=0,
            )
    axes[0].plot([0, 30], [0, 30], linestyle="--", color="#6b7280", linewidth=1)
    axes[0].set_ylabel("Backward edges in dot (%)")
    axes[1].axhline(0, linestyle="--", color="#6b7280", linewidth=1)
    axes[1].set_ylabel("(Torus − dot) crossings per original edge")
    for ax in axes:
        ax.set_xlabel("Torus edges crossing the layer seam (%)")
        ax.grid(alpha=0.19)
        ax.spines[["top", "right"]].set_visible(False)
    axes[1].legend(fontsize=8, loc="best", frameon=False)
    figure.savefig(directory / "tradeoff.png", dpi=170, facecolor="white")
    plt.close(figure)


def protected_figure(cases, index, directory):
    matched = defaultdict(dict)
    for case in cases:
        matched[case["nodes"], case["edges_per_node"], case["seed"]][case["family"]] = (
            case
        )
    figure, axes = plt.subplots(
        1, 2, figsize=(9.6, 4.5), sharey=True, layout="constrained"
    )
    for control, ax in zip(("dot", "radial"), axes, strict=True):
        count = 0
        for (n, _, _), pair in sorted(matched.items()):
            ring, random = pair["ws_ring"], pair["ws_random"]
            first, second = (
                index.get((case["id"], "torus"), {}) for case in (ring, random)
            )
            baseline_first, baseline_second = (
                index.get((case["id"], control), {}) for case in (ring, random)
            )
            if not (
                first.get("certified")
                and second.get("certified")
                and all(
                    row.get("status") == "ok"
                    for row in (first, second, baseline_first, baseline_second)
                )
            ):
                continue
            count += 1
            deltas = [
                torus["geometric_crossings"] - baseline["geometric_crossings"]
                for torus, baseline in (
                    (first, baseline_first),
                    (second, baseline_second),
                )
            ]
            ax.plot(
                [0, 1],
                deltas,
                marker="o",
                alpha=0.56,
                color="#176c73" if n == 20 else "#a7603b",
            )
        ax.axhline(0, linestyle="--", color="#6b7280", linewidth=1)
        ax.set(
            xticks=[0, 1],
            xticklabels=["Ring-aligned", "Random other edges"],
            title=f"{'Graphviz dot' if control == 'dot' else 'Radial'}  |  {count} matched pairs",
        )
        ax.grid(axis="y", alpha=0.18)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].set_ylabel("Torus crossings minus baseline crossings")
    figure.suptitle(
        "Same directed Hamiltonian cycle and same undirected edges\n"
        "Green: 20 vertices   |   Orange: 50 vertices",
        fontsize=13,
    )
    figure.savefig(directory / "protected_cycle.png", dpi=170, facecolor="white")
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--partial", action="store_true")
    args = parser.parse_args()
    root = args.root
    output = root / ("partial" if args.partial else "figures")
    output.mkdir(exist_ok=True)
    cases = list(read_lines(root / "inputs.jsonl"))
    index = {(row["case"], row["method"]): row for row in records(root, args.partial)}
    settings = json.loads((root / "settings.json").read_text())
    selected = choose_cases(cases, index)
    for case in selected:
        matched_example(
            case,
            {
                method: index[case["id"], method]
                for method in ("torus", "dot", "radial")
            },
            settings,
            output,
        )
    if cases and cases[0]["cohort"] == "cycle_control":
        protected_figure(cases, index, output)
        ablation = None
    else:
        ablation = ablation_figure(cases, index, output)
        tradeoff_figure(cases, index, output)
    (output / "examples.json").write_text(
        json.dumps(
            {
                "matched": [case["id"] for case in selected],
                "ablation_sifting": ablation,
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()

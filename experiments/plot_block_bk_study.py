"""Draw paired examples and the area/angle tradeoff for the Block BK study."""

import argparse
import json
from pathlib import Path
from statistics import median

from matplotlib import pyplot as plt
from matplotlib.ticker import MaxNLocator

from summarize_block_bk_study import comparisons, load_runs
from torus_layout.drawing import DrawingOptions
from torus_study.block_bk import study, turn_metrics
from torus_study.drawing import save_comparison, torus_panel
from torus_study.geometry import torus_routes
from torus_study.stages import chains_for

COLORS = {
    "ws_ring": "#08797a",
    "ws_random": "#4477aa",
    "random": "#806491",
    "scc_chain": "#ac6c1d",
    "planted_cycle": "#a04866",
}
LABELS = {
    "ws_ring": "Ring-oriented WS",
    "ws_random": "Random-oriented WS",
    "random": "General random",
    "scc_chain": "SCC chain",
    "planted_cycle": "Planted long cycle",
}


def tradeoff(pairs, path):
    figure, axes = plt.subplots(
        1, 2, figsize=(10, 4.9), sharex=True, layout="constrained"
    )
    for family in LABELS:
        included = [
            row
            for row in pairs
            if row["cohort"] == "generated"
            and row["view"] == "fixed"
            and row["family"] == family
            and "delta_mean_long_edge_turn_deg" in row
        ]
        if not included:
            continue
        x = [row["ratio_fundamental_area"] for row in included]
        for ax, field in zip(axes, ("bends", "mean_long_edge_turn_deg"), strict=True):
            ax.scatter(
                x,
                [row[f"delta_{field}"] for row in included],
                label=LABELS[family],
                color=COLORS[family],
                alpha=0.65,
                s=16,
                linewidths=0,
            )
    for ax in axes:
        ax.axhline(0, color="#5c6675", linewidth=0.9, linestyle="--")
        ax.axvline(1, color="#5c6675", linewidth=0.9, linestyle="--")
        ax.set(xlabel="Block BK / BK drawing area")
        ax.xaxis.set_major_locator(MaxNLocator(nbins=6))
        ax.grid(alpha=0.19)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].set_ylabel("Change in bend count")
    axes[1].set_ylabel("Change in total turn per long edge (degrees)")
    axes[1].legend(fontsize=8, frameon=False, loc="best")
    figure.suptitle("Block BK relative to BK on the same embedding")
    figure.savefig(path, dpi=165, facecolor="white")
    plt.close(figure)


def examples(pairs):
    pool = [
        r
        for r in pairs
        if r["view"] == "fixed"
        and r["nodes"] <= 20
        and "delta_mean_long_edge_turn_deg" in r
        and r["edges"] <= 55
        and r["bk_status"] == r["block_status"] == "ok"
    ]
    improving = [
        r
        for r in pool
        if r["delta_bends"] < 0 and r["delta_mean_long_edge_turn_deg"] < 0
    ]
    if improving:
        middle = median(r["delta_mean_long_edge_turn_deg"] for r in improving)
        yield (
            "improvement",
            min(
                improving,
                key=lambda r: (
                    abs(r["delta_mean_long_edge_turn_deg"] - middle),
                    r["case"],
                ),
            ),
        )
    mixed = [
        r
        for r in pairs
        if r["view"] == "fixed"
        and r["nodes"] <= 20
        and r["bk_status"] == r["block_status"] == "ok"
        and r.get("delta_bends", 0) < 0
        and r.get("delta_mean_long_edge_turn_deg", 0) > 0
    ]
    if mixed:
        yield (
            "sharper_turns",
            max(mixed, key=lambda r: (r["delta_mean_long_edge_turn_deg"], r["case"])),
        )
    fallback = [
        r
        for r in pairs
        if r["view"] == "pipeline"
        and r["block_variant"] == "legacy_block"
        and r["nodes"] <= 20
        and r["bk_status"] == r["block_status"] == "ok"
    ]
    if fallback:
        yield (
            "fallback",
            max(fallback, key=lambda r: (abs(r["delta_y_seam_edges"]), r["case"])),
        )


def _panel(sub, embedding, coordinates, unit):
    options = DrawingOptions(
        dpi=172,
        tile_surroundings=True,
        show_legend=False,
        show_layer_labels=False,
        node_size=50,
        font_size=4.8,
        edge_width=0.5,
    )
    image = torus_panel(
        sub, embedding, coordinates, options=options, inches_per_unit=unit
    )
    width, height = image.width // 2, image.height // 2
    x, y = (width + 1) // 2, (height + 1) // 2
    band = round(0.20 * options.dpi)
    return image.crop(
        (
            max(0, x - band),
            max(0, y - band),
            min(image.width, x + width + band),
            min(image.height, y + height + band),
        )
    )


def plot_case(case, pair, destination, *, show_edge=False):
    replay = {}
    layouts = study(
        case, lambda condition, values: replay.update({condition: values}), timings=1
    )
    panels = []
    for name, variant in (
        ("BK", pair["bk_variant"]),
        ("Block BK", pair["block_variant"]),
    ):
        seam, method = variant.split("_")
        sub, embedding, coordinates = layouts[seam, method]
        outcomes = replay[variant]
        expected_prefix = "bk" if method == "bk" else "block"
        if (
            outcomes["geometric_crossings"]
            != pair[f"{expected_prefix}_geometric_crossings"]
        ):
            raise ValueError(f"{case['id']}: crossing count changed on replay")
        if outcomes["bends"] != pair[f"{expected_prefix}_bends"]:
            raise ValueError(f"{case['id']}: bend count changed on replay")
        panels.append(
            (
                sub,
                embedding,
                coordinates,
                f"{name} ({seam})\n"
                f"{outcomes['bends']} bends  |  {outcomes['mean_long_edge_turn_deg']:.1f}° "
                f"total turn/long edge  |  area {outcomes['fundamental_area']:.0f}",
            )
        )
    max_height = max(panel[2].period for panel in panels)
    max_width = max(len(panel[0].layers) for panel in panels)
    unit = min(0.30, 5.0 / max_height, 4.6 / max_width)
    images = [
        (_panel(sub, embedding, coordinates, unit), label)
        for sub, embedding, coordinates, label in panels
    ]
    save_comparison(
        destination,
        images,
        title=f"{case['id']}  |  {case['nodes']} vertices, {case['edges']} edges",
    )
    if show_edge:
        return edge_detail(
            case, panels, destination.with_name("sharper_turns_detail.png")
        )
    return None


def edge_detail(case, panels, destination):
    from torus_layout.models import Graph

    graph = Graph(
        tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
    )
    paths = chains_for(graph, panels[0][0])
    routes = []
    for sub, embedding, coordinates, _ in panels:
        route_list, _ = torus_routes(paths, sub, embedding, coordinates)
        routes.append(
            {route.edge: route for route in route_list if len(route.points) >= 3}
        )

    def total_turn(route):
        return turn_metrics([route])["mean_long_edge_turn_deg"]

    edge = max(
        routes[0], key=lambda e: total_turn(routes[1][e]) - total_turn(routes[0][e])
    )
    figure, axes = plt.subplots(
        1, 2, figsize=(8.8, 4), sharey=True, sharex=True, layout="constrained"
    )
    figure.suptitle(
        f"{case['id']}  |  original edge {edge[0]} → {edge[1]}\n"
        "Axis scales differ; angles use native layout coordinates",
        fontsize=13,
    )
    for ax, side, label in zip(axes, routes, ("BK", "Block BK"), strict=True):
        route = side[edge]
        origin = route.points[0]
        x, y = zip(
            *[(p[0] - origin[0], p[1] - origin[1]) for p in route.points], strict=True
        )
        ax.plot(x, y, "o-", color="#176c73", linewidth=1.3, markersize=3)
        ax.scatter([x[0], x[-1]], [y[0], y[-1]], color="#17334a", s=45, zorder=3)
        ax.set(
            title=f"{label}  |  {total_turn(route):.1f}° total turn",
            xlabel="Layer direction (units)",
        )
        ax.xaxis.set_major_locator(MaxNLocator(integer=True))
        ax.grid(alpha=0.2)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].set_ylabel("Within-layer displacement (units)")
    figure.savefig(destination, dpi=165, facecolor="white")
    plt.close(figure)
    return edge


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--partial", action="store_true")
    args = parser.parse_args()
    runs = list(load_runs([args.root], partial=args.partial))
    pairs = list(comparisons(runs))
    by_id = {case["id"]: case for case, _ in runs}
    output = args.root / ("partial" if args.partial else "figures")
    output.mkdir(exist_ok=True)
    tradeoff(pairs, output / "area_and_turns.png")
    examples_written = {}
    for label, pair in examples(pairs):
        edge = plot_case(
            by_id[pair["case"]],
            pair,
            output / f"{label}.png",
            show_edge=label == "sharper_turns",
        )
        examples_written[label] = (
            pair if edge is None else {**pair, "highlighted_original_edge": edge}
        )
    (output / "examples.json").write_text(json.dumps(examples_written, indent=2) + "\n")


if __name__ == "__main__":
    main()

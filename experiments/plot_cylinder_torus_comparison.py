"""Draw completed measurements and the repeated boundary context."""

from itertools import pairwise, product
from statistics import median
from typing import cast

from matplotlib import pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.patches import Rectangle

LABELS = {
    "cylinder": "Cylinder",
    "torus": "Torus",
    "dot": "Graphviz dot",
    "ws_ring": "Ring-oriented WS",
    "ws_random": "Randomly oriented WS",
    "scc_chain": "SCC chain",
}
COLORS = {"ws_ring": "#007f75", "ws_random": "#875b9d", "scc_chain": "#a75922"}
CYCLE = "#176fa0"
VERTICAL_WRAP = "#a64224"


def draw_panel(
    axis, drawing, method, witness=(), hy: float | None = None, aspect: float = 1
):
    routes, bounds, positions = drawing
    cycle = set(pairwise(witness))
    if bounds:
        xmin, ymin, width, height = bounds
        xpad = width * 0.12
        panel_height = cast(float, hy)
        ypad = panel_height * 0.16
        y_offsets = (-height, 0, height) if method == "torus" else (0,)
        for dx, dy in product((-width, 0, width), y_offsets):
            if dx or dy:
                axis.add_patch(
                    Rectangle(
                        (xmin + dx, ymin + dy), width, height, color="#eeeeee", zorder=0
                    )
                )
                segments = [
                    ((x0 + dx, y0 + dy), (x1 + dx, y1 + dy))
                    for route in routes
                    for ((x0, y0), (x1, y1)) in route.pieces
                ]
                axis.add_collection(LineCollection(segments, colors="#a7aab0", lw=0.65))
                axis.scatter(
                    [x + dx for x, _ in positions.values()],
                    [y + dy for _, y in positions.values()],
                    s=10,
                    color="#9fa7af",
                    zorder=2,
                )
        pad_each_side = (panel_height - height) / 2
        axis.set(
            xlim=(xmin - xpad, xmin + width + xpad),
            ylim=(ymin + height + pad_each_side + ypad, ymin - pad_each_side - ypad),
        )
        axis.add_patch(
            Rectangle(
                (xmin, ymin),
                width,
                height,
                fill=False,
                edgecolor="#9fa7af",
                lw=0.55,
                zorder=2,
            )
        )
    by_color = {"#4a5159": [], CYCLE: [], VERTICAL_WRAP: []}
    for route in routes:
        color = "#4a5159"
        if route.edge in cycle:
            color = CYCLE
        elif not witness and route.y_wraps:
            color = VERTICAL_WRAP
        by_color[color].extend(route.pieces)
        if route.pieces:
            start, end = route.pieces[-1]
            if start != end:
                axis.annotate(
                    "",
                    xy=end,
                    xytext=start,
                    arrowprops={
                        "arrowstyle": "-|>",
                        "color": color,
                        "mutation_scale": 8,
                        "lw": 0.9,
                        "shrinkA": 0,
                        "shrinkB": 6 if witness else 4,
                    },
                    zorder=3,
                )
    for color, segments in by_color.items():
        emphasis = color != "#4a5159"
        axis.add_collection(
            LineCollection(
                segments,
                colors=color,
                linewidths=1.1 if emphasis else 0.65,
                alpha=1 if emphasis else 0.75,
                zorder=2 if emphasis else 1,
            )
        )
    if positions:
        x, y = zip(*positions.values(), strict=True)
        axis.scatter(
            x,
            y,
            s=76 if witness else 27,
            facecolor="white",
            edgecolor="#253543",
            linewidth=0.6,
            zorder=4,
        )
    if witness:
        for node, (x, y) in positions.items():
            axis.text(
                x,
                y,
                str(node),
                ha="center",
                va="center",
                fontsize=5.2,
                color="#253543",
                zorder=5,
            )
    if bounds is None:
        axis.autoscale()
        axis.margins(0.035, 0.12)
    axis.set_aspect(aspect, adjustable="box")
    axis.set_xticks([])
    axis.set_yticks([])
    for spine in axis.spines.values():
        spine.set_visible(False)


def save_layouts(path, case, drawings, rows):
    real = case["family"] == "real"
    methods = [method for method in ("dot", "cylinder", "torus") if method in drawings]
    bounds = [drawing[1] for drawing in drawings.values() if drawing[1] is not None]
    max_height = max((item[3] for item in bounds), default=1)
    width = max((item[2] for item in bounds), default=1)
    aspect = 1 if real else min(1, 0.24 * width / max_height)
    height = 1.35 if real else max(1.65, 12 * max_height / width * aspect)
    fig, axes = plt.subplots(
        len(methods),
        1,
        figsize=(10.6, (height + 0.5) * len(methods)),
        height_ratios=[0.65 if method == "dot" else 1 for method in methods],
        layout="constrained",
        squeeze=False,
    )
    for method, axis in zip(methods, axes[:, 0], strict=True):
        draw_panel(
            axis,
            drawings[method],
            method,
            case.get("witness_cycle", []) if real else (),
            max_height,
            aspect,
        )
        row = rows[method]
        direction = (
            f"{row['reverse_direction_edges']} back-directed"
            if method == "dot"
            else f"{row['x_seam_edges']} left/right  ·  {row['y_seam_edges']} top/bottom"
        )
        axis.set_title(
            f"{LABELS[method]}  |  {row['geometric_crossings']} crossings  ·  {direction}",
            fontsize=10,
            loc="left",
        )
    if real:
        anchor = case["witness_cycle"][0]
        stations = ("Edgware Road", "Liverpool Street", "Aldgate", "Aldgate East")
        labels = {
            item["name"].split(" (")[0]: node for node, item in case["stations"].items()
        }
        key = "   ·   ".join(f"{labels[name]} {name}" for name in stations)
        fig.suptitle(
            "London Underground  |  Circle + Hammersmith & City (outbound)\n"
            f"Blue: Circle line loop starting at {anchor}. Powered by TfL Open Data.\n{key}",
            fontsize=10.5,
        )
    else:
        scale = "  Vertical compression is shared by both panels." if aspect < 1 else ""
        fig.suptitle(
            f"{case['id']}\nOrange: edges crossing the top/bottom boundary.{scale}",
            fontsize=11,
        )
    fig.savefig(path, dpi=175)
    if real:
        fig.savefig(path.with_suffix(".pdf"))
    plt.close(fig)


def plot_pairs(path, pairs):
    fig, ax = plt.subplots(figsize=(7.6, 4.3), layout="constrained")
    for family, color in COLORS.items():
        rows = [
            r
            for r in pairs
            if r["family"] == family and "delta_geometric_crossings" in r
        ]
        if rows:
            ax.scatter(
                [100 * r["torus_y_seam_fraction"] for r in rows],
                [r["delta_geometric_crossings"] for r in rows],
                label=LABELS[family],
                color=color,
                alpha=0.82,
                edgecolors="white",
                linewidths=0.6,
                s=52,
            )
    ax.axhline(0, color="#77818d", lw=0.85, zorder=0)
    ax.set(
        xlabel="Original edges crossing the torus top/bottom boundary (%)",
        ylabel="Geometric crossings (torus − cylinder)",
    )
    ax.grid(alpha=0.16)
    ax.legend(frameon=False, loc="best")
    fig.savefig(path, dpi=175)
    plt.close(fig)


def plot_report(output, cases, pairs, rows, drawings):
    case_by_id = {case["id"]: case for case in cases}
    row_by_case = {(row["case"], row["method"]): row for row in rows}
    synthetic = [
        r for r in pairs if r["family"] != "real" and "delta_geometric_crossings" in r
    ]
    if synthetic:
        plot_pairs(output / "paired_crossings.png", synthetic)
    selected = {}
    for label, sign in (("crossings_decrease", -1), ("crossings_increase", 1)):
        cohort = [r for r in synthetic if sign * r["delta_geometric_crossings"] > 0]
        if cohort:
            center = median(r["delta_geometric_crossings"] for r in cohort)
            selected[label] = min(
                cohort,
                key=lambda r: (abs(r["delta_geometric_crossings"] - center), r["case"]),
            )["case"]
    ring = [
        r
        for r in synthetic
        if r["family"] == "ws_ring" and r["delta_geometric_crossings"] < 0
    ]
    if ring:
        selected["ring_example"] = min(
            ring, key=lambda r: (r["nodes"], r["edges"], r["case"])
        )["case"]
    for case in cases:
        if case["family"] == "real" and drawings[case["id"]]:
            selected["tfl_comparison"] = case["id"]
    for label, key in selected.items():
        panels = drawings[key]
        save_layouts(
            output / f"{label}.png",
            case_by_id[key],
            panels,
            {method: row_by_case[key, method] for method in panels},
        )

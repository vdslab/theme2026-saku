"""Render matched examples and small-graph layer-count profiles."""

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from torus_layout.drawing import DrawingOptions, create_context_image
from torus_layout.domain import vertical_bounds
from torus_study.drawing import save_comparison
from torus_study.inputs import FAMILIES


LABELS = {
    "as_found": "Step 1 assignment",
    "diff_square": "Step 2 (squared span)",
    "fixed_diff_square": "Fixed layer count + Step 2",
}


def plot_search(output, records):
    figure = Figure(
        figsize=(8.4, 6.2), layout="constrained", dpi=150, facecolor="white"
    )
    FigureCanvasAgg(figure)
    axes = figure.subplots(2, 2, sharex=True)
    figure.suptitle("Minimum wrap-edge count by layer count", fontweight="bold")
    for family, axis in zip(FAMILIES, axes.flat, strict=True):
        audit = next(
            row["search"]
            for row in records
            if (row["family"], row["nodes"], row["edges"], row["seed"])
            == (family, 10, 20, 0)
        )
        points = audit["sweep"]
        axis.plot(
            [point["layers"] for point in points],
            [point["wrap_edges"] for point in points],
            ".-",
            color="#475569",
            linewidth=1.4,
            label="Complete layer-count sweep",
        )
        for field, marker, color, label in (
            ("chosen", "o", "#047857", "Binary search"),
            ("fixed", "s", "#c2410c", "Fixed layer count"),
        ):
            point = audit[field]
            if point["wrap_edges"] is not None:
                axis.scatter(
                    point["layers"],
                    point["wrap_edges"],
                    marker=marker,
                    color=color,
                    s=52,
                    clip_on=False,
                    zorder=3,
                    label=label,
                )
            else:
                axis.axvline(
                    point["layers"],
                    color=color,
                    linestyle=":",
                    label=f"{label} (no solution)",
                )
        axis.set(title=family.replace("_", " ").capitalize(), xticks=range(1, 11))
        axis.grid(axis="y", alpha=0.23)
        axis.set_axisbelow(True)
        axis.legend(fontsize=7.5, loc="best")
    figure.supxlabel("Layer count L  •  10 vertices, 20 edges, seed 0")
    figure.supylabel("Original edges wrapping across the left/right seam")
    figure.savefig(output / "layer_count_profiles.png")


def comparison(output, row, drawings, variants, kind):
    results = [drawings[row["id"]][variant] for variant in variants]
    periods = [result.coordinates.period for result in results]
    x_scale = max(
        0.35,
        1.2
        * max(periods)
        * 0.17
        / max(len(result.subdivided.layers) for result in results),
    )
    y_scale = 0.17
    panels = []
    for variant, result in zip(variants, results, strict=True):
        sub, crossing, coords = result.subdivided, result.crossing, result.coordinates
        ymin, ymax = vertical_bounds(coords.period, max(map(len, sub.layers.values())))
        options = DrawingOptions(
            dpi=145,
            node_size=48,
            font_size=5.5,
            edge_width=0.5,
            figsize=(x_scale * len(sub.layers), y_scale * (ymax - ymin)),
            display_aspect=y_scale / x_scale,
        )
        image = create_context_image(sub, crossing, coords, options=options)
        width, height = image.width // 2, image.height // 2
        x, y = (width + 1) // 2, (height + 1) // 2
        band = round(0.26 * options.dpi)
        image = image.crop(
            (
                max(0, x - band),
                max(0, y - band),
                min(image.width, x + width + band),
                min(image.height, y + height + band),
            )
        )
        stats = row["outcomes"][variant]
        ranks, final = stats["assignment"], stats["drawing"]
        caption = (
            f"{LABELS[variant]}\n"
            f"{final['layers']} drawn layers, {ranks['rank_wrap_edges']} wrap edges\n"
            f"{final['dummy_nodes']} dummies, {final['geometric_crossings']} crossings"
        )
        panels.append((image, caption))
    file = f"{kind}.png"
    save_comparison(output / file, panels, title=row["id"])
    return {"case": row["id"], "conditions": variants, "image": file}


def plot_examples(output, records, drawings):
    examples = {}
    for kind, variants, field, sign in [
        (
            "step1_fixed_comparison",
            ("fixed_diff_square", "diff_square"),
            "x_seam_edges",
            1,
        ),
        (
            "step2_crossings_decrease",
            ("as_found", "diff_square"),
            "geometric_crossings",
            1,
        ),
        (
            "step2_crossings_increase",
            ("as_found", "diff_square"),
            "geometric_crossings",
            -1,
        ),
    ]:

        def benefit(row):
            a, b = (row["outcomes"][v]["drawing"][field] for v in variants)
            return sign * (a - b)

        eligible = [
            row
            for row in records
            if all(drawings[row["id"]][variant] is not None for variant in variants)
        ]
        if eligible:
            row = max(eligible, key=lambda r: (benefit(r), -r["nodes"], -r["edges"]))
            if benefit(row) > 0:
                examples[kind] = comparison(output, row, drawings, variants, kind)
    return examples

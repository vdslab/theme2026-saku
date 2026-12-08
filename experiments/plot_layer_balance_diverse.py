"""Plot paired directions for span and geometric-crossing outcomes by family."""

import argparse
import csv
from pathlib import Path

from matplotlib import pyplot as plt
from matplotlib.patches import Patch
from matplotlib.ticker import PercentFormatter


GROUPS = (
    ("family", "dag", "DAG"),
    ("family", "random", "Random digraph"),
    ("family", "scc_chain", "SCC chain"),
    ("family", "ws_ring", "WS, ring orientation"),
    ("family", "ws_random", "WS, random orientation"),
    ("family", "eulerian", "Eulerian circulant"),
    ("family", "hub", "Hub with cycle backbone"),
    ("cohort", "real", "Empirical datasets"),
    ("cohort", "benchmark", "GraphML benchmarks"),
)
PANELS = (
    ("span_p95", "95th-percentile layer span"),
    ("geometric_crossings", "Geometric crossings"),
)
COLORS = ("#076C76", "#DBE3E8", "#B75B36")
LABELS = ("Lower with diff_square", "Equal", "Higher with diff_square")


def plot(directory):
    with (directory / "paired.csv").open(encoding="utf-8", newline="") as file:
        by_group = {
            (row["group"], row["value"], row["metric"]): row
            for row in csv.DictReader(file)
            if row["subset"] == "available"
        }
    figure, axes = plt.subplots(1, 2, figsize=(11, 5.2), sharey=True)
    for axis, (metric, title) in zip(axes, PANELS, strict=True):
        for i, (group, value, _) in enumerate(GROUPS):
            row = by_group.get((group, value, metric))
            n = int(row["pairs"]) if row else 0
            left = 0
            if row:
                counts = [int(row[field]) for field in ("lower", "equal", "higher")]
                for count, color, text_color in zip(
                    counts, COLORS, ("white", "#20333D", "white"), strict=True
                ):
                    if not count:
                        continue
                    width = count / n
                    axis.barh(i, width, left=left, height=0.63, color=color)
                    if width >= 0.085:
                        axis.text(
                            left + width / 2,
                            i,
                            str(count),
                            ha="center",
                            va="center",
                            fontsize=8,
                            color=text_color,
                            weight="bold",
                        )
                    left += width
            axis.text(1.03, i, f"n={n}", va="center", fontsize=8, color="#394950")
        axis.set_xlim(0, 1.185)
        axis.set_xticks([0, 0.25, 0.50, 0.75, 1])
        axis.xaxis.set_major_formatter(PercentFormatter(1))
        axis.set_axisbelow(True)
        axis.grid(axis="x", color="#E2E8ED", linewidth=0.7)
        axis.tick_params(length=0, pad=7, labelsize=9)
        axis.spines[:].set_visible(False)
        axis.set_title(title, fontsize=12, weight="bold", loc="left")
    axes[0].set_yticks(range(len(GROUPS)), [label for _, _, label in GROUPS])
    axes[0].invert_yaxis()
    figure.suptitle(
        "What changes when the layer objective is squared?",
        x=0.205,
        y=0.97,
        ha="left",
        fontsize=16,
        weight="bold",
    )
    figure.legend(
        [Patch(color=color) for color in COLORS],
        LABELS,
        loc="lower center",
        bbox_to_anchor=(0.53, 0.012),
        frameon=False,
        ncol=3,
        fontsize=9,
    )
    figure.subplots_adjust(left=0.205, right=0.985, top=0.86, bottom=0.14, wspace=0.17)
    figure.savefig(directory / "paired_outcomes.png", dpi=160, facecolor="white")
    plt.close(figure)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    plot(parser.parse_args().directory)

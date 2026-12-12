"""Summarize matched layer comparisons and render representative assignments."""

import subprocess
from pathlib import Path

import matplotlib.pyplot as plt
from PIL import Image

from layout_common.hierarchy import insert_dummy_nodes as insert_radial_dummies
from radial_layout import coordinate_assignment, crossing_reduction
from radial_layout.drawing import draw_radial_graph
from torus_layout import constants, coordinates, crossing, subdivision
from torus_layout.coordinates.blocks import UnsplitBlockOrderError
from torus_layout.drawing import DrawingOptions
from torus_layout.drawing.output import create_context_image
from torus_layout.models import LayerAssignmentResult

LABELS = {
    "cycle": "Directed cycle",
    "forward_ring": "Forward chords",
    "scc_chain": "Chain of SCCs",
    "random_ring": "Random arcs",
    "reciprocal_ring": "Reciprocal cycle",
    "sampson": "Sampson",
    "UKfaculty": "UKfaculty",
    "macaque": "Macaque",
    "tfl": "TfL",
}
METHOD_LABELS = {"gansner": "Gansner", "dot": "Graphviz dot", "torus": "Torus"}
COLORS = {"gansner": "#315693", "dot": "#1b8177", "torus": "#a64f30"}


def plot_metrics(output, pairs):
    families = [
        family for family in LABELS if any(r["family"] == family for r in pairs)
    ]
    groups = [[r for r in pairs if r["family"] == family] for family in families]
    fig, (layer_ax, time_ax) = plt.subplots(
        1,
        2,
        figsize=(12.0, 5.9),
        sharey=True,
        layout="constrained",
        gridspec_kw={"width_ratios": [1, 1.15]},
    )
    for i, (method, label) in enumerate(METHOD_LABELS.items()):
        color = COLORS[method]
        for y, group in enumerate(groups):
            offset = y + (i - 1) * 0.22
            layer_rows = (
                [r for r in group if r[f"{method}_minus_torus"] is not None]
                if method != "torus"
                else [r for r in group if r["torus_status"] == "ok"]
            )
            layer_ax.scatter(
                [r[f"{method}_layers"] for r in layer_rows],
                [offset] * len(layer_rows),
                s=21,
                color=color,
                alpha=0.65,
                label=label if y == 0 else None,
            )
            for complete, marker in ((True, "o"), (False, "x")):
                x = [
                    r[f"{method}_seconds"]
                    for r in group
                    if (r[f"{method}_status"] == "ok") == complete
                ]
                time_ax.scatter(
                    x, [offset] * len(x), s=24, marker=marker, color=color, alpha=0.65
                )
    layer_ax.set(
        title="Layers on completed pairs",
        xlabel="Occupied layers (log scale)",
        xscale="log",
        yticks=range(len(families)),
        yticklabels=[
            f"{LABELS[f]}  ({sum(r['torus_status'] == 'ok' for r in g)}/{len(g)})"
            for f, g in zip(families, groups, strict=True)
        ],
    )
    layer_ax.invert_yaxis()
    time_ax.set(
        title="Time per input (× = stopped)",
        xlabel="Wall time in seconds (log scale)",
        xscale="log",
    )
    for ax in (layer_ax, time_ax):
        ax.grid(axis="x", which="both", alpha=0.2)
        ax.spines[["top", "right"]].set_visible(False)
    fig.legend(loc="outside lower center", ncols=3, frameon=False)
    fig.savefig(output / "layer_counts_and_runtime.png", dpi=170)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8.5, 5.5), layout="constrained")
    for i, method in enumerate(("gansner", "dot")):
        for y, group in enumerate(groups):
            vals = [
                r[f"{method}_minus_torus"]
                for r in group
                if r[f"{method}_minus_torus"] is not None
            ]
            offset = y + (i - 0.5) * 0.22
            ax.scatter(
                vals,
                [offset] * len(vals),
                s=27,
                alpha=0.65,
                color=COLORS[method],
                label=METHOD_LABELS[method] if y == 0 else None,
            )
    ax.axvline(0, color="#556270", linewidth=1, linestyle="--")
    ax.set(
        xlabel="Occupied layers saved by torus (baseline − torus)",
        yticks=range(len(families)),
        yticklabels=[LABELS[f] for f in families],
        title="Layer difference on the same graph",
    )
    ax.invert_yaxis()
    ax.grid(axis="x", alpha=0.2)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False)
    fig.savefig(output / "paired_layers.png", dpi=170)
    plt.close(fig)


def render_examples(
    output, cases, records, dot, dot_source, dag_preprocess, dot_timeout
):
    folder = output / "drawings"
    folder.mkdir()
    examples = [
        case_id
        for case_id in (
            "cycle-12",
            "forward_ring-20-40-701",
            "scc_chain-20-40-701",
            "reciprocal_ring-20-40-701",
        )
        if case_id in records
        and all(r["status"] == "ok" for r in records[case_id].values())
    ]
    if not examples:
        return

    fig, axes = plt.subplots(
        len(examples),
        3,
        squeeze=False,
        figsize=(13, 3.15 * len(examples)),
        layout="constrained",
    )
    for case_id, panels in zip(examples, axes, strict=True):
        graph, rows = cases[case_id], records[case_id]
        dag, reversed_edges = dag_preprocess(graph)
        gansner_path = folder / f"{case_id}_gansner.png"
        proper = insert_radial_dummies(dag.nodes, dag.edges, rows["gansner"]["ranks"])
        embedding = crossing_reduction.reduce_crossings(proper.layers, proper.edges)
        radial = coordinate_assignment.assign_coordinates(embedding)
        draw_radial_graph(
            graph.nodes,
            graph.edges,
            radial.cartesian,
            radial.polar,
            radial.radii,
            proper.chains,
            radial.winding,
            reversed_edges,
            save_path=gansner_path,
            show=False,
        )
        dot_path = folder / f"{case_id}_dot.png"
        subprocess.run(
            [dot, "-Grankdir=LR", "-Gsplines=polyline", "-Tpng", "-o", str(dot_path)],
            input=dot_source(dag, reversed_edges, graph.edges),
            text=True,
            check=True,
            timeout=dot_timeout,
        )

        torus_path = folder / f"{case_id}_torus.png"
        ranks = rows["torus"]["ranks"]
        wraps = {tuple(edge) for edge in rows["torus"]["wrapped_edges"]}
        assignment = LayerAssignmentResult(
            ranks, {edge: edge in wraps for edge in graph.edges}, 0
        )
        subdivided = subdivision.insert_dummy_nodes(graph, assignment)
        method = constants.DEFAULT_COORDINATE_METHOD
        prioritize_seams = method == "brandes_koepf_blocks_unsplit"
        embedding = crossing.reduce_crossings(
            subdivided, prioritize_internal_seams=prioritize_seams
        )
        try:
            positioned = coordinates.assign_coordinates(
                subdivided, embedding, method=method
            )
        except UnsplitBlockOrderError:
            embedding = crossing.reduce_crossings(
                subdivided,
                prioritize_internal_seams=prioritize_seams,
                seam_method="legacy",
            )
            positioned = coordinates.assign_coordinates(
                subdivided, embedding, method=method
            )
        image = create_context_image(
            subdivided,
            embedding,
            positioned,
            options=DrawingOptions(dpi=130),
        )
        image.save(torus_path)
        for ax, key, path in zip(
            panels, METHOD_LABELS, (gansner_path, dot_path, torus_path), strict=True
        ):
            with Image.open(path) as im:
                ax.imshow(im)
            ax.axis("off")
            ax.set_title(
                f"{case_id}\n{METHOD_LABELS[key]} · {rows[key]['layers']} layers",
                fontsize=10,
            )
    fig.savefig(output / "representative_drawings.png", dpi=155)
    plt.close(fig)


def plot_edge_spans(output, pairs):
    families = [
        family for family in LABELS if any(row["family"] == family for row in pairs)
    ]
    fig, axes = plt.subplots(
        1, 2, figsize=(11.5, 5.3), sharey=True, layout="constrained"
    )
    panels = (
        ("forward_span", "Forward span including boundary wraps"),
        ("absolute_gap", "Absolute difference between endpoint ranks"),
    )
    for ax, (metric, title) in zip(axes, panels, strict=True):
        for i, method in enumerate(("gansner", "dot")):
            key = f"{method}_minus_torus_mean_{metric}"
            for y, family in enumerate(families):
                values = [
                    row[key]
                    for row in pairs
                    if row["family"] == family and row[key] is not None
                ]
                ax.scatter(
                    values,
                    [y + (i - 0.5) * 0.23] * len(values),
                    s=25,
                    alpha=0.67,
                    color=COLORS[method],
                    label=METHOD_LABELS[method] if y == 0 else None,
                )
        ax.axvline(0, color="#556270", linewidth=1, linestyle="--")
        ax.set(title=title, xlabel="Mean steps saved (baseline − torus)")
        ax.grid(axis="x", alpha=0.2)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].set(yticks=range(len(families)), yticklabels=[LABELS[f] for f in families])
    axes[0].invert_yaxis()
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="outside lower center", ncols=2, frameon=False)
    fig.savefig(output / "edge_span_comparison.png", dpi=170)
    plt.close(fig)


def make_figures(
    output: Path, pairs, cases, records, dot, dot_source, dag_preprocess, dot_timeout
):
    plot_metrics(output, pairs)
    plot_edge_spans(output, pairs)
    render_examples(
        output, cases, records, dot, dot_source, dag_preprocess, dot_timeout
    )

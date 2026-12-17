import copy
from collections.abc import Sequence
from dataclasses import replace
from io import BytesIO
from math import sqrt
from typing import cast

import matplotlib.pyplot as plt
from matplotlib.collections import PathCollection
from matplotlib.patches import FancyArrowPatch
from numpy.typing import NDArray
import pytest
from PIL import Image, ImageChops

from torus_layout import Graph
from torus_layout.models import (
    SubdividedGraph,
    CrossingResult,
    CoordinateResult,
    Flags,
    Layers,
    Positions,
    Winding,
)
from torus_layout.drawing import (
    DrawingOptions,
    create_context_image,
    create_figure,
    draw_layout,
)
from torus_layout.drawing.geometry import periodic_edge_segments


def drawing_case():
    nodes = tuple(range(6))
    originals = (0, 2, 3, 4, 5)
    edges = ((0, 2), (4, 0), (1, 3), (2, 5), (5, 1), (4, 1))
    layers: Layers = {0: [0, 1], 1: [2, 3], 2: [4, 5]}
    flags: Flags = {(4, 0): True, (5, 1): True, (4, 1): True}
    winding: Winding = {(1, 3): 1, (2, 5): -1, (5, 1): 1, (4, 1): -1}
    graph = SubdividedGraph(
        Graph(nodes, edges), layers, flags, {e: 1 for e in edges}, originals
    )
    crossing = CrossingResult(copy.deepcopy(layers), winding)
    positions: Positions = {n: (float(n // 2), float(n % 2)) for n in nodes}
    return graph, crossing, CoordinateResult(positions, 2.0)


@pytest.mark.parametrize("tile", [False, True])
@pytest.mark.parametrize("show_dummy", [False, True])
@pytest.mark.parametrize("supplied_positions", [False, True])
def test_rendering_modes_save_image_without_mutating_input(
    tmp_path, tile, show_dummy, supplied_positions
):
    graph, crossing, coordinates = drawing_case()
    before = copy.deepcopy((graph, crossing, coordinates))
    new_path = tmp_path / "layout.png"
    options = DrawingOptions(
        draw_dummy_nodes=show_dummy,
        dpi=60,
        tile_surroundings=tile,
        surrounding_opacity=0.5,
        tile_gap=2,
        gray_out_surroundings=False,
    )
    draw_layout(
        graph,
        crossing,
        coordinates if supplied_positions else None,
        options=options,
        save_path=new_path,
        show=False,
    )
    with Image.open(new_path) as saved:
        assert saved.width > 0 and saved.height > 0
        assert ImageChops.difference(
            saved.convert("RGB"), Image.new("RGB", saved.size, "white")
        ).getbbox()
    assert (graph, crossing, coordinates) == before


def test_create_figure_and_vector_output(tmp_path):
    graph, crossing, coordinates = drawing_case()
    before = plt.get_fignums()
    fig = create_figure(graph, crossing, coordinates)
    assert fig.axes
    fig.savefig(tmp_path / "layout.svg")
    assert "<svg" in (tmp_path / "layout.svg").read_text()
    plt.close(fig)
    assert plt.get_fignums() == before
    draw_layout(graph, crossing, coordinates, show=False)
    assert plt.get_fignums() == before


@pytest.mark.parametrize("tile", [False, True])
def test_node_circles_fit_inside_the_boundary(tile):
    graph, crossing, _ = drawing_case()
    positions: Positions = {
        0: (-0.49, -0.49),
        1: (-0.49, 0.5),
        2: (1.0, 0.0),
        3: (1.0, 1.0),
        4: (2.49, 1.49),
        5: (2.49, 0.6),
    }
    before = positions.copy()
    options = DrawingOptions(tile_surroundings=tile, draw_dummy_nodes=True)
    fig = create_figure(
        graph, crossing, CoordinateResult(positions, 2.0), options=options
    )
    try:
        fig.canvas.draw()
        axis = fig.axes[0]
        assert axis.get_xlim() == (-0.5, 2.5)
        assert axis.get_ylim() == (1.5, -0.5)
        for collection in axis.collections:
            assert isinstance(collection, PathCollection)
            markers = collection
            linewidths = cast(Sequence[float], markers.get_linewidth())
            points = axis.transData.transform(markers.get_offsets())
            radius = (sqrt(markers.get_sizes()[0]) + linewidths[0]) * fig.dpi / 144
            for x, y in points:
                assert (
                    min(
                        x - axis.bbox.xmin,
                        axis.bbox.xmax - x,
                        y - axis.bbox.ymin,
                        axis.bbox.ymax - y,
                    )
                    >= radius
                )
        assert positions == before
    finally:
        plt.close(fig)


@pytest.mark.parametrize(
    "horizontal,vertical", [(0, 0), (1, 0), (0, 1), (1, -1), (2, 3), (-1, -2)]
)
def test_periodic_geometry_preserves_lifted_displacement(horizontal, vertical):
    segments = periodic_edge_segments(
        (0, 0),
        (2, 1),
        x_min=-0.5,
        x_max=2.5,
        y_min=-0.5,
        y_max=1.5,
        horizontal_winding=horizontal,
        vertical_winding=vertical,
    )
    assert segments[0][0] == (0, 0)
    assert segments[-1][1] == pytest.approx((2, 1))
    assert sum(end[0] - start[0] for start, end in segments) == pytest.approx(
        2 + 3 * horizontal
    )
    assert sum(end[1] - start[1] for start, end in segments) == pytest.approx(
        1 + 2 * vertical
    )
    for start, end in segments:
        assert all(
            -0.5 <= point[0] <= 2.5 and -0.5 <= point[1] <= 1.5
            for point in (start, end)
        )


def test_tiled_vector_path_is_rejected_as_before(tmp_path):
    graph, crossing, coordinates = drawing_case()
    with pytest.raises(ValueError, match="raster"):
        draw_layout(
            graph,
            crossing,
            coordinates,
            options=DrawingOptions(tile_surroundings=True),
            save_path=tmp_path / "invalid.svg",
            show=False,
        )


@pytest.mark.parametrize("winding", [2, -2, 3, -3])
@pytest.mark.parametrize("horizontal_wrap", [False, True])
def test_drawn_edge_preserves_full_winding(monkeypatch, winding, horizontal_wrap):
    """Check actual renderer segments, not just the unused geometry helper."""
    from torus_layout.drawing import artists

    layers: Layers = {0: [0, 2, 3, 4], 1: [1, 5, 6, 7]}
    source_x, target_x = (1.0, 0.0) if horizontal_wrap else (0.0, 1.0)
    if horizontal_wrap:
        layers = {0: [1, 2, 3, 4], 1: [0, 5, 6, 7]}
    source_y, target_y = (3.0, 0.0) if winding > 0 else (0.0, 3.0)
    positions: Positions = {
        node: (float(layer), float(index))
        for layer, nodes in layers.items()
        for index, node in enumerate(nodes)
    }
    positions.update({0: (source_x, source_y), 1: (target_x, target_y)})
    edge = (0, 1)
    graph = SubdividedGraph(
        Graph(tuple(positions), (edge,)),
        layers,
        {edge: horizontal_wrap},
        {edge: 1},
        (0, 1),
    )
    calls = []

    def capture(ax, start, end, style, edge_width, **kwargs):
        calls.append((start, end, kwargs))

    monkeypatch.setattr(artists, "add_edge_patch", capture)
    figure = create_figure(
        graph,
        CrossingResult(layers, {edge: winding}),
        CoordinateResult(positions, 4.0),
    )
    plt.close(figure)
    assert calls[0][0] == positions[0]
    assert calls[-1][1] == pytest.approx(positions[1])
    assert sum(end[0] - start[0] for start, end, _ in calls) == pytest.approx(
        target_x - source_x + 2 * int(horizontal_wrap)
    )
    assert sum(end[1] - start[1] for start, end, _ in calls) == pytest.approx(
        target_y - source_y + 4 * winding
    )
    assert sum(options["arrow"] for _, _, options in calls) == 1
    assert calls[-1][2]["arrow"] is True
    for _, _, options in calls[1:]:
        assert options.get("shrink_a", 0) == 0
    for _, _, options in calls[:-1]:
        assert options.get("shrink_b", 0) == 0


@pytest.mark.parametrize("winding", [1.5, float("nan"), float("inf")])
def test_drawing_rejects_winding_without_a_periodic_endpoint(winding):
    graph, crossing, coordinates = drawing_case()
    crossing.winding_numbers[1, 3] = winding
    with pytest.raises(ValueError, match="integer winding"):
        create_figure(graph, crossing, coordinates)


def test_surrounding_tiles_are_gray_and_center_is_unchanged():
    from torus_layout.drawing.tiles import create_torus_context_image

    source = Image.new("RGBA", (4, 4), "white")
    source.putpixel((1, 1), (255, 0, 0, 120))
    result = create_torus_context_image(source)
    assert result.crop((2, 2, 6, 6)).tobytes() == source.tobytes()
    background = result.getpixel((6, 6))
    assert isinstance(background, tuple)
    assert background[0] < 255  # white becomes a gray background
    for point in ((6, 6), (7, 7)):
        pixel = result.getpixel(point)
        assert isinstance(pixel, tuple)
        red, green, blue, alpha = pixel
        assert red == green == blue
        assert alpha == 255


@pytest.mark.parametrize("size", [(1200, 400), (400, 1200)])
def test_image_window_matches_aspect_ratio_without_margins(monkeypatch, size):
    from torus_layout.drawing.output import show_image

    before = plt.get_fignums()
    calls = []

    def show(*, block):
        figure = plt.gcf()
        figure.canvas.draw()
        width, height = figure.get_size_inches()
        assert width / height == pytest.approx(size[0] / size[1])
        assert figure.axes[0].get_position().bounds == pytest.approx((0, 0, 1, 1))
        assert block is True
        calls.append(figure)

    monkeypatch.setattr(plt, "show", show)
    show_image(Image.new("RGB", size, "white"))
    assert len(calls) == 1
    assert plt.get_fignums() == before


def test_comparison_context_matches_standalone_image(tmp_path):
    graph, crossing, coordinates = drawing_case()
    options = DrawingOptions(tile_surroundings=True, dpi=96)
    path = tmp_path / "layout.png"
    draw_layout(
        graph, crossing, coordinates, options=options, save_path=path, show=False
    )
    embedded = create_context_image(graph, crossing, coordinates, options=options)
    with Image.open(path) as saved:
        assert embedded.tobytes() == saved.tobytes()


def test_short_boundary_piece_keeps_shaft_and_seam_endpoint():
    from torus_layout.drawing.artists import add_edge_patch
    from torus_layout.drawing.styles import EDGE_STYLES

    fig, ax = plt.subplots()
    try:
        ax.set(xlim=(0, 1), ylim=(0, 1))
        start, end = (0.0, 0.5), (0.005, 0.5)
        add_edge_patch(
            ax, start, end, EDGE_STYLES["horizontal_wrap"], 0.5, arrow=True, shrink_b=10
        )
        (patch,) = ax.patches
        assert isinstance(patch, FancyArrowPatch)
        length = ax.transData.transform(end)[0] - ax.transData.transform(start)[0]
        length *= 72 / fig.dpi
        assert patch.shrinkA == 0
        assert patch.shrinkB == pytest.approx(length / 2)
        assert 0 < patch.get_mutation_scale() < 9
        vertices = cast(NDArray, patch.get_path().vertices)
        assert vertices[0, 0] == pytest.approx(start[0])
    finally:
        plt.close(fig)


def test_default_figure_preserves_layer_and_vertical_node_spacing():
    from torus_layout.drawing.artists import NODE_OUTLINE_WIDTH
    from torus_layout.models import Graph, LayerAssignmentResult, Node
    from torus_layout.subdivision import insert_dummy_nodes

    nodes = tuple(range(20))
    edges = tuple((i, (i + 5) % 20) for i in nodes)
    layers: dict[Node, int] = {i: i % 4 for i in nodes}
    sub = insert_dummy_nodes(
        Graph(nodes, edges), LayerAssignmentResult(layers, {}, 0.0)
    )
    order = {layer: list(layer_nodes) for layer, layer_nodes in sub.layers.items()}
    crossing = CrossingResult(
        order=order, winding_numbers=dict.fromkeys(sub.graph.edges, 0)
    )
    positions: Positions = {
        node: (float(layer), -0.5 + 4.0 * idx)
        for layer, layer_nodes in order.items()
        for idx, node in enumerate(layer_nodes)
    }
    coords = CoordinateResult(positions=positions, period=20.0)
    options = DrawingOptions()
    fig = create_figure(sub, crossing, coords, options=options)
    try:
        fig.canvas.draw()
        axis = fig.axes[0]
        diameter_px = (sqrt(options.node_size) + NODE_OUTLINE_WIDTH) * fig.dpi / 72.0
        p00 = axis.transData.transform((0.0, -0.5))
        p10 = axis.transData.transform((1.0, -0.5))
        p01 = axis.transData.transform((0.0, 3.5))
        layer_gap_px = p10[0] - p00[0]
        vertical_gap_px = abs(p01[1] - p00[1])
        assert layer_gap_px >= diameter_px * 2.5
        assert vertical_gap_px > diameter_px * 1.1
    finally:
        plt.close(fig)


def test_all_edge_styles_are_unified_black_solid():
    from torus_layout.drawing.styles import DEFAULT_EDGE_STYLE, EDGE_STYLES

    assert DEFAULT_EDGE_STYLE["color"] == "#333333"
    assert DEFAULT_EDGE_STYLE["linestyle"] == "-"
    for style in EDGE_STYLES.values():
        assert style["color"] == "#333333"
        assert style["linestyle"] == "-"


def test_rendered_wrap_edges_are_unified_black_solid():
    from matplotlib.colors import to_rgba

    graph, crossing, coordinates = drawing_case()
    fig = create_figure(
        graph,
        crossing,
        coordinates,
        options=DrawingOptions(show_legend=True),
    )
    try:
        axis = fig.axes[0]
        arrow_patches = [
            patch for patch in axis.patches if isinstance(patch, FancyArrowPatch)
        ]
        assert arrow_patches
        expected_rgba = to_rgba("#333333")
        for patch in arrow_patches:
            assert patch.get_edgecolor() == pytest.approx(expected_rgba)
            assert patch.get_linestyle() in ("-", "solid")
        legend = axis.get_legend()
        assert legend is not None
        assert [text.get_text() for text in legend.get_texts()] == ["Edge"]
    finally:
        plt.close(fig)

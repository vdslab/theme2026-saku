import math
from typing import cast

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import PathCollection

from radial_layout import (
    DummyNode,
    assign_coordinates,
    count_crossings,
    insert_dummy_nodes,
    reduce_crossings,
)
from radial_layout.crossing_reduction import Edge, Node, RadialEmbedding, rotate_level
from radial_layout.drawing import (
    PolarPoint,
    _sample_chain,
    create_radial_figure,
    offset_parallel_polyline,
)


def test_clockwise_rotation_preserves_both_boundaries():
    order: dict[int, list[Node]] = {0: ["a", "b"], 1: ["c", "d"], 2: ["e", "f"]}
    incoming = (("a", "c"), ("b", "d"))
    outgoing = (("c", "f"), ("d", "e"))
    winding: dict[Edge, int] = dict.fromkeys(incoming + outgoing, 0)
    before = count_crossings(order, incoming + outgoing, winding)
    rotate_level(order, winding, 1, 1, incoming, outgoing)
    assert order[1] == ["d", "c"]
    assert winding["a", "c"] == -1
    assert winding["c", "f"] == 1
    assert count_crossings(order, incoming + outgoing, winding) == before


def test_unwinding_and_compaction_align_long_edge_inner_segments():
    hierarchy = insert_dummy_nodes(
        (0, 1, 2, 3, 4, 5),
        ((0, 4), (0, 5), (1, 2), (2, 3), (3, 4)),
        {0: 0, 1: 0, 2: 1, 3: 2, 4: 3, 5: 3},
    )
    winding = dict.fromkeys(hierarchy.edges, 0)
    inner = [edge for edge in hierarchy.edges if set(edge) <= hierarchy.dummy_nodes]
    for edge in inner:
        winding[edge] = 3
    embedding = RadialEmbedding(
        hierarchy.layers,
        winding,
        count_crossings(hierarchy.layers, hierarchy.edges, winding),
    )
    coords = assign_coordinates(embedding)
    assert coords.radii[0] == coords.radii[1] / 3
    for u, v in inner:
        assert coords.winding[u, v] == 0
        assert math.isclose(coords.polar[u][1], coords.polar[v][1])
    assert all(winding[edge] == 3 for edge in inner)


def test_sifting_optimizes_explicit_edge_offsets():
    layers = {0: ("a", "b", "c"), 1: ("x", "y", "z")}
    edges = (("a", "x"), ("a", "z"), ("b", "x"), ("b", "y"), ("c", "y"), ("c", "z"))
    result = reduce_crossings(layers, edges)
    assert result.crossings == 0
    assert result.crossings == count_crossings(result.order, edges, result.winding)


def test_center_edges_are_straight_even_when_offset_was_nonzero():
    order_center: dict[int, tuple[Node, ...]] = {0: ("center",), 1: ("a", "b")}
    winding_center: dict[Edge, int] = {("center", "a"): 1}
    embedding = RadialEmbedding(order_center, winding_center, 0)
    coords = assign_coordinates(embedding)
    points = _sample_chain(("center", "a"), coords.polar, coords.winding)
    x, y = coords.cartesian["a"]
    assert coords.cartesian["center"] == (0, 0)
    assert coords.winding["center", "a"] == 0
    assert all(math.isclose(px * y - py * x, 0, abs_tol=1e-12) for px, py in points)


def test_postprocessing_uses_the_printed_algorithm_2_sign():
    layers = {0: ("a", "b", "c"), 1: ("x", "y", "z")}
    embedding = reduce_crossings(layers, (("a", "y"),), angle_difference="printed")
    # The one-sided search keeps the zero-crossing input on a tie;
    # Algorithm 2 then rotates by -1 for the edge a -> y.
    assert embedding.order[1] == ("z", "x", "y")
    assert embedding.winding["a", "y"] == 0
    assert embedding.crossings == 0


def test_center_spokes_have_zero_offset_after_coordinate_assignment():
    layers = {0: ("root",), 1: ("a", "b", "c"), 2: ("x", "y", "z")}
    spokes = (("root", "a"), ("root", "b"), ("root", "c"))
    edges = spokes + (("a", "z"), ("b", "y"), ("c", "x"))
    embedding = reduce_crossings(layers, edges)
    coordinates = assign_coordinates(embedding)
    assert all(coordinates.winding[edge] == 0 for edge in spokes)
    assert embedding.crossings == count_crossings(
        embedding.order, edges, embedding.winding
    )


def test_reordered_dummy_chains_keep_sifting_result_drawable():
    inner = tuple(DummyNode(i, 1) for i in range(3))
    outer = tuple(DummyNode(i, 2) for i in range(3))
    edges = tuple(zip(inner, outer))
    layers = {1: inner, 2: outer[::-1]}
    assert count_crossings(layers, edges) == 3
    embedding = reduce_crossings(layers, edges)
    coordinates = assign_coordinates(embedding)
    assert embedding.crossings == 0
    assert all(coordinates.polar[u][1] == coordinates.polar[v][1] for u, v in edges)


def test_long_spiral_chords_stay_in_the_band_and_move_outwards():
    polar: dict[Node, PolarPoint] = {"a": (20.0, 1.0), "b": (21.0, 2.0)}
    points = _sample_chain(("a", "b"), polar, {("a", "b"): 3})
    for a, b in zip(points, points[1:]):
        # The derivative of the squared radius of the chord is increasing.
        assert sum(x * (y - x) for x, y in zip(a, b)) > 0


def test_crowded_ring_markers_fit_a_fixed_canvas():
    nodes = tuple(range(30))
    coords = assign_coordinates({0: nodes})
    fig = create_radial_figure(
        nodes,
        (),
        coords.cartesian,
        coords.polar,
        coords.radii,
        {},
        {},
        frozenset(),
        figsize=(4, 4),
    )
    try:
        fig.canvas.draw()
        axis = fig.axes[0]
        markers = cast(PathCollection, axis.collections[0])
        centers = axis.transData.transform([coords.cartesian[n] for n in nodes])
        center_points = [
            (float(row[0]), float(row[1])) for row in np.asarray(centers, dtype=float)
        ]
        neighbor_distance = min(
            math.dist(p, q) for p, q in zip(center_points, center_points[1:])
        )
        linewidth = float(np.atleast_1d(markers.get_linewidth())[0])
        diameter = (math.sqrt(float(markers.get_sizes()[0])) + linewidth) * fig.dpi / 72
        assert diameter < neighbor_distance
    finally:
        plt.close(fig)


def _has_self_intersection(points: list[tuple[float, float]]) -> bool:
    def orient(
        a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]
    ) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    segments = list(zip(points, points[1:]))
    for i in range(len(segments)):
        a, b = segments[i]
        ax0, ax1 = min(a[0], b[0]), max(a[0], b[0])
        ay0, ay1 = min(a[1], b[1]), max(a[1], b[1])
        for j in range(i + 2, len(segments)):
            c, d = segments[j]
            if (
                max(c[0], d[0]) < ax0 - 1e-12
                or min(c[0], d[0]) > ax1 + 1e-12
                or max(c[1], d[1]) < ay0 - 1e-12
                or min(c[1], d[1]) > ay1 + 1e-12
            ):
                continue
            o1 = orient(a, b, c)
            o2 = orient(a, b, d)
            o3 = orient(c, d, a)
            o4 = orient(c, d, b)
            if o1 * o2 < -1e-18 and o3 * o4 < -1e-18:
                return True
    return False


def test_offset_parallel_polyline_separates_straight_and_bent_paths_cleanly():
    straight = [(0.0, 0.0), (2.0, 0.0)]
    pos = offset_parallel_polyline(straight, 0.15)
    neg = offset_parallel_polyline(straight, -0.15)
    assert pos[0] == straight[0] and pos[-1] == straight[-1]
    assert neg[0] == straight[0] and neg[-1] == straight[-1]
    assert max(y for _, y in pos) > 0.1
    assert min(y for _, y in neg) < -0.1
    assert all(
        math.isclose(p[0], q[0], abs_tol=1e-9)
        and math.isclose(p[1], -q[1], abs_tol=1e-9)
        for p, q in zip(pos, neg)
    )

    bent_90 = [(0.0, 0.0), (3.0, 0.0), (3.0, 3.0)]
    bent_75 = [
        (0.0, 0.0),
        (3.0, 0.0),
        (3.0 + 3.0 * math.cos(math.radians(75)), 3.0 * math.sin(math.radians(75))),
    ]
    for path in (bent_90, bent_75):
        for sign in (1.0, -1.0):
            shifted = offset_parallel_polyline(path, sign * 0.2, ramp_distance=0.6)
            assert shifted[0] == path[0] and shifted[-1] == path[-1]
            assert not _has_self_intersection(shifted)


def test_create_radial_figure_separates_reciprocal_edges_and_keeps_single_edges():
    nodes = (0, 1, 2)
    edges = ((0, 1), (1, 0), (1, 2))
    ranks: dict[Node, int] = {0: 0, 1: 1, 2: 2}
    hierarchy = insert_dummy_nodes(nodes, ((0, 1), (1, 2)), ranks)
    embedding = reduce_crossings(hierarchy.layers, hierarchy.edges)
    coords = assign_coordinates(embedding)
    fig = create_radial_figure(
        nodes,
        edges,
        coords.cartesian,
        coords.polar,
        coords.radii,
        hierarchy.chains,
        coords.winding,
        frozenset({(1, 0)}),
        figsize=(4, 4),
    )
    try:
        axis = fig.axes[0]
        lines = [
            [
                (float(row[0]), float(row[1]))
                for row in np.asarray(line.get_xydata(), dtype=float)
            ]
            for line in axis.lines
        ]
        assert len(lines) == 3
        p_fwd, p_rev, p_single = lines
        assert math.dist(p_fwd[0], p_rev[-1]) < 1e-9
        assert math.dist(p_fwd[-1], p_rev[0]) < 1e-9
        mid_fwd = p_fwd[len(p_fwd) // 2]
        mid_rev = p_rev[len(p_rev) // 2]
        assert math.dist(mid_fwd, mid_rev) > 1e-2

        expected_single = _sample_chain(
            hierarchy.chains[(1, 2)], coords.polar, coords.winding
        )
        assert len(p_single) == len(expected_single)
        assert all(
            math.dist(pt_actual, pt) < 1e-9
            for pt_actual, pt in zip(p_single, expected_single)
        )
    finally:
        plt.close(fig)

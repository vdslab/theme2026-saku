"""Fig. 1 of Bachmaier (2007), DOI 10.1109/TVCG.2007.1000.

The inputs come from the labeled edges in both panels. The reference angles
come from the node centers in the vector author PDF of panel (b), measured
counterclockwise from the positive horizontal axis about the center vertex.
Angle and ray differences are measurements against the illustration.
The tests exercise the ordinary layout pipeline.
"""

import cmath
from itertools import pairwise
from math import degrees, radians, sqrt, tau
from typing import cast

import matplotlib.pyplot as plt
from numpy.typing import NDArray
import pytest

from radial_layout import (
    assign_coordinates,
    assign_layers,
    insert_dummy_nodes,
    reduce_crossings,
)
from radial_layout.drawing import _sample_chain, _sampling_steps, create_radial_figure

NODES = tuple(range(1, 24))
EDGES = (
    (1, 2),
    (1, 3),
    (1, 4),
    (1, 18),
    (2, 5),
    (2, 20),
    (3, 6),
    (3, 7),
    (3, 16),
    (4, 8),
    (5, 9),
    (5, 10),
    (5, 11),
    (5, 12),
    (6, 13),
    (6, 14),
    (7, 14),
    (7, 15),
    (8, 16),
    (8, 17),
    (8, 18),
    (9, 19),
    (10, 19),
    (11, 19),
    (11, 20),
    (12, 20),
    (13, 20),
    (13, 21),
    (14, 21),
    (15, 21),
    (15, 22),
    (16, 22),
    (16, 23),
    (17, 23),
    (18, 19),
    (18, 23),
)
RINGS = ((1,), (2, 3, 4), (5, 6, 7, 8), tuple(range(9, 19)), tuple(range(19, 24)))
ANGLES = dict(
    zip(
        NODES[1:],
        (
            77.189,
            205.047,
            285.057,
            41.847,
            173.441,
            205.401,
            286.369,
            353.287,
            25.642,
            58.419,
            90.812,
            157.023,
            189.275,
            221.447,
            253.791,
            286.364,
            320.264,
            42.096,
            107.222,
            189.114,
            237.754,
            286.411,
        ),
    )
)
# Polar angles where the PDF strokes meet the middle of each traversed band.
# The few 0.45 offsets avoid the illustrated node border or arrowhead.
STROKE_ANGLES = (
    (76.324,),
    (-155.557,),
    (-73.139,),
    (-39.741, -39.741, -39.741),
    (57.226,),
    (102.396, 122.848, 116.594),
    (-168.630,),
    (-155.417,),
    (
        -128.937,
        -106.039,
    ),
    (-73.133,),
    (18.351,),
    (34.480,),
    (50.219,),
    (65.565,),
    (166.132,),
    (-179.813,),
    (-160.558,),
    (-147.807,),
    (-88.398,),
    (-73.399,),
    (-57.550,),
    (17.996,),
    (33.010,),
    (51.183,),
    (80.251,),
    (98.423,),
    (133.921,),
    (172.364,),
    (-170.667,),
    (-153.010,),
    (-131.711,),
    (-113.250,),
    (-90.682,),
    (-73.403,),
    (-2.401,),
    (-54.117,),
)
CLIPPED_BANDS = {(1, 2, 0), (1, 3, 0), (1, 4, 0), (3, 16, 2), (4, 8, 1), (8, 17, 2)}


@pytest.fixture(scope="module")
def figure_layout():
    ranks = assign_layers(NODES, EDGES)
    hierarchy = insert_dummy_nodes(NODES, EDGES, ranks)
    embedding = reduce_crossings(hierarchy.layers, hierarchy.edges)
    return hierarchy, embedding, assign_coordinates(embedding)


def test_fig1_graph_rings_order_and_crossings(figure_layout):
    hierarchy, embedding, coordinates = figure_layout
    assert len(NODES) == 23 and len(EDGES) == 36
    assert len(hierarchy.dummy_nodes) == 5 and len(hierarchy.edges) == 41
    assert embedding.crossings == 0
    for radius, ring in enumerate(RINGS):
        assert {node for node in NODES if coordinates.polar[node][0] == radius} == set(
            ring
        )
        by_angle = sorted(ring, key=lambda node: coordinates.polar[node][1] % tau)
        start = by_angle.index(ring[0])
        assert tuple(by_angle[start:] + by_angle[:start]) == ring


def reference_angle_errors(hierarchy, coordinates):
    """Compare positions and strokes after fitting one rotation to the vertices."""
    offsets = [
        cmath.rect(1, coordinates.polar[n][1] - radians(a)) for n, a in ANGLES.items()
    ]
    rotation = cmath.phase(sum(offsets))
    vertex_errors = [
        abs(degrees(cmath.phase(z * cmath.rect(1, -rotation)))) for z in offsets
    ]
    samples = _sampling_steps(coordinates.polar, coordinates.winding)
    errors = []
    for (u, v), angles in zip(EDGES, STROKE_ANGLES, strict=True):
        route = _sample_chain(
            hierarchy.chains[u, v], coordinates.polar, coordinates.winding, samples
        )
        pieces = list(pairwise(complex(x, y) for x, y in route))
        inner = round(coordinates.polar[u][0])
        for band, angle in enumerate(angles, start=inner):
            radius = band + (0.45 if (u, v, band) in CLIPPED_BANDS else 0.5)
            (segment,) = ((a, b) for a, b in pieces if abs(a) <= radius < abs(b))
            a, b = segment
            for _ in range(36):
                mid = (a + b) / 2
                if abs(mid) < radius:
                    a = mid
                else:
                    b = mid
            errors.append(
                abs(degrees(cmath.phase(a * cmath.rect(1, -radians(angle) - rotation))))
            )

    def rms(values):
        return sqrt(sum(error**2 for error in values) / len(values))

    return {
        "vertex_rms_degrees": rms(vertex_errors),
        "vertex_max_degrees": max(vertex_errors),
        "centerline_rms_degrees": rms(errors),
        "centerline_max_degrees": max(errors),
    }


def test_fig1_drawn_centerlines_match_embedding(figure_layout):
    from experiments.torus_study.geometry import crossing_metrics, planar_route

    hierarchy, embedding, coordinates = figure_layout
    figure = create_radial_figure(
        NODES,
        EDGES,
        coordinates.cartesian,
        coordinates.polar,
        coordinates.radii,
        hierarchy.chains,
        coordinates.winding,
        frozenset(),
    )
    try:
        axis = figure.axes[0]
        routes = [
            planar_route(edge, list(map(tuple, cast(NDArray, line.get_xydata()))))
            for edge, line in zip(EDGES, axis.lines, strict=True)
        ]
        assert (
            crossing_metrics(routes, None)["geometric_crossings"] == embedding.crossings
        )
    finally:
        plt.close(figure)


def test_fig1_coordinates_do_not_depend_on_vertex_labels(figure_layout):
    _, _, reference = figure_layout
    renamed = {node: f"vertex-{24 - node}" for node in NODES}
    nodes = tuple(renamed.values())
    edges = tuple((renamed[u], renamed[v]) for u, v in EDGES)
    hierarchy = insert_dummy_nodes(nodes, edges, assign_layers(nodes, edges))
    embedding = reduce_crossings(hierarchy.layers, hierarchy.edges)
    coordinates = assign_coordinates(embedding)
    for node in NODES:
        assert coordinates.polar[renamed[node]] == pytest.approx(reference.polar[node])
    assert coordinates.winding == {
        tuple(renamed.get(node, node) for node in edge): winding
        for edge, winding in reference.winding.items()
    }

"""Executable examples derived from Bachmaier (2007), §§II–V."""

from fractions import Fraction
import importlib
from itertools import product
from math import ceil, cos, floor, pi, sin, tau
from pathlib import Path
import subprocess
import sys

import pytest

from radial_layout import (
    DummyNode,
    assign_coordinates,
    assign_layers,
    count_crossings,
    insert_dummy_nodes,
)
from radial_layout import crossing_reduction as crossing
from radial_layout.crossing_reduction import Edge, Node
from radial_layout.coordinate_assignment import assign_within_layer_coordinates
from radial_layout.drawing import PolarPoint, _sample_chain, _sampling_steps


@pytest.mark.parametrize(
    "source_sign,target_sign,offset",
    tuple(product((-1, 0, 1), (-1, 0, 1), range(-3, 4))),
)
def test_lemma_1_matches_open_interval_of_integer_turns(
    source_sign, target_sign, offset
):
    # Use 1/3 rather than the signum formula: the two lifted angles in Eq. (4)
    # coincide exactly when their affine difference passes an integer turn.
    first, last = sorted((Fraction(source_sign, 3), Fraction(target_sign, 3) + offset))
    expected = max(0, ceil(last) - floor(first) - 1)
    assert crossing._crossings_from_signs(source_sign, target_sign, offset) == expected


def test_algorithm_1_parting_orders_incident_edges_by_fixed_endpoints():
    fixed, free = list("abc"), list("xyz")
    edges = [("c", "x"), ("a", "x"), ("b", "y"), ("c", "z")]
    winding: dict[Edge, int] = dict.fromkeys(edges, 0)
    crossing._sift_boundary(fixed, free, edges, winding)
    # The first improvement for x reduces ax before cx. When z is processed
    # last, the equal-crossing candidate does not replace its starting offset.
    assert free == list("zxy")
    assert winding == {("c", "x"): 1, ("a", "x"): 0, ("b", "y"): 0, ("c", "z"): 1}
    assert count_crossings({0: fixed, 1: free}, edges, winding) == 0


@pytest.mark.parametrize(
    ("method", "expected"),
    [
        ("cartesian-barycenter", ("y", "x", "z")),
        ("cartesian-median", ("x", "y", "z")),
    ],
)
def test_cartesian_heuristics_use_componentwise_centers(method, expected):
    # x's neighbors have angles 0°, 45°, and 180°, producing mean angle
    # 45° and componentwise median angle 0°. y has angle 22.5° for both.
    fixed, free = tuple("abcdefgh"), list("zyx")
    edges = (("a", "x"), ("b", "x"), ("e", "x"), ("a", "y"), ("b", "y"), ("c", "z"))
    winding = dict.fromkeys(edges, 0)
    crossing._cartesian_boundary(fixed, free, edges, winding, method)
    assert tuple(free) == expected
    assert winding == crossing.assign_winding_numbers({0: fixed, 1: free}, edges)


@pytest.mark.parametrize(
    "source,target,expected_order,expected_offset",
    [
        ("a", "z", list("yzx"), 1),  # -2 positions in a ring of three vertices.
        ("b", "x", list("zxy"), -1),  # floor(1.5 + 0.5) = 2; x crosses the ray.
    ],
)
def test_algorithm_2_uses_the_printed_average(
    source, target, expected_order, expected_offset
):
    order = {0: list("ab"), 1: list("xyz")}
    edge = source, target
    winding = {edge: 0}
    crossing.balance_level_rotation(
        order, winding, 1, [edge], [], angle_difference="printed"
    )
    assert order[1] == expected_order
    assert winding[edge] == expected_offset


def test_algorithm_2_geometric_average_can_shorten_a_spiral():
    order = {0: list("abc"), 1: list("xyz")}
    edge = ("a", "y")
    winding: dict[Edge, int] = {edge: 0}
    crossing.balance_level_rotation(
        order, winding, 1, [edge], [], angle_difference="geometric"
    )
    assert order[1] == list("yzx")
    assert winding[edge] == 0
    # Both endpoints now have angle zero, so the spiral becomes a straight spoke.
    embedding_order: dict[int, tuple[Node, ...]] = {
        level: tuple(nodes) for level, nodes in order.items()
    }
    coordinates = assign_coordinates(
        crossing.RadialEmbedding(embedding_order, winding, 0)
    )
    assert coordinates.polar["a"][1] == pytest.approx(coordinates.polar["y"][1])


def test_algorithm_2_default_minimizes_the_absolute_mean_signed_span():
    order = {0: list("abcd"), 1: list("xyz")}
    edges = (("a", "z"), ("b", "z"), ("a", "y"))
    winding = {edge: 0 for edge in edges}
    crossing.balance_level_rotation(order, winding, 1, edges, ())
    signed_mean = sum(
        Fraction(order[1].index(v), len(order[1]))
        - Fraction(order[0].index(u), len(order[0]))
        + winding[u, v]
        for u, v in edges
    ) / len(edges)
    assert abs(signed_mean) <= Fraction(1, 2 * len(order[1]))


def test_algorithm_1_accepts_the_initial_embedding_windings(monkeypatch):
    layers = {0: ("a", "b", "c"), 1: ("x", "y", "z")}
    edges = (("a", "z"), ("b", "x"), ("c", "y"))
    initial: dict[Edge, int] = {("a", "z"): -1, ("b", "x"): 0, ("c", "y"): 0}
    calls = []
    monkeypatch.setattr(
        crossing,
        "_sift_boundary",
        lambda fixed, free, edges, winding, **kwargs: calls.append(winding.copy()),
    )
    embedding = crossing.reduce_crossings(layers, edges, initial_winding=initial)
    assert calls[0] == initial
    assert embedding.crossings == crossing.count_crossings(layers, edges, initial) == 0
    assert initial["a", "z"] == -1


def test_sweeps_restart_from_the_best_half_round_and_stop_at_a_plateau(monkeypatch):
    layers = {0: ("a", "b"), 1: ("x", "y", "z"), 2: ("p", "q"), 3: ("s", "t")}
    edges = (("a", "y"), ("b", "x"), ("y", "p"), ("x", "q"), ("p", "t"), ("q", "s"))
    starts = []

    def sweep(fixed, free, edges, winding, **kwargs):
        if tuple(fixed) == layers[0]:
            starts.append(tuple(free))
            free[:] = ["y", "x", "z"]
        if tuple(fixed) == layers[2] and "x" in free:
            free[:] = ["x", "y", "z"]

    monkeypatch.setattr(crossing, "_sift_boundary", sweep)
    embedding = crossing.reduce_crossings(layers, edges, rounds=10, initial_winding={})
    assert starts == [layers[1], ("y", "x", "z")]
    assert embedding.crossings == 1


def test_stalled_sifting_can_restart_from_a_better_cartesian_embedding():
    from generator.dag import generate_dag

    nodes, edges = generate_dag(20, 0.3, 11)
    hierarchy = insert_dummy_nodes(nodes, edges, assign_layers(nodes, edges))
    median_seed = crossing.reduce_crossings(
        hierarchy.layers, hierarchy.edges, method="cartesian-median"
    )
    embedding = crossing.reduce_crossings(hierarchy.layers, hierarchy.edges)
    assert embedding.crossings <= median_seed.crossings
    coordinates = assign_coordinates(embedding)
    assert all(
        abs((coordinates.polar[v][1] - coordinates.polar[u][1]) / tau + offset) < 1
        for (u, v), offset in coordinates.winding.items()
        if coordinates.polar[u][0] > 0
    )


def test_section_iv_sifts_the_first_band_of_a_singleton_first_level(monkeypatch):
    original_sift = crossing._sift_boundary
    calls = []

    def observed_sift(fixed, free, edges, winding, *args, **kwargs):
        calls.append((tuple(fixed), set(edges)))
        return original_sift(fixed, free, edges, winding, *args, **kwargs)

    monkeypatch.setattr(crossing, "_sift_boundary", observed_sift)
    edges = [("root", "a"), ("root", "b")]
    crossing.reduce_crossings({0: ("root",), 1: ("a", "b")}, edges, rounds=1)
    assert calls[0] == (("root",), set(edges))


def test_section_v_d_can_exclude_center_spokes_before_sifting(monkeypatch):
    calls = []
    monkeypatch.setattr(
        crossing,
        "_sift_boundary",
        lambda fixed, free, edges, winding, **kwargs: calls.append(
            (tuple(fixed), tuple(edges))
        ),
    )
    layers = {0: ("root",), 1: ("a", "b"), 2: ("p", "q")}
    spokes = (("root", "a"), ("root", "b"))
    edges = spokes + (("a", "p"), ("b", "q"))
    embedding = crossing.reduce_crossings(
        layers, edges, method="sifting", exclude_center_spokes=True
    )
    assert calls
    assert all(
        "root" not in fixed and not set(spokes).intersection(band)
        for fixed, band in calls
    )
    assert all(embedding.winding[edge] == 0 for edge in spokes)
    assert (
        crossing.count_crossings(embedding.order, edges, embedding.winding)
        == embedding.crossings
    )

    global_emb = crossing.reduce_crossings(
        layers, edges, method="global-sifting", exclude_center_spokes=True
    )
    assert all(global_emb.winding[edge] == 0 for edge in spokes)
    assert (
        crossing.count_crossings(global_emb.order, edges, global_emb.winding)
        == global_emb.crossings
    )


def test_section_v_b_unwinds_every_band_before_rotating_any_ray():
    a, b = DummyNode(0, 1), DummyNode(1, 1)
    A, B, C = DummyNode(0, 2), DummyNode(1, 2), DummyNode(1, 3)
    order: dict[int, tuple[Node, ...]] = {
        0: ("p", "q"),
        1: (a, b),
        2: (B, A),
        3: (C, "x"),
        4: ("y",),
    }
    winding: dict[Edge, int] = {
        ("p", a): 0,
        ("q", b): 0,
        (a, A): 0,
        (b, B): 1,
        (B, C): 0,
        (A, "x"): 0,
        (C, "y"): 0,
    }
    coordinates = assign_coordinates(
        crossing.RadialEmbedding(order, winding, 0), layer_gap=1
    )
    assert all(coordinates.winding[edge] == 0 for edge in ((a, A), (b, B), (B, C)))
    assert coordinates.winding[A, "x"] == 0
    assert coordinates.polar[B][1] == pytest.approx(coordinates.polar[C][1])


def test_section_v_b_removes_wraps_propagated_by_the_previous_ray():
    a, b = DummyNode(0, 1), DummyNode(1, 1)
    A, B, X = DummyNode(0, 2), DummyNode(1, 2), DummyNode(2, 2)
    B3, X3 = DummyNode(1, 3), DummyNode(2, 3)
    order: dict[int, tuple[Node, ...]] = {
        0: ("p", "q"),
        1: (a, b, "r"),
        2: (X, B, A),
        3: (B3, X3, "x"),
        4: ("y", "z"),
    }
    winding: dict[Edge, int] = {
        ("p", a): 0,
        ("q", b): 0,
        ("r", X): 0,
        (a, A): 0,
        (b, B): 1,
        (X, X3): 0,
        (B, B3): 1,
        (A, "x"): 0,
        (B3, "y"): 0,
        (X3, "z"): 0,
    }
    inner = ((a, A), (b, B), (X, X3), (B, B3))
    assert count_crossings(order, inner, winding) == 0
    # Moving X and B past the first ray produces offsets 1 and 2 in the next
    # band. The final condition in §V-B still requires offset 0 for both.
    coordinates = assign_coordinates(
        crossing.RadialEmbedding(order, winding, 0), layer_gap=1
    )
    for u, v in inner:
        assert coordinates.winding[u, v] == 0
        assert coordinates.polar[u][1] == pytest.approx(coordinates.polar[v][1])
    # Layer 3's ray move wrapped (B3, y), so layer 4 (which has no inner
    # segments) re-balances to remove the artificial ray wrap from outer edges.
    assert (coordinates.winding[B3, "y"], coordinates.winding[X3, "z"]) == (0, 0)


def test_section_v_rejects_type_2_without_enumerating_pairs(monkeypatch):
    sources = tuple(DummyNode(i, 1) for i in range(4))
    targets = tuple(DummyNode(i, 2) for i in range(4))
    order: dict[int, tuple[Node, ...]] = {1: sources, 2: targets}
    edges = tuple(zip(sources, targets[2:] + targets[:2]))
    winding: dict[Edge, int] = {edge: 3 + (i >= 2) for i, edge in enumerate(edges)}
    assert crossing.count_crossings(order, edges, winding) == 0

    def forbid_pair(*args):
        pytest.fail("the coordinate phase must validate an entire band in one scan")

    monkeypatch.setattr(crossing, "_pair_crossings", forbid_pair)
    coordinates = assign_coordinates(crossing.RadialEmbedding(order, winding, 0))
    assert all(coordinates.winding[edge] == 0 for edge in edges)
    winding[edges[0]] += 1
    with pytest.raises(ValueError, match="no crossing inner segments"):
        assign_coordinates(crossing.RadialEmbedding(order, winding, 0))


def test_sections_v_b_to_v_d_do_not_rotate_bands_without_inner_segments():
    order: dict[int, tuple[Node, ...]] = {0: ("a", "b"), 1: ("x", "y")}
    winding: dict[Edge, int] = {("a", "y"): 2}
    coordinates = assign_coordinates(
        crossing.RadialEmbedding(order, winding, 0), layer_gap=1, start_angle=0
    )
    assert coordinates.winding == winding
    for node, expected in {
        "a": (0.5, 0),
        "b": (0.5, pi),
        "x": (1.5, pi / 3),
        "y": (1.5, 2 * pi / 3),
    }.items():
        assert coordinates.polar[node] == pytest.approx(expected)


def test_bk_compacts_blocks_inside_each_class_before_shifting_classes():
    bk = importlib.import_module(assign_within_layer_coordinates.__module__)
    levels = {0: ("a", "c"), 1: ("c2", "d"), 2: ("b", "d2")}
    root = {"a": "a", "c": "c", "c2": "c", "d": "d", "b": "b", "d2": "d"}
    # Class a->c->d has distances 0, 1, 2. The other class contains b,
    # which must be no closer than 10 to d and shifts from 0 to -8.
    assert bk._horizontal_compaction(levels, root, {0: 1, 1: 1, 2: 10}) == {
        "a": 0,
        "c": 1,
        "c2": 1,
        "d": 2,
        "b": -8,
        "d2": 2,
    }


def test_section_v_a2_can_assign_longest_paths_before_splitting_classes():
    bk = importlib.import_module(assign_within_layer_coordinates.__module__)
    levels = {0: ("a", "c"), 1: ("c2", "d"), 2: ("b", "d2")}
    root = {"a": "a", "c": "c", "c2": "c", "d": "d", "b": "b", "d2": "d"}
    # When the whole graph is layered first, b -> d pushes block d to x=10
    # before class shifts, even though a, c, and d belong to one class.
    assert bk._horizontal_compaction(
        levels, root, {0: 1, 1: 1, 2: 10}, compact_globally=True
    ) == {
        "a": 0,
        "c": 1,
        "c2": 1,
        "d": 10,
        "b": 0,
        "d2": 10,
    }


def test_bk_type_1_marking_spares_shared_endpoints_and_prefers_inner_segments():
    bk = importlib.import_module(assign_within_layer_coordinates.__module__)
    a, b = DummyNode(0, 0), DummyNode(0, 1)
    levels = {0: ("left", a, "right"), 1: ("left2", b, "right2")}
    layers = {node: level for level, nodes in levels.items() for node in nodes}
    edges = (
        (a, b),
        ("left", "right2"),
        ("right", "left2"),
        ("left", "left2"),
        ("left", b),
        (a, "right2"),
    )
    assert bk._mark_inner_segment_conflicts(levels, edges, layers, {a, b}) == {
        ("left", "right2"),
        ("right", "left2"),
    }


def test_equations_4_and_5_use_edge_specific_spiral_samples():
    polar: dict[Node, PolarPoint] = {
        "a": (0.5, 0.0),
        "b": (0.5, 2.0),
        "x": (1.5, tau / 8),
        "y": (1.5, 4.0),
    }
    winding: dict[Edge, int] = {("a", "x"): 0, ("b", "y"): 0}
    steps = _sampling_steps(polar, winding)
    spiral = _sample_chain(("a", "x"), polar, winding, steps)
    alone = _sample_chain(("a", "x"), polar, {("a", "x"): 0})
    assert spiral == alone
    assert len(spiral) == ceil(Fraction(3, 2) * Fraction(1, 8) * 24) + 1
    for i, (x, y) in enumerate(spiral):
        t = i / (len(spiral) - 1)
        assert (x, y) == pytest.approx(
            ((0.5 + t) * cos(t * pi / 4), (0.5 + t) * sin(t * pi / 4))
        )


def test_equation_5_quality_is_selectable():
    polar = {"a": (0.5, 0.0), "x": (1.5, tau / 8)}
    winding = {("a", "x"): 0}
    for quality in (16, 32):
        steps = _sampling_steps(polar, winding, quality=quality)
        assert steps == {("a", "x"): 3 * quality // 16}


def test_polyline_approximation_does_not_add_crossings_to_close_spirals():
    # Eq. (4) gives angles that separate linearly from s and never coincide
    # again. The two estimates from Eq. (5) straddle the rounding threshold.
    angle = 5 * tau / 36
    polar: dict[Node, PolarPoint] = {
        "s": (0.5, 0.0),
        "a": (1.5, angle - 1e-5),
        "b": (1.5, angle + 1e-5),
    }
    winding: dict[Edge, int] = {("s", "a"): 0, ("s", "b"): 0}
    steps = _sampling_steps(polar, winding)
    left, right = [_sample_chain(edge, polar, winding, steps) for edge in winding]

    def side(a, b, p):
        return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])

    for a, b in zip(left, left[1:]):
        for c, d in zip(right, right[1:]):
            assert not (
                side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0
            )


def test_radial_pipeline_is_independent_of_common_layout_modules():
    source = str(Path(__file__).resolve().parents[2])
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            f"""
import sys
sys.path.insert(0, {source!r})
from radial_layout import assign_layers, insert_dummy_nodes, remove_cycles
from radial_layout import assign_coordinates, reduce_crossings
nodes = tuple(range(4))
edges = ((0, 1), (1, 2), (2, 3), (0, 3))
dag = remove_cycles(nodes, edges)
hierarchy = insert_dummy_nodes(dag.nodes, dag.edges, assign_layers(dag.nodes, dag.edges))
assign_coordinates(reduce_crossings(hierarchy.layers, hierarchy.edges))
assert not any(name.startswith('layout_common') for name in sys.modules)
""",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_sections_iii_to_v_pipeline_has_aligned_inner_segment_and_center():
    # A chain of three edges fixes the ranks. The shortcut must receive two
    # dummies on consecutive rings and become radial between them.
    nodes = tuple("abcd")
    edges = (("a", "b"), ("b", "c"), ("c", "d"), ("a", "d"))
    ranks = assign_layers(nodes, edges)
    assert ranks == dict(zip(nodes, range(4)))
    hierarchy = insert_dummy_nodes(nodes, edges, ranks)
    path = hierarchy.chains["a", "d"]
    assert path == ("a", DummyNode(3, 1), DummyNode(3, 2), "d")
    embedding = crossing.reduce_crossings(hierarchy.layers, hierarchy.edges)
    coordinates = assign_coordinates(embedding, layer_gap=1, start_angle=0)
    assert coordinates.radii == dict(enumerate(range(4)))
    assert coordinates.cartesian["a"] == (0, 0)
    inner = (path[1], path[2])
    assert coordinates.winding[inner] == 0
    assert coordinates.polar[inner[0]][1] == pytest.approx(
        coordinates.polar[inner[1]][1]
    )
    assert len(_sample_chain(inner, coordinates.polar, coordinates.winding)) == 2


def test_singleton_free_layer_has_zero_winding_in_sifting_and_postprocessing():
    fixed = ["a", "b", "c", "d"]
    free = ["sink"]
    edges = [("b", "sink"), ("c", "sink"), ("d", "sink")]
    winding = dict.fromkeys(edges, 1)
    crossing._sift_boundary(fixed, free, edges, winding)
    assert winding == dict.fromkeys(edges, 0)

    embedding = crossing.reduce_crossings({0: fixed, 1: free}, edges)
    assert embedding.winding == dict.fromkeys(edges, 0)
    assert embedding.crossings == 0


def test_non_inner_outer_layer_rebalances_after_preceding_ray_rotation():
    a, b = DummyNode(0, 1), DummyNode(1, 1)
    A, B = DummyNode(0, 2), DummyNode(1, 2)
    order: dict[int, tuple[Node, ...]] = {
        0: ("p", "q"),
        1: (a, b),
        2: (B, A),
        3: ("x", "y"),
    }
    winding: dict[Edge, int] = {
        ("p", a): 0,
        ("q", b): 0,
        (a, A): 0,
        (b, B): 1,
        (A, "y"): 0,
        (B, "x"): 0,
    }
    coordinates = assign_coordinates(
        crossing.RadialEmbedding(order, winding, 0), layer_gap=1
    )
    assert coordinates.winding[a, A] == 0
    assert coordinates.winding[b, B] == 0
    assert coordinates.winding[A, "y"] == 0
    assert coordinates.winding[B, "x"] == 0


def test_global_angle_span_stays_within_single_turn_across_shifted_layers():
    # Layer 1 is shifted right relative to layer 0 via disconnected vertices,
    # so the global horizontal span exceeds every individual layer's span.
    order: dict[int, tuple[Node, ...]] = {
        0: ("a0", "a1", "a2"),
        1: ("b0", "b1", "b2", "b3"),
    }
    winding: dict[Edge, int] = {("a2", "b0"): 0}
    coordinates = assign_coordinates(
        crossing.RadialEmbedding(order, winding, 0), layer_gap=1, start_angle=0
    )
    angles = [angle for _, angle in coordinates.polar.values()]
    assert max(angles) - min(angles) < tau
    assert all(0.0 <= angle < tau for angle in angles)


def test_assign_coordinates_tightens_crossing_preserving_wrapped_edges():
    order: dict[int, tuple[Node, ...]] = {0: ("u0", "u1", "u2", "u3", "u4"), 1: ("v0",)}
    edges = (("u0", "v0"), ("u1", "v0"), ("u4", "v0"))
    winding: dict[Edge, int] = dict.fromkeys(edges, 0)
    coordinates = assign_coordinates(
        crossing.RadialEmbedding(order, winding, 0), layer_gap=1, start_angle=0
    )
    assert coordinates.winding["u4", "v0"] == 1
    assert count_crossings(order, edges, coordinates.winding) == 0
    span = abs(
        (
            coordinates.polar["v0"][1]
            - coordinates.polar["u4"][1]
            + tau * coordinates.winding["u4", "v0"]
        )
        / tau
    )
    assert span < 0.5


def test_ws_20_4_1_has_no_improvable_long_windings():
    from radial_layout.cycle_removal import remove_cycles
    from radial_layout.dummy_insertion import is_dummy_node
    from radial_layout.random_graph import generate_watts_strogatz_digraph

    nodes, edges = generate_watts_strogatz_digraph(
        20, 1, neighbor_count=4, rewiring_probability=0.3
    )
    dag = remove_cycles(nodes, edges)
    hierarchy = insert_dummy_nodes(nodes, dag.edges, assign_layers(nodes, dag.edges))
    embedding = crossing.reduce_crossings(hierarchy.layers, hierarchy.edges)
    coordinates = assign_coordinates(embedding)
    max_turns = max(
        abs((coordinates.polar[v][1] - coordinates.polar[u][1] + tau * w) / tau)
        for (u, v), w in coordinates.winding.items()
        if coordinates.polar[u][0] > 0
    )
    assert max_turns < 0.6
    order_after = {
        lvl: sorted(ns, key=lambda n: coordinates.polar[n][1])
        for lvl, ns in embedding.order.items()
    }
    base_crossings = count_crossings(order_after, hierarchy.edges, coordinates.winding)
    for (u, v), w in coordinates.winding.items():
        if is_dummy_node(u) and is_dummy_node(v) or coordinates.polar[u][0] == 0:
            continue
        t0 = abs((coordinates.polar[v][1] - coordinates.polar[u][1] + tau * w) / tau)
        for dw in (-1, 1):
            t1 = abs(
                (coordinates.polar[v][1] - coordinates.polar[u][1] + tau * (w + dw))
                / tau
            )
            if t1 < t0 - 1e-6:
                alt = coordinates.winding.copy()
                alt[u, v] = w + dw
                assert (
                    count_crossings(order_after, hierarchy.edges, alt) > base_crossings
                )


def test_global_radial_sifting_reduces_long_edge_chain_crossings_on_dag_20_11():
    from generator.dag import generate_dag
    from radial_layout.dummy_insertion import is_dummy_node

    nodes, edges = generate_dag(20, 0.3, 11)
    hierarchy = insert_dummy_nodes(nodes, edges, assign_layers(nodes, edges))
    embedding = crossing.reduce_crossings(hierarchy.layers, hierarchy.edges)
    assert embedding.crossings < 120
    inner = [
        edge
        for edge in hierarchy.edges
        if is_dummy_node(edge[0]) and is_dummy_node(edge[1])
    ]
    assert count_crossings(embedding.order, inner, embedding.winding) == 0

    coordinates = assign_coordinates(embedding)
    order_after = {
        lvl: sorted(ns, key=lambda n: coordinates.polar[n][1])
        for lvl, ns in embedding.order.items()
    }
    base_crossings = count_crossings(order_after, hierarchy.edges, coordinates.winding)
    assert base_crossings == embedding.crossings
    for (u, v), w in coordinates.winding.items():
        if (is_dummy_node(u) and is_dummy_node(v)) or coordinates.polar[u][0] == 0:
            continue
        t0 = abs((coordinates.polar[v][1] - coordinates.polar[u][1] + tau * w) / tau)
        for dw in (-1, 1):
            t1 = abs(
                (coordinates.polar[v][1] - coordinates.polar[u][1] + tau * (w + dw))
                / tau
            )
            if t1 < t0 - 1e-6:
                alt = coordinates.winding.copy()
                alt[u, v] = w + dw
                assert (
                    count_crossings(order_after, hierarchy.edges, alt) > base_crossings
                )


def test_global_radial_sifting_is_independent_of_vertex_labels():
    from generator.dag import generate_dag

    nodes, edges = generate_dag(14, 0.35, 3)
    hierarchy = insert_dummy_nodes(nodes, edges, assign_layers(nodes, edges))
    emb1 = crossing.reduce_crossings(hierarchy.layers, hierarchy.edges)
    assert emb1.crossings > 0
    coords1 = assign_coordinates(emb1)

    renamed = {node: f"v-{100 - node}" for node in nodes}
    nodes2 = tuple(renamed.values())
    edges2 = tuple((renamed[u], renamed[v]) for u, v in edges)
    hierarchy2 = insert_dummy_nodes(nodes2, edges2, assign_layers(nodes2, edges2))
    emb2 = crossing.reduce_crossings(hierarchy2.layers, hierarchy2.edges)
    coords2 = assign_coordinates(emb2)

    assert emb2.crossings == emb1.crossings
    for node in nodes:
        assert coords2.polar[renamed[node]] == pytest.approx(coords1.polar[node])


def test_sift_boundary_preserves_parting_offsets_at_position_zero():
    fixed = ["u0", "u1"]
    free = ["v0", "v1"]
    edges = [("u0", "v0"), ("u1", "v1")]
    winding = dict.fromkeys(edges, 0)
    crossing._sift_boundary(fixed, free, edges, winding)
    # Only position 0 is tested (range(len(free) - 1) == [0]) and decreasing
    # ("u0", "v0") from +1 to 0 keeps 0 crossings (change == 0). The zero-offset
    # parting must still be retained rather than keeping the initial +1.
    assert winding["u0", "v0"] == 0


def test_global_radial_sifting_handles_cyclic_block_precedence():
    # Block precedence has a cycle: chain (d1->d2) precedes chain (e1->e2) on
    # layer 1 while e2 precedes d2 on layer 2. _global_radial_sifting must fall
    # back to normalized block positions rather than skipping optimization.
    d1, d2 = DummyNode(0, 1), DummyNode(0, 2)
    e1, e2 = DummyNode(1, 1), DummyNode(1, 2)
    order: dict[int, list[Node]] = {
        0: ["a", "b"],
        1: [d1, e1],
        2: [e2, d2],
        3: ["y", "x"],
    }
    edges = [
        ("a", d1),
        (d1, d2),
        (d2, "y"),
        ("b", e1),
        (e1, e2),
        (e2, "x"),
    ]
    winding: dict[Edge, int] = dict.fromkeys(edges, 0)
    assert count_crossings(order, edges, winding) == 2
    crossing._global_radial_sifting(order, edges, winding, rounds=5)
    assert count_crossings(order, edges, winding) == 0
    assert count_crossings(order, [(d1, d2), (e1, e2)], winding) == 0


def test_global_radial_sifting_normalizes_singleton_layer_windings():
    order: dict[int, list[Node]] = {0: ["s"], 1: ["a", "b"], 2: ["sink"]}
    edges = [("s", "a"), ("s", "b"), ("a", "sink"), ("b", "sink")]
    winding: dict[Edge, int] = {
        ("s", "a"): 1,
        ("s", "b"): 0,
        ("a", "sink"): 0,
        ("b", "sink"): 1,
    }
    crossing._global_radial_sifting(order, edges, winding, rounds=3)
    assert winding == dict.fromkeys(edges, 0)
    assert count_crossings(order, edges, winding) == 0

"""Tests for Bachmaier et al. (2011) §5.4 global sifting implementation."""

from __future__ import annotations

from random import Random

from generator.watts_strogatz import generate_watts_strogatz_graph
from torus_layout.crossing.initialization import initial_orders
from torus_layout.crossing.lib.crossings import count_all_crossings
from torus_layout.models import Graph, LayerAssignmentResult, Node, SubdividedGraph
from torus_layout.subdivision import insert_dummy_nodes

from experiments.sifting_paper_54 import sift_blocks_paper_54


def _fixed_layer_graph(
    n: int, layers_count: int, avg_out: int, seed: int
) -> SubdividedGraph:
    rng = Random(seed)
    nodes = tuple(range(n))
    layer_of: dict[Node, int] = {u: u % layers_count for u in nodes}
    edges: set[tuple[int, int]] = set()
    for u in nodes:
        v = (u + 1) % n
        if layer_of[v] == (layer_of[u] + 1) % layers_count:
            edges.add((u, v))
    by_layer: dict[int, list[int]] = {i: [] for i in range(layers_count)}
    for u in nodes:
        by_layer[layer_of[u]].append(u)
    target_edges = n * avg_out
    attempts = 0
    while len(edges) < target_edges and attempts < target_edges * 20:
        attempts += 1
        u = rng.randrange(n)
        span = rng.choice((1, 1, 2))
        dst_layer = (layer_of[u] + span) % layers_count
        v = rng.choice(by_layer[dst_layer])
        if u != v:
            edges.add((u, v))
    graph = Graph(nodes, tuple(sorted(edges)))
    assignment = LayerAssignmentResult(
        node_to_layer=layer_of, torus_flags={}, runtime=0.0
    )
    return insert_dummy_nodes(graph, assignment)


def test_paper_54_matches_exact_crossings_and_invariants() -> None:
    configs = [
        (12, 3, 2, 11),
        (18, 3, 3, 22),
        (24, 4, 3, 33),
        (24, 6, 4, 44),
    ]
    for n, layers_count, avg_out, seed in configs:
        sub = _fixed_layer_graph(n, layers_count, avg_out, seed)
        layers = sorted(sub.layers)
        edges = list(sub.graph.edges)
        init_order = initial_orders(sub.layers, layers, edges)[0]
        init_crossings = count_all_crossings(
            init_order, dict.fromkeys(edges, 0), layers, edges
        )

        round_checks: list[tuple[int, int]] = []

        def on_round_end(_r: int, order, winding, tracked: int) -> None:
            exact = count_all_crossings(order, winding, layers, edges)
            round_checks.append((tracked, exact))

        order, winding, stats = sift_blocks_paper_54(
            sub, init_order, layers, rounds=5, on_round_end=on_round_end
        )

        assert stats.rounds_completed >= 1
        for tracked, exact in round_checks:
            assert tracked == exact

        final_exact = count_all_crossings(order, winding, layers, edges)
        assert final_exact <= init_crossings
        assert stats.round_crossings[-1] == final_exact
        fast_order, fast_winding, fast_stats = sift_blocks_paper_54(
            sub, init_order, layers, rounds=5, optimize_work=True
        )
        assert (fast_order, fast_winding) == (order, winding)
        assert fast_stats.round_crossings == stats.round_crossings
        assert fast_stats.parting_advances == stats.parting_advances
        assert fast_stats.parting_tests <= stats.parting_tests

        dummy = sub.dummy_nodes
        for edge, w in winding.items():
            if edge[0] in dummy and edge[1] in dummy:
                assert w == 0
            else:
                assert w in (-1, 0, 1)


def test_paper_54_deterministic_on_watts_strogatz() -> None:
    nodes, edges = generate_watts_strogatz_graph(16, 4, 0.15, seed=7)
    layer_of: dict[Node, int] = {u: u % 4 for u in nodes}
    # Keep only forward-cyclic edges spanning 1 or 2 layers to form a valid torus layering.
    valid_edges = tuple(
        (u, v) for u, v in edges if (layer_of[v] - layer_of[u]) % 4 in (1, 2)
    )
    graph = Graph(tuple(nodes), valid_edges)
    assignment = LayerAssignmentResult(
        node_to_layer=layer_of, torus_flags={}, runtime=0.0
    )
    sub = insert_dummy_nodes(graph, assignment)
    layers = sorted(sub.layers)
    init_order = initial_orders(sub.layers, layers, list(sub.graph.edges))[0]

    o1, w1, s1 = sift_blocks_paper_54(sub, init_order, layers, rounds=5)
    o2, w2, s2 = sift_blocks_paper_54(sub, init_order, layers, rounds=5)
    assert o1 == o2
    assert w1 == w2
    assert s1.round_crossings == s2.round_crossings
    assert s1.parting_tests == s2.parting_tests

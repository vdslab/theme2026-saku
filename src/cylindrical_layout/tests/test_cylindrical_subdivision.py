"""Tests for cyclic dummy insertion (including same-layer edges of span k)."""

from cylindrical_layout.models import CyclicLevelingResult
from cylindrical_layout.subdivision import insert_dummy_nodes


def test_same_layer_edge_has_span_k_and_k_minus_1_dummies() -> None:
    nodes = [0, 1, 2]
    edges = [(0, 1), (1, 2)]
    # 0 and 1 share layer 0 -> span = 4, 3 dummies on layers 1, 2, 3.
    # 1 -> 2 goes layer 0 -> 2 -> span = 2, 1 dummy on layer 1.
    leveling = CyclicLevelingResult(
        node_to_layer={0: 0, 1: 0, 2: 2},
        layer_count=4,
        capacity=2,
        total_span=6,
        method="manual",
    )
    sub = insert_dummy_nodes(nodes, edges, leveling)
    assert len(sub.edge_paths[(0, 1)]) == 5  # u, d1, d2, d3, v
    assert [sub.node_to_layer[n] for n in sub.edge_paths[(0, 1)]] == [0, 1, 2, 3, 0]
    assert len(sub.edge_paths[(1, 2)]) == 3  # u, d1, v
    assert [sub.node_to_layer[n] for n in sub.edge_paths[(1, 2)]] == [0, 1, 2]
    assert (0, 1) in sub.wrap_edges
    assert (1, 2) not in sub.wrap_edges
    assert len(sub.dummy_nodes) == 4

    # Every segment advances by +1 mod k.
    for u, v in sub.edges:
        assert (sub.node_to_layer[u] + 1) % 4 == sub.node_to_layer[v]


def test_wrap_edge_crossing_last_to_first() -> None:
    nodes = [0, 1, 2]
    edges = [(2, 0), (2, 1)]
    leveling = CyclicLevelingResult(
        node_to_layer={0: 0, 1: 1, 2: 2},
        layer_count=3,
        capacity=1,
        total_span=3,
        method="manual",
    )
    sub = insert_dummy_nodes(nodes, edges, leveling)
    assert sub.wrap_edges == frozenset({(2, 0), (2, 1)})
    assert len(sub.edge_paths[(2, 0)]) == 2
    assert len(sub.edge_paths[(2, 1)]) == 3
    for u, v in sub.edges:
        assert (sub.node_to_layer[u] + 1) % 3 == sub.node_to_layer[v]

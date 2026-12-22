"""Tests for global k-level sifting on cyclic layers (zero vertical winding)."""

from cylindrical_layout.crossing_reduction import count_crossings, reduce_crossings
from cylindrical_layout.models import CyclicLevelingResult
from cylindrical_layout.subdivision import insert_dummy_nodes


def _has_type2_conflict(sub, order) -> bool:
    k = sub.layer_count
    for i in range(k):
        j = (i + 1) % k
        up_pos = {v: idx for idx, v in enumerate(order[i])}
        lo_pos = {v: idx for idx, v in enumerate(order[j])}
        inners = [
            (up_pos[u], lo_pos[v])
            for u, v in sub.edges
            if sub.node_to_layer[u] == i
            and u in sub.dummy_nodes
            and v in sub.dummy_nodes
        ]
        for a in range(len(inners)):
            for b in range(a + 1, len(inners)):
                u1, v1 = inners[a]
                u2, v2 = inners[b]
                if (u1 - u2) * (v1 - v2) < 0:
                    return True
    return False


def test_global_sifting_avoids_type2_conflicts_and_handles_span_k() -> None:
    nodes = [0, 1, 2, 3, 4, 5]
    edges = [
        (0, 1),  # same layer -> span 3 (2 dummies)
        (2, 3),  # same layer -> span 3 (2 dummies)
        (0, 4),
        (1, 5),
        (4, 2),
        (5, 3),
        (4, 3),
        (5, 2),
    ]
    leveling = CyclicLevelingResult(
        node_to_layer={0: 0, 1: 0, 2: 1, 3: 1, 4: 2, 5: 2},
        layer_count=3,
        capacity=2,
        total_span=14,
        method="manual",
    )
    sub = insert_dummy_nodes(nodes, edges, leveling)
    init_cross = count_crossings(sub, sub.layers)
    res = reduce_crossings(sub, method="global-sifting", rounds=5)
    assert res.crossings == count_crossings(sub, res.order)
    assert res.crossings <= init_cross
    assert not _has_type2_conflict(sub, res.order)


def test_barycenter_method_works() -> None:
    nodes = [0, 1, 2, 3]
    edges = [(0, 2), (1, 3), (2, 1), (3, 0)]
    leveling = CyclicLevelingResult(
        node_to_layer={0: 0, 1: 0, 2: 1, 3: 1},
        layer_count=2,
        capacity=2,
        total_span=4,
        method="manual",
    )
    sub = insert_dummy_nodes(nodes, edges, leveling)
    res = reduce_crossings(sub, method="barycenter", rounds=5)
    assert res.crossings == count_crossings(sub, res.order)

"""Tests for global k-level sifting on cyclic layers (zero vertical winding)."""

from random import Random
from time import perf_counter

import pytest

from cylindrical_layout.crossing_reduction import (
    _build_blocks,
    _initial_block_sequence,
    _order_from_sequence,
    count_crossings,
    reduce_crossings,
)
from cylindrical_layout.models import (
    CyclicLevelingResult,
    CyclicOrderingResult,
    ProperCyclicGraph,
)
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


def _cycle_with_random_arcs(n: int, k: int, seed: int) -> ProperCyclicGraph:
    rng = Random(seed)
    nodes = list(range(n))
    edges = [(u, (u + 1) % n) for u in nodes]
    for u in nodes:
        v = rng.choice([v for v in nodes if v not in (u, (u + 1) % n)])
        edges.append((u, v))
    leveling = CyclicLevelingResult(
        node_to_layer={u: u % k for u in nodes},
        layer_count=k,
        capacity=(n + k - 1) // k,
        total_span=sum((v % k - u % k) % k or k for u, v in edges),
        method="manual",
    )
    return insert_dummy_nodes(nodes, edges, leveling)


def _full_recount_sifting(
    graph: ProperCyclicGraph, rounds: int
) -> CyclicOrderingResult:
    """Evaluate every block position independently with the full Fenwick count."""
    blocks = _build_blocks(graph)
    node_block = {node: b for b, block in enumerate(blocks) for node in block}
    sequence = _initial_block_sequence(graph, blocks, node_block)
    order = _order_from_sequence(graph, sequence, node_block)
    crossings = count_crossings(graph, order)
    for _ in range(rounds):
        before = crossings
        for block in tuple(sequence):
            remaining = [b for b in sequence if b != block]
            for i in range(len(sequence)):
                candidate = remaining[:i] + [block] + remaining[i:]
                candidate_order = _order_from_sequence(graph, candidate, node_block)
                score = count_crossings(graph, candidate_order)
                if score < crossings:
                    sequence, order, crossings = candidate, candidate_order, score
        if crossings == before:
            break
    return CyclicOrderingResult(order, crossings)


@pytest.mark.parametrize(("n", "k", "rounds"), [(15, 2, 5), (30, 3, 5), (60, 5, 2)])
def test_global_sifting_matches_full_recount(n: int, k: int, rounds: int) -> None:
    sub = _cycle_with_random_arcs(n, k, seed=n)
    result = reduce_crossings(sub, method="global-sifting", rounds=rounds)
    assert result.crossings == count_crossings(sub, result.order)
    assert result.crossings <= count_crossings(sub, sub.layers)
    assert result == _full_recount_sifting(sub, rounds)


def test_global_sifting_200_vertices_finishes_in_seconds() -> None:
    sub = _cycle_with_random_arcs(200, 5, seed=200)
    started = perf_counter()
    result = reduce_crossings(sub, method="global-sifting", rounds=5)
    elapsed = perf_counter() - started
    assert elapsed < 10, f"200-vertex sifting took {elapsed:.2f} seconds"
    assert result.crossings == count_crossings(sub, result.order)
    assert result.crossings <= count_crossings(sub, sub.layers)

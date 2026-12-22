"""Tests for Bachmaier et al. (2008) cyclic leveling."""

import math

import pytest

from cylindrical_layout.layer_assignment import (
    LAYERING_METHODS,
    assign_layers,
    cyclic_span,
    default_layers_and_capacity,
    total_cyclic_span,
)
from cylindrical_layout.models import LayerMethod


def test_cyclic_span_same_layer_equals_k() -> None:
    assert cyclic_span(0, 1, 4) == 1
    assert cyclic_span(1, 3, 4) == 2
    assert cyclic_span(3, 0, 4) == 1
    assert cyclic_span(2, 1, 4) == 3
    # Same layer wraps a full turn (span == k).
    assert cyclic_span(2, 2, 4) == 4
    assert cyclic_span(0, 0, 1) == 1


def test_default_layers_and_capacity() -> None:
    assert default_layers_and_capacity(1) == (1, 1)
    k, omega = default_layers_and_capacity(20)
    assert k == math.ceil(math.sqrt(40))
    assert omega == math.ceil(math.sqrt(40))
    assert k * omega >= 20


@pytest.mark.parametrize("method", LAYERING_METHODS)
def test_all_methods_respect_capacity_and_bounds(method: LayerMethod) -> None:
    nodes = list(range(12))
    edges = [(i, (i + 1) % 12) for i in range(12)] + [
        (0, 4),
        (2, 7),
        (5, 10),
        (9, 1),
    ]
    result = assign_layers(
        nodes, edges, layer_count=4, capacity=3, method=method, seed=42
    )
    assert result.layer_count == 4
    assert result.capacity == 3
    assert set(result.node_to_layer.keys()) == set(nodes)
    counts = [0] * 4
    for v in nodes:
        lv = result.node_to_layer[v]
        assert 0 <= lv < 4
        counts[lv] += 1
    assert all(c <= 3 for c in counts)
    assert result.total_span == total_cyclic_span(edges, result.node_to_layer, 4)


def test_simple_cycle_optimal_span_with_se_mst() -> None:
    nodes = list(range(6))
    edges = [(i, (i + 1) % 6) for i in range(6)]
    result = assign_layers(nodes, edges, layer_count=6, capacity=1, method="se-mst")
    assert result.total_span == 6


def test_se_mst_is_deterministic_and_beats_or_ties_bfs() -> None:
    nodes = list(range(14))
    edges = [(i, (i + 1) % 14) for i in range(14)] + [
        (i, (i + 3) % 14) for i in range(0, 14, 2)
    ]
    bfs = assign_layers(nodes, edges, method="bfs", max_starts=10, seed=0)
    se1 = assign_layers(nodes, edges, method="se-mst", max_starts=10, seed=0)
    se2 = assign_layers(nodes, edges, method="se-mst", max_starts=10, seed=0)
    assert se1 == se2
    assert se1.total_span <= bfs.total_span


def test_invalid_capacity_raises() -> None:
    with pytest.raises(ValueError):
        assign_layers([0, 1, 2, 3, 4], [(0, 1)], layer_count=2, capacity=2)

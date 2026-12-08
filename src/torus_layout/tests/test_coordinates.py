import pytest
from torus_layout import Graph
from torus_layout.models import CrossingResult, Layers, SubdividedGraph
from torus_layout.coordinates import assign_coordinates


@pytest.mark.parametrize(
    "middle_layers, winding, expected",
    [
        (([2], [3, 5]), 0, (0, 0)),
        (([2], [3, 5]), 1, (1, 0)),
        (([2, 7], [5, 3]), 0, (0, 1)),
    ],
)
def test_block_coordinates_join_dummy_paths_when_straight_and_feasible(
    middle_layers,
    winding,
    expected,
):
    order: Layers = {0: [4, 0], 1: middle_layers[0], 2: middle_layers[1], 3: [6, 1]}
    nodes = tuple(node for layer in order.values() for node in layer)
    edges = ((0, 2), (2, 3), (3, 1))
    graph = SubdividedGraph(
        Graph(nodes, edges),
        order,
        {},
        {},
        tuple(node for node in nodes if node not in (2, 3)),
    )
    crossing = CrossingResult(order, {(2, 3): winding})
    result = assign_coordinates(
        graph, crossing, method="brandes_koepf_blocks", min_gap=0.5
    )

    assert result.period == 1.0
    assert (result.positions[2][1], result.positions[3][1]) == tuple(
        rank * 0.5 for rank in expected
    )
    for layer, members in order.items():
        assert all(result.positions[node][0] == layer for node in members)
        ys = [result.positions[node][1] for node in members]
        assert all(b - a >= 0.5 for a, b in zip(ys, ys[1:]))
        assert ys[0] + result.period - ys[-1] >= 0.5


def test_default_unsplit_blocks_expand_period_without_projection(monkeypatch):
    from torus_layout.coordinates import api

    def unexpected_projection(*args):
        pytest.fail("block placement should enforce cyclic gaps directly")

    monkeypatch.setattr(api, "project_all_layers", unexpected_projection)
    order: Layers = {0: [0], 1: [2, 4], 2: [5, 3], 3: [1]}
    nodes = (0, 1, 4, 5, 2, 3)
    edges = ((0, 2), (2, 3), (3, 1))
    graph = SubdividedGraph(Graph(nodes, edges), order, {}, {}, (0, 1, 4, 5))
    crossing = CrossingResult(order, {})

    result = assign_coordinates(graph, crossing, min_gap=0.5)

    assert result.period == 1.5
    assert result.positions[2][1] == result.positions[3][1] == 0.5
    for members in order.values():
        ys = [result.positions[node][1] for node in members]
        assert all(b - a >= 0.5 for a, b in zip(ys, ys[1:]))
        assert ys[0] + result.period - ys[-1] >= 0.5

import copy
import pytest
from torus_layout import Graph
from torus_layout.models import LayerAssignmentResult, Layers, Node
from torus_layout.reporting import boundary_metrics
from torus_layout.subdivision import insert_dummy_nodes
from pathlib import Path
import json

EXPECTED = json.loads(
    (Path(__file__).parent / "fixtures/subdivision_cases.json").read_text()
)

CASES = [
    ((0, 1, 2), ((0, 2), (2, 0)), {0: [0], 1: [1], 2: [2]}, {(2, 0): True}),
    (("a", "b"), (("a", "b"), ("a", "b")), {0: ["a"], 1: [], 2: ["b"]}, {}),
    ((0, 1), ((0, 1), (1, 0)), {2: [0], 7: [1]}, {(1, 0): True}),
    ((0, 1), ((0, 1),), {0: [0]}, {}),
    ((), (), {}, {}),
    ((0, 1), ((0, 1),), {0: [0], 1: [0], 2: [1]}, {}),
]


@pytest.mark.parametrize("case", range(len(CASES)))
def test_subdivision_matches_reference_cases(case):
    nodes, edges, layers, flags = CASES[case]
    original = copy.deepcopy((nodes, edges, layers, flags))
    weights = {edge: 2.5 for edge in edges}
    assignment = LayerAssignmentResult(
        {n: k for k, vs in layers.items() for n in vs}, flags, 0
    )
    actual = insert_dummy_nodes(
        Graph(nodes, edges), assignment, layers=layers, w=weights
    )
    value = [
        list(actual.graph.nodes),
        list(actual.graph.edges),
        list(actual.layers.items()),
        list(actual.torus_flags.items()),
        list(actual.weights.items()),
    ]
    assert json.loads(json.dumps(value)) == EXPECTED[case]
    assert actual.original_nodes == nodes
    assert (nodes, edges, layers, flags) == original


def test_boundary_metrics_count_original_edge_occurrences_and_multiple_windings():
    graph = Graph((0, 1, 2, 3), ((0, 2), (0, 2), (3, 0)))
    assignment = LayerAssignmentResult(
        dict(zip(graph.nodes, range(4))), {(3, 0): True}, 0
    )
    subdivided = insert_dummy_nodes(graph, assignment)
    first, second, third = subdivided.graph.edges[:3]

    assert subdivided.segment_counts == (2, 2, 1)
    assert boundary_metrics(subdivided, {first: 2, second: -1, third: 1}) == {
        "x_seam_edges": 1,
        "x_seam_segments": 1,
        "x_seam_events": 1,
        "y_seam_edges": 2,
        "y_seam_segments": 3,
        "y_seam_events": 4,
    }


def test_layer_index_avoids_repeated_membership_scans():
    class CountingList(list[Node]):
        membership_calls = 0

        def __contains__(self, item):
            type(self).membership_calls += 1
            return super().__contains__(item)

    nodes = tuple(range(300))
    layers: Layers = {
        layer: CountingList(range(layer * 10, (layer + 1) * 10)) for layer in range(30)
    }
    edges = tuple((node, ((node // 10 + 1) % 30) * 10) for node in nodes)
    graph = Graph(nodes, edges)
    assignment = LayerAssignmentResult(
        {n: k for k, ns in layers.items() for n in ns}, {}, 0
    )
    actual = insert_dummy_nodes(graph, assignment, layers=layers)
    assert CountingList.membership_calls == 0
    assert actual.graph.nodes == nodes
    assert actual.graph.edges == edges
    assert actual.layers == layers
    assert actual.segment_counts == (1,) * len(edges)

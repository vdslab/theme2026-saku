import copy
import pytest
from torus_layout import Graph
from generator import generate_graph
from torus_layout.crossing.seam import seam_score
from torus_layout.models import (
    Flags,
    LayerAssignmentResult,
    LayerSearchResult,
    Node,
    PipelineConfig,
)
from torus_layout.pipeline import run_pipeline
from torus_layout.reporting import report_pipeline
from torus_layout.layering.balance import diff, diff_square, qp
from torus_layout.layering import minimize_wraps

CASES = [
    ((0, 1, 2), ((0, 1), (1, 2))),
    ((0, 1, 2), ((0, 1), (1, 2), (2, 0))),
    ((0, 1, 2, 3), ((0, 1), (0, 2), (1, 3), (2, 3))),
    ((0, 1, 2, 3, 4), ((0, 1), (1, 2), (2, 0), (2, 3), (3, 4), (4, 2))),
]


@pytest.mark.parametrize("method", ["diff", "diff_square", "qp", "barycenter"])
@pytest.mark.parametrize("nodes,edges", CASES)
def test_pipeline_preserves_graph_and_builds_complete_layout(
    nodes, edges, method, local_solver, monkeypatch, capsys
):
    for module in (diff, diff_square, qp, minimize_wraps):
        monkeypatch.setattr(module, "create_gurobi_env", local_solver)
    graph = Graph(nodes, edges)
    before = copy.deepcopy(graph)
    actual = run_pipeline(graph, PipelineConfig(balance_method=method, rounds=2))
    assert actual is not None
    assert actual.subdivided.original_nodes == nodes
    assert set(actual.coordinates.positions) == set(actual.subdivided.graph.nodes)
    ranks = actual.assignment.node_to_layer
    height = actual.search.layer_count
    assert height is not None
    for u, v in edges:
        span = ranks[v] - ranks[u] + height * actual.assignment.torus_flags[u, v]
        assert 1 <= span < height
    assert actual.crossing_time >= 0 and actual.coordinate_time >= 0
    assert graph == before
    capsys.readouterr()
    report_pipeline(actual)
    assert "交差数" in capsys.readouterr().out


def test_empty_graph_keeps_none_result(local_solver, monkeypatch):
    for module in (diff, diff_square, qp, minimize_wraps):
        monkeypatch.setattr(module, "create_gurobi_env", local_solver)
    assert run_pipeline(Graph((), ())) is None


def test_joint_seam_uses_zero_internal_legacy_cut_if_unsplit_order_cycles(monkeypatch):
    from torus_layout import pipeline

    nodes, edges, _ = generate_graph("random", 12, seed=3, edge_prob=0.16)
    graph = Graph(tuple(nodes), tuple(edges))
    ranks: dict[Node, int] = dict(zip(nodes, (0, 1, 4, 3, 3, 6, 1, 5, 3, 2, 1, 2)))
    flags: Flags = {(u, v): ranks[u] > ranks[v] for u, v in edges}
    assigned = LayerAssignmentResult(ranks, flags, 0)
    search = LayerSearchResult(7, sum(flags.values()), 0)
    monkeypatch.setattr(pipeline, "assign_layers", lambda *_: (search, assigned))

    with pytest.warns(UserWarning, match="従来方式を適用"):
        joint = run_pipeline(graph, PipelineConfig(rounds=2))
    legacy = run_pipeline(graph, PipelineConfig(rounds=2, seam_method="legacy"))
    assert joint is not None and legacy is not None
    assert joint.seam_method_used == "legacy"
    assert joint.crossing == legacy.crossing
    assert joint.coordinates == legacy.coordinates
    assert seam_score(joint.subdivided, joint.crossing, True) == (0, 5)

import copy
from warnings import catch_warnings

import pytest

from generator import generate_graph
from torus_layout import Graph
from torus_layout.coordinates.blocks import (
    UnsplitBlockOrderError,
    prepare_dummy_blocks,
)
from torus_layout.crossing import reduce_crossings
from torus_layout.crossing.joint_seam import optimize_joint_seam_with_stats
from torus_layout.crossing.seam import seam_score
from torus_layout.layering import minimize_wraps
from torus_layout.layering.balance import diff, diff_square, qp
from torus_layout.models import (
    Flags,
    LayerAssignmentResult,
    LayerSearchResult,
    Node,
    PipelineConfig,
)
from torus_layout.pipeline import run_pipeline
from torus_layout.reporting import report_pipeline
from torus_layout.subdivision import insert_dummy_nodes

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


@pytest.fixture
def cyclic_relaxed_seam_case():
    nodes, edges, _ = generate_graph("random", 12, seed=3, edge_prob=0.16)
    graph = Graph(tuple(nodes), tuple(edges))
    ranks: dict[Node, int] = dict(zip(nodes, (0, 1, 4, 3, 3, 6, 1, 5, 3, 2, 1, 2)))
    flags: Flags = {(u, v): ranks[u] > ranks[v] for u, v in edges}
    assigned = LayerAssignmentResult(ranks, flags, 0)
    search = LayerSearchResult(7, sum(flags.values()), 0)
    return graph, search, assigned


def test_acyclic_joint_seam_resolves_a_cyclic_relaxed_solution(
    cyclic_relaxed_seam_case,
):
    graph, _, assigned = cyclic_relaxed_seam_case
    subdivided = insert_dummy_nodes(graph, assigned)
    crossing = reduce_crossings(
        subdivided, rounds=2, unwind=False, optimize_seams=False
    )
    relaxed, _ = optimize_joint_seam_with_stats(
        subdivided, crossing, require_acyclic_blocks=False
    )
    assert relaxed is not None
    with pytest.raises(UnsplitBlockOrderError):
        prepare_dummy_blocks(
            subdivided, relaxed.order, relaxed.winding_numbers, split=False
        )

    result, stats = optimize_joint_seam_with_stats(subdivided, crossing)
    assert result is not None
    assert stats.exact_optimal and stats.used_astar and stats.expansions > 0
    assert stats.relaxed_cost == 4 and stats.final_cost == 5
    assert seam_score(subdivided, result, True) == (0, 5)
    prepare_dummy_blocks(subdivided, result.order, result.winding_numbers, split=False)

    limited, limited_stats = optimize_joint_seam_with_stats(
        subdivided, crossing, max_expansions=0
    )
    assert limited is not None
    assert limited_stats.hit_expansion_limit and not limited_stats.exact_optimal
    assert limited_stats.expansions == 0
    assert limited_stats.final_cost == limited_stats.uniform_upper_bound == 6
    assert seam_score(subdivided, limited, True) == (0, 6)
    prepare_dummy_blocks(
        subdivided, limited.order, limited.winding_numbers, split=False
    )


def test_pipeline_uses_joint_seam_once_when_relaxed_order_cycles(
    cyclic_relaxed_seam_case, monkeypatch
):
    from torus_layout import pipeline

    graph, search, assigned = cyclic_relaxed_seam_case
    monkeypatch.setattr(pipeline, "assign_layers", lambda *_: (search, assigned))
    seam_methods = []
    coordinate_calls = []

    def record_crossings(*args, **kwargs):
        seam_methods.append(kwargs["seam_method"])
        return reduce_crossings(*args, **kwargs)

    assign_coordinates = pipeline.assign_coordinates

    def record_coordinates(*args, **kwargs):
        coordinate_calls.append(kwargs["method"])
        return assign_coordinates(*args, **kwargs)

    monkeypatch.setattr(pipeline, "reduce_crossings", record_crossings)
    monkeypatch.setattr(pipeline, "assign_coordinates", record_coordinates)
    with catch_warnings(record=True) as warnings:
        joint = run_pipeline(graph, PipelineConfig(rounds=2))
    assert not warnings
    assert joint is not None
    assert joint.seam_method_used == "joint"
    assert seam_methods == ["joint"]
    assert coordinate_calls == ["brandes_koepf_blocks_unsplit"]
    assert seam_score(joint.subdivided, joint.crossing, True) == (0, 5)

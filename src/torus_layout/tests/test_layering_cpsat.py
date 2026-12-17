"""CP-SAT 階層割当バックエンドと Gurobi 実装の等価性・制御・非依存性を検証する。"""

import sys

import pytest

from generator import generate_graph
from torus_layout import Graph
from torus_layout.layering import (
    assign_layers,
    balance_layers,
    find_minimum_configuration,
    minimize_wraps,
)
from torus_layout.layering.balance import diff
from torus_layout.models import (
    Edge,
    LayerAssignmentResult,
    PipelineConfig,
    SolverOptions,
    Weights,
)
from torus_layout.pipeline import run_pipeline

SMALL_CASES = [
    (tuple(range(4)), ((0, 1), (1, 2), (2, 3))),
    (tuple(range(3)), ((0, 1), (1, 2), (2, 0))),
    (("a", "b", "c"), (("a", "b"), ("b", "c"))),
    (tuple(range(5)), ((0, 1), (1, 2), (2, 0), (2, 3), (3, 4), (4, 1))),
    (tuple(range(4)), ()),
]


def _diff_objective(
    assignment: LayerAssignmentResult,
    edges: tuple[tuple[int | str, int | str], ...],
    layer_count: int,
    weights: dict[tuple[int | str, int | str], float] | None = None,
) -> float:
    ranks = assignment.node_to_layer
    flags = assignment.torus_flags
    total = 0.0
    for u, v in set(edges):
        w = 1.0 if weights is None else weights[u, v]
        span = ranks[v] - ranks[u] + (layer_count if flags[u, v] else 0)
        total += w * span
    return total


@pytest.mark.parametrize("nodes,edges", SMALL_CASES)
def test_cpsat_matches_gurobi_on_small_cases(nodes, edges, local_solver, monkeypatch):
    for module in (diff, minimize_wraps):
        monkeypatch.setattr(module, "create_gurobi_env", local_solver)

    graph = Graph(nodes, edges)
    gurobi_res = assign_layers(graph, "diff", solver="gurobi")
    cpsat_res = assign_layers(
        graph,
        "diff",
        solver="cpsat",
        solver_options=SolverOptions(max_time_in_seconds=5.0, num_search_workers=2),
    )
    assert gurobi_res is not None
    assert cpsat_res is not None
    g_search, g_assign = gurobi_res
    c_search, c_assign = cpsat_res

    assert c_search.torus_count == g_search.torus_count
    assert c_search.layer_count == g_search.layer_count
    assert c_search.normalized_status == "OPTIMAL"
    assert c_assign.normalized_status == "OPTIMAL"
    assert c_search.layer_count is not None
    assert _diff_objective(
        c_assign, graph.edges, c_search.layer_count
    ) == pytest.approx(_diff_objective(g_assign, graph.edges, c_search.layer_count))


@pytest.mark.parametrize(
    "graph_type,n,seed,params",
    [
        ("watts_strogatz", 12, 42, {"k": 4, "p": 0.1}),
        ("watts_strogatz", 16, 7, {"k": 4, "p": 0.2}),
        ("cyclic", 12, 11, {"num_cycles": 2, "edge_prob": 0.2}),
        ("mixed", 14, 19, {"edge_prob": 0.2, "cycle_prob": 0.3}),
        ("dag", 15, 5, {"edge_prob": 0.25}),
    ],
)
def test_cpsat_matches_gurobi_on_representative_graphs(
    graph_type, n, seed, params, local_solver, monkeypatch
):
    for module in (diff, minimize_wraps):
        monkeypatch.setattr(module, "create_gurobi_env", local_solver)

    nodes, edges, _ = generate_graph(graph_type, n=n, seed=seed, **params)
    graph = Graph(tuple(nodes), tuple(edges))

    g_res = assign_layers(graph, "diff", solver="gurobi")
    c_res = assign_layers(
        graph,
        "diff",
        solver="cpsat",
        solver_options=SolverOptions(max_time_in_seconds=10.0, num_search_workers=2),
    )
    assert g_res is not None
    assert c_res is not None
    g_search, g_assign = g_res
    c_search, c_assign = c_res

    assert c_search.torus_count == g_search.torus_count
    assert c_search.layer_count == g_search.layer_count
    assert c_search.normalized_status == "OPTIMAL"
    assert c_assign.normalized_status == "OPTIMAL"
    assert c_search.layer_count is not None
    assert _diff_objective(
        c_assign, graph.edges, c_search.layer_count
    ) == pytest.approx(_diff_objective(g_assign, graph.edges, c_search.layer_count))


def test_cpsat_preserves_weighted_minimum_spans(local_solver, monkeypatch):
    for module in (diff, minimize_wraps):
        monkeypatch.setattr(module, "create_gurobi_env", local_solver)
    graph = Graph((0, 1, 2), ((0, 1), (1, 2)))
    weights: Weights = {(0, 1): 2.0, (1, 2): 0.5}
    spans: dict[Edge, int] = {(0, 1): 2, (1, 2): 1}

    g_res = balance_layers(graph, 0, 5, "diff", w=weights, lam=spans, solver="gurobi")
    c_res = balance_layers(graph, 0, 5, "diff", w=weights, lam=spans, solver="cpsat")

    assert c_res.normalized_status == "OPTIMAL"
    assert _diff_objective(c_res, graph.edges, 5, weights) == pytest.approx(
        _diff_objective(g_res, graph.edges, 5, weights)
    )
    assert c_res.node_to_layer[1] - c_res.node_to_layer[0] >= 2
    assert c_res.node_to_layer[2] - c_res.node_to_layer[1] >= 1


def test_cpsat_infeasible_returns_infeasible_status():
    graph = Graph((0, 1), ((0, 1),))
    result = balance_layers(graph, 0, 1, "diff", solver="cpsat")
    assert result.node_to_layer == {}
    assert result.torus_flags == {}
    assert result.normalized_status == "INFEASIBLE"

    fixed = minimize_wraps.solve_fixed_layers(
        list(graph.nodes), list(graph.edges), 1, solver="cpsat"
    )
    assert fixed.torus_count is None
    assert fixed.normalized_status == "INFEASIBLE"


def test_cpsat_rejects_unsupported_methods():
    graph = Graph((0, 1, 2), ((0, 1), (1, 2), (2, 0)))
    with pytest.raises(ValueError, match="solver='cpsat'"):
        balance_layers(graph, 1, 3, "diff_square", solver="cpsat")
    with pytest.raises(ValueError, match="solver='cpsat'"):
        run_pipeline(
            graph, PipelineConfig(solver="cpsat", coordinate_method="torus_lp")
        )


def test_cpsat_time_limit_status_handling():
    nodes, edges, _ = generate_graph("watts_strogatz", n=25, k=4, p=0.25, seed=42)
    graph = Graph(tuple(nodes), tuple(edges))
    search = find_minimum_configuration(
        graph,
        solver="cpsat",
        solver_options=SolverOptions(max_time_in_seconds=0.0001, num_search_workers=1),
    )
    assert search.normalized_status in ("OPTIMAL", "FEASIBLE", "UNKNOWN")
    if search.layer_count is not None:
        assert search.torus_count is not None
        assert search.initial_assignment is not None


def test_cpsat_pipeline_runs_without_gurobipy(monkeypatch):
    monkeypatch.setitem(sys.modules, "gurobipy", None)
    nodes, edges, _ = generate_graph(
        "cyclic", n=10, num_cycles=2, edge_prob=0.1, seed=42
    )
    graph = Graph(tuple(nodes), tuple(edges))
    result = run_pipeline(
        graph,
        PipelineConfig(
            solver="cpsat",
            balance_method="diff",
            solver_options=SolverOptions(max_time_in_seconds=5.0, num_search_workers=2),
        ),
    )
    assert result is not None
    assert result.search.normalized_status in ("OPTIMAL", "FEASIBLE")
    assert result.assignment.normalized_status in ("OPTIMAL", "FEASIBLE")
    assert len(result.coordinates.positions) == len(result.subdivided.graph.nodes)

import pytest
from torus_layout import Graph
from torus_layout.models import LayerAssignmentResult
from gurobipy import GRB
from torus_layout.layering import (
    balance_layers,
    find_minimum_configuration,
)
from torus_layout.layering.balance import diff, diff_square, qp
from torus_layout.layering import minimize_wraps
from itertools import product

CASES = [
    (tuple(range(4)), ((0, 1), (1, 2), (2, 3))),
    (tuple(range(3)), ((0, 1), (1, 2), (2, 0))),
    (("a", "b", "c"), (("a", "b"), ("b", "c"))),
]


def test_infeasible_solution_keeps_empty_result(local_solver, monkeypatch):
    for module in (diff, minimize_wraps):
        monkeypatch.setattr(module, "create_gurobi_env", local_solver)
    graph = Graph((0, 1), ((0, 1),))
    new = balance_layers(graph, 0, 1, "diff")
    assert new.node_to_layer == new.torus_flags == new.layers == {}
    assert (
        minimize_wraps.minimize_torus_edges(list(graph.nodes), list(graph.edges), 1)[4]
        is None
    )


@pytest.mark.parametrize("threshold", [1, 3, 4, 6])
def test_binary_search_keeps_query_sequence(threshold, monkeypatch):
    from torus_layout.layering import search

    queries = []

    def solve(nodes, edges, layers, w=None, lam=None):
        queries.append(layers)
        count = 1 if layers >= threshold else 2
        return {}, {}, {}, 0.0, count

    def solve_candidate(nodes, edges, layers, lam):
        *_, count = solve(nodes, edges, layers)
        return minimize_wraps.FixedLayerSolve(
            LayerAssignmentResult({}, {}, 0), count, GRB.OPTIMAL
        )

    monkeypatch.setattr(search, "solve_fixed_layers", solve_candidate)
    actual = search.find_minimum_configuration(Graph(tuple(range(6)), ()))
    assert (actual.layer_count, actual.torus_count) == (threshold, 1)
    assert queries == {1: [6, 3, 1], 3: [6, 3, 1, 2],
                       4: [6, 3, 5, 4], 6: [6, 3, 5, 6]}[threshold]


def test_search_continues_after_time_limit_with_no_candidate(monkeypatch):
    from torus_layout.layering import search

    results = iter((1, None, 1))

    def solve(nodes, edges, layers, lam):
        return minimize_wraps.FixedLayerSolve(
            LayerAssignmentResult({}, {}, 0), next(results), GRB.TIME_LIMIT
        )

    monkeypatch.setattr(search, "solve_fixed_layers", solve)
    result = search.find_minimum_configuration(Graph(tuple(range(4)), ()))
    assert (result.layer_count, result.torus_count) == (3, 1)


def test_time_limit_with_no_solution_never_reads_variables(local_solver, monkeypatch):
    from contextlib import contextmanager

    @contextmanager
    def immediate_limit():
        with local_solver() as env:
            env.setParam("TimeLimit", 0)
            yield env

    monkeypatch.setattr(minimize_wraps, "create_gurobi_env", immediate_limit)
    result = minimize_wraps.solve_fixed_layers([0, 1], [(0, 1)], 2)
    assert result.status == GRB.TIME_LIMIT
    assert result.torus_count is None
    assert result.assignment.node_to_layer == {}


@pytest.mark.parametrize("nodes,edges", CASES)
def test_layer_search_matches_small_exhaustive_oracle(nodes, edges, local_solver, monkeypatch):
    monkeypatch.setattr(minimize_wraps, "create_gurobi_env", local_solver)
    candidates = []
    for height in range(1, len(nodes) + 1):
        for values in product(range(height), repeat=len(nodes)):
            ranks = dict(zip(nodes, values))
            if all(ranks[u] != ranks[v] for u, v in edges):
                candidates.append((sum(ranks[u] > ranks[v] for u, v in edges), height))
    wraps, height = min(candidates)
    result = find_minimum_configuration(Graph(nodes, edges))
    assert (result.torus_count, result.layer_count) == (wraps, height)


@pytest.mark.parametrize("method", ["diff", "diff_square", "qp"])
def test_balance_preserves_weighted_minimum_spans(method, local_solver, monkeypatch):
    for module in (diff, diff_square, qp):
        monkeypatch.setattr(module, "create_gurobi_env", local_solver)
    graph = Graph((0, 1, 2), ((0, 1), (1, 2)))
    result = balance_layers(graph, 0, 5, method,
                            w={(0, 1): 2.0, (1, 2): 0.5}, lam={(0, 1): 2, (1, 2): 1})
    assert set(result.node_to_layer) == set(graph.nodes)
    assert result.node_to_layer[1] - result.node_to_layer[0] >= 2
    assert result.node_to_layer[2] - result.node_to_layer[1] >= 1
    assert not any(result.torus_flags.values())

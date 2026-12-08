import pytest
from torus_layout import Graph, constants
from torus_layout.models import LayerAssignmentResult
from gurobipy import GRB
from torus_layout.layering import (
    assign_layers,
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
    assert (
        queries
        == {1: [6, 3, 1], 3: [6, 3, 1, 2], 4: [6, 3, 5, 4], 6: [6, 3, 5, 6]}[threshold]
    )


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
def test_layer_search_matches_small_exhaustive_oracle(
    nodes, edges, local_solver, monkeypatch
):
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
    result = balance_layers(
        graph, 0, 5, method, w={(0, 1): 2.0, (1, 2): 0.5}, lam={(0, 1): 2, (1, 2): 1}
    )
    assert set(result.node_to_layer) == set(graph.nodes)
    assert result.node_to_layer[1] - result.node_to_layer[0] >= 2
    assert result.node_to_layer[2] - result.node_to_layer[1] >= 1
    assert not any(result.torus_flags.values())


def test_default_balance_method_is_diff():
    assert constants.DEFAULT_BALANCE_METHOD == "diff"


def test_find_minimum_configuration_returns_valid_initial_assignment(
    local_solver, monkeypatch
):
    monkeypatch.setattr(minimize_wraps, "create_gurobi_env", local_solver)
    graph = Graph((0, 1, 2, 3), ((0, 1), (1, 2), (2, 0), (2, 3)))
    result = find_minimum_configuration(graph)
    assert result.layer_count is not None and result.torus_count is not None
    initial = result.initial_assignment
    assert initial is not None
    assert set(initial.node_to_layer) == set(graph.nodes)
    assert set(initial.torus_flags) == set(graph.edges)
    assert sum(initial.torus_flags.values()) == result.torus_count
    for u, v in graph.edges:
        span = (
            initial.node_to_layer[v]
            - initial.node_to_layer[u]
            + result.layer_count * initial.torus_flags[u, v]
        )
        assert 1 <= span < result.layer_count


@pytest.mark.parametrize(
    "method,module", [("diff", diff), ("diff_square", diff_square)]
)
def test_balance_sets_mip_start_from_initial_assignment(
    method, module, local_solver, monkeypatch
):
    monkeypatch.setattr(module, "create_gurobi_env", local_solver)
    observed: list[tuple[dict[int, float], dict[tuple[int, ...], float]]] = []
    original_optimize = module.optimize

    def capture_start(model):
        model.update()
        y_starts = {
            int(var.VarName.split("[")[1].rstrip("]")): var.Start
            for var in model.getVars()
            if var.VarName.startswith("y[")
        }
        t_starts = {
            tuple(
                int(part) for part in var.VarName.split("[")[1].rstrip("]").split(",")
            ): var.Start
            for var in model.getVars()
            if var.VarName.startswith("t[")
        }
        observed.append((y_starts, t_starts))
        original_optimize(model)

    monkeypatch.setattr(module, "optimize", capture_start)
    graph = Graph((0, 1, 2), ((0, 1), (1, 2), (2, 0)))
    initial = LayerAssignmentResult(
        {0: 0, 1: 1, 2: 2}, {(0, 1): False, (1, 2): False, (2, 0): True}, 0.0
    )
    result = balance_layers(graph, 1, 3, method, initial_assignment=initial)
    assert set(result.node_to_layer) == {0, 1, 2}
    assert len(observed) == 1
    y_starts, t_starts = observed[0]
    assert y_starts == {0: 0.0, 1: 1.0, 2: 2.0}
    assert t_starts == {(0, 1): 0.0, (1, 2): 0.0, (2, 0): 1.0}


def test_assign_layers_passes_warm_start_to_default_diff(local_solver, monkeypatch):
    for module in (diff, minimize_wraps):
        monkeypatch.setattr(module, "create_gurobi_env", local_solver)
    starts: list[float] = []
    original_optimize = diff.optimize

    def capture_start(model):
        model.update()
        starts.extend(var.Start for var in model.getVars())
        original_optimize(model)

    monkeypatch.setattr(diff, "optimize", capture_start)
    graph = Graph((0, 1, 2), ((0, 1), (1, 2), (2, 0)))
    assigned = assign_layers(graph)
    assert assigned is not None
    assert starts and all(value != GRB.UNDEFINED for value in starts)


@pytest.mark.parametrize(
    "initial",
    [
        LayerAssignmentResult({}, {}, 0.0),
        LayerAssignmentResult(
            {0: 0, 1: 0, 2: 1}, {(0, 1): False, (1, 2): False, (2, 0): True}, 0.0
        ),
        LayerAssignmentResult(
            {0: 0, 1: 1, 2: 5}, {(0, 1): False, (1, 2): False, (2, 0): True}, 0.0
        ),
    ],
)
def test_balance_ignores_invalid_or_empty_warm_start(
    initial, local_solver, monkeypatch
):
    monkeypatch.setattr(diff, "create_gurobi_env", local_solver)
    graph = Graph((0, 1, 2), ((0, 1), (1, 2), (2, 0)))
    result = balance_layers(graph, 1, 3, "diff", initial_assignment=initial)
    assert set(result.node_to_layer) == {0, 1, 2}

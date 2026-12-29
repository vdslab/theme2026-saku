from contextlib import nullcontext
from contextvars import copy_context
from itertools import pairwise, permutations, product
from types import SimpleNamespace
from typing import Any, cast

import gurobipy as gp
import pytest
from gurobipy import GRB

from torus_layout import Graph, constants
from torus_layout.layering import (
    assign_layers,
    balance_layers,
    find_minimum_configuration,
    minimize_wraps,
    search,
)
from torus_layout.layering.balance import diff, diff_square, qp
from torus_layout.layering.lib import fas_cuts
from torus_layout.layering.lib.model import add_layer_variables_and_constraints
from torus_layout.layering.lib.results import read_assignment
from torus_layout.layering.lib.scc import (
    decompose_scc,
    ranks_fit,
    reconstruct_integer_layers,
)
from torus_layout.layering.lib.solver import (
    _local_license,
    acquire_gurobi_env,
    optimize,
    shared_gurobi_env,
    use_local_license,
)
from torus_layout.models import Edge, Flags, LayerAssignmentResult, Node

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


@pytest.fixture
def binary_search_case(local_solver, monkeypatch):
    nodes = tuple(range(6))
    forward = tuple(pairwise(nodes))
    edges = forward + tuple((v, u) for u, v in forward)
    graph = Graph(nodes, edges)
    monkeypatch.setattr(minimize_wraps, "create_gurobi_env", local_solver)

    def solve_fas(nodes, edges, **kwargs):
        return {(u, v): u > v for u, v in edges}, 5, GRB.OPTIMAL, "OPTIMAL", 0.0

    monkeypatch.setattr(fas_cuts, "solve_min_fas_component_gurobi", solve_fas)
    return graph


@pytest.mark.parametrize(
    "threshold,expected", [(2, [3, 2]), (3, [3, 2]), (4, [3, 4]), (6, [3, 4, 5])]
)
def test_binary_search_keeps_query_sequence(
    threshold, expected, binary_search_case, monkeypatch
):
    from torus_layout.layering import search

    queries = []

    def solve_candidate(nodes, edges, layers, lam, **kwargs):
        queries.append(layers)
        assert kwargs["max_torus_count"] == 5
        assert kwargs["scc_torus_counts"] == ((tuple(edges), 5),)
        assert kwargs["initial_assignment"] is not None
        if layers < threshold:
            return minimize_wraps.FixedLayerSolve(
                LayerAssignmentResult({}, {}, 0), None, GRB.INFEASIBLE, "INFEASIBLE"
            )
        ranks = {node: node % layers for node in nodes}
        flags = {(u, v): ranks[u] > ranks[v] for u, v in edges}
        return minimize_wraps.FixedLayerSolve(
            LayerAssignmentResult(ranks, flags, 0), 5, GRB.OPTIMAL, "OPTIMAL"
        )

    monkeypatch.setattr(search, "solve_fixed_layers", solve_candidate)
    actual = search.find_minimum_configuration(binary_search_case)
    assert (actual.layer_count, actual.torus_count) == (threshold, 5)
    assert actual.normalized_status == "OPTIMAL"
    assert queries == expected


def test_search_continues_after_time_limit_with_no_candidate(
    binary_search_case, monkeypatch
):
    from torus_layout.layering import search

    queries = []

    def solve(nodes, edges, layers, lam, **kwargs):
        queries.append(layers)
        if layers == 3:
            return minimize_wraps.FixedLayerSolve(
                LayerAssignmentResult({}, {}, 0), None, GRB.TIME_LIMIT, "UNKNOWN"
            )
        ranks = {node: node % layers for node in nodes}
        flags = {(u, v): ranks[u] > ranks[v] for u, v in edges}
        return minimize_wraps.FixedLayerSolve(
            LayerAssignmentResult(ranks, flags, 0), 5, GRB.OPTIMAL, "OPTIMAL"
        )

    monkeypatch.setattr(search, "solve_fixed_layers", solve)
    result = search.find_minimum_configuration(binary_search_case)
    assert queries == [3, 4]
    assert (result.layer_count, result.torus_count) == (4, 5)
    assert result.normalized_status == "FEASIBLE"


def test_search_without_edges_skips_gurobi(monkeypatch):
    def unexpected_env():
        pytest.fail("The empty-edge search should skip environment setup")

    monkeypatch.setattr(minimize_wraps, "create_gurobi_env", unexpected_env)
    result = find_minimum_configuration(Graph((0, "a"), ()))
    assert (result.layer_count, result.torus_count) == (1, 0)
    assert result.normalized_status == "OPTIMAL"
    assert result.solver_status is None and result.solver_time == 0.0
    assert result.initial_assignment is not None
    assert result.initial_assignment.node_to_layer == {0: 0, "a": 0}
    assert result.initial_assignment.torus_flags == {}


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


def test_dag_model_has_only_two_rows_per_free_edge(local_solver):
    nodes: list[Node] = [0, 1, 2]
    edges: list[Edge] = [(0, 1), (1, 2)]
    with local_solver() as env, gp.Model(env=env) as model:
        add_layer_variables_and_constraints(
            model, nodes, edges, 3, dict.fromkeys(edges, 1)
        )
        model.update()
        names = [constraint.ConstrName for constraint in model.getConstrs()]
        assert len(names) == 2 * len(edges)
        assert not any(name.startswith(("max_layer", "torus_def_a")) for name in names)


def test_assign_layers_shares_environment_across_scc_search_and_balance(
    local_solver, monkeypatch
):
    calls = 0

    def counted_factory():
        nonlocal calls
        calls += 1
        return local_solver()

    for module in (diff, minimize_wraps):
        monkeypatch.setattr(module, "create_gurobi_env", counted_factory)
    graph = Graph((0, 1, 2, 3), ((0, 1), (1, 0), (1, 2), (2, 3), (3, 2)))
    assert assign_layers(graph) is not None
    assert calls == 1


def test_fixed_layer_probe_uses_best_bound_and_accepts_start_at_cap(
    local_solver, monkeypatch
):
    monkeypatch.setattr(minimize_wraps, "create_gurobi_env", local_solver)
    nodes: list[Node] = [0, 1, 2]
    edges: list[Edge] = [(0, 1), (1, 0), (1, 2)]
    fixed: frozenset[Edge] = frozenset({(1, 2)})
    spans: dict[Edge, int] = dict.fromkeys(edges, 1)
    initial = LayerAssignmentResult(
        {0: 0, 1: 1, 2: 2},
        {(0, 1): False, (1, 0): True, (1, 2): False},
        0,
    )

    def inspect(model):
        model.update()
        variables = {var.VarName: var.VType for var in model.getVars()}
        assert variables == {
            "y[0]": GRB.INTEGER,
            "y[1]": GRB.INTEGER,
            "y[2]": GRB.INTEGER,
            "t[0,1]": GRB.BINARY,
            "t[1,0]": GRB.BINARY,
        }
        objective = model.getObjective()
        assert {
            objective.getVar(i).VarName: objective.getCoeff(i)
            for i in range(objective.size())
        } == {"t[0,1]": 1, "t[1,0]": 1}
        assert model.ModelSense == GRB.MINIMIZE
        assert model.Params.Cutoff >= 1e90
        assert model.Params.BestBdStop == 1.01
        assert model.Params.BestObjStop == 1.01
        assert model.NumConstrs == 6
        assert model.getVarByName("t[1,0]").Start == 1
        optimize(model)

    monkeypatch.setattr(minimize_wraps, "optimize", inspect)
    result = minimize_wraps.solve_fixed_layers(
        nodes,
        edges,
        3,
        spans,
        max_torus_count=1,
        initial_assignment=initial,
        fixed_zero_edges=fixed,
        scc_torus_counts=((tuple(edges[:2]), 1),),
    )
    assert result.torus_count == 1
    assert result.assignment.torus_flags[1, 2] is False
    assert (
        _assignment_objective(
            result.assignment, edges, 3, spans, dict.fromkeys(edges, 1)
        )
        >= 3
    )


def test_capped_probe_stops_at_user_objective_with_start_at_cap(
    local_solver, monkeypatch
):
    monkeypatch.setattr(minimize_wraps, "create_gurobi_env", local_solver)
    nodes: list[Node] = list(range(4))
    edges: list[Edge] = list(pairwise([*nodes, 0]))
    ranks: dict[Node, int] = dict(enumerate((0, 2, 1, 3)))
    flags: Flags = {(u, v): ranks[u] > ranks[v] for u, v in edges}
    result = minimize_wraps.solve_fixed_layers(
        nodes,
        edges,
        4,
        max_torus_count=2,
        initial_assignment=LayerAssignmentResult(ranks, flags, 0),
    )
    assert result.status == GRB.USER_OBJ_LIMIT
    assert result.normalized_status == "FEASIBLE"
    assert result.torus_count == 2
    assert result.assignment.torus_flags == flags


def test_capped_probe_uses_scc_lower_bounds(local_solver, monkeypatch):
    monkeypatch.setattr(minimize_wraps, "create_gurobi_env", local_solver)
    nodes: list[Node] = list(range(8))
    first: tuple[Edge, ...] = tuple(pairwise((0, 1, 2, 3, 0)))
    second: tuple[Edge, ...] = tuple(pairwise((4, 5, 6, 7, 4)))

    def inspect(model):
        model.update()
        senses = model.getAttr("Sense", model.getConstrs())
        assert senses.count(GRB.GREATER_EQUAL) == 18
        assert GRB.EQUAL not in senses
        optimize(model)

    monkeypatch.setattr(minimize_wraps, "optimize", inspect)
    trial = minimize_wraps.solve_fixed_layers(
        nodes,
        [*first, *second],
        3,
        max_torus_count=4,
        scc_torus_counts=((first, 1), (second, 1)),
    )
    assert trial.torus_count == 4


def test_scc_decomposition_handles_deep_graph_and_self_loops():
    nodes: list[Node] = list(range(2000))
    forward: list[Edge] = list(pairwise(nodes))
    edges: list[Edge] = [*forward, (1500, 1499), (1999, 1999)]
    decomposition = decompose_scc(nodes, edges)
    assert len(decomposition.components) == len(nodes) - 1
    assert decomposition.components[1499] == (1499, 1500)
    assert decomposition.intra_edges[1499] == ((1499, 1500), (1500, 1499))
    assert decomposition.intra_edges[-1] == ((1999, 1999),)
    assert decomposition.inter_edges == frozenset(set(forward) - {(1499, 1500)})


def test_integer_reconstruction_enforces_both_weighted_span_bounds():
    nodes: list[Node] = [0, 1, 2]
    edges: list[Edge] = [(0, 1), (1, 2), (0, 2)]
    spans: dict[Edge, int] = dict.fromkeys(edges, 2)
    flags: Flags = dict.fromkeys(edges, False)
    assert reconstruct_integer_layers(nodes, edges, flags, spans, 5) is None
    assert reconstruct_integer_layers(nodes, edges, flags, spans, 6) == (
        {0: 0, 1: 2, 2: 4},
        5,
    )
    result = reconstruct_integer_layers(
        nodes, edges, dict.fromkeys(edges, True), spans, 6
    )
    assert result == ({0: 4, 1: 2, 2: 0}, 5)


def test_read_assignment_recovers_fractional_ranks():
    nodes: list[Node] = [0, 1]
    edges: list[Edge] = [(0, 1)]
    model: Any = SimpleNamespace(Status=GRB.OPTIMAL, SolCount=1)
    y: Any = {0: SimpleNamespace(X=0.5), 1: SimpleNamespace(X=1.5)}
    ranks, flags = read_assignment(
        model,
        nodes,
        edges,
        y,
        cast(Any, {}),
        fixed_zero_edges=frozenset(edges),
        minimum_spans={(0, 1): 1},
        layer_count=2,
        restore_integer=True,
    )
    assert ranks == {0: 0, 1: 1}
    assert flags == {(0, 1): False}


def test_cycle_detection_deduplicates_and_bounds_short_cycles():
    edges: list[Edge] = [(0, 1), (1, 0), (1, 2), (2, 0), (0, 1), (2, 2)]
    k4_edges: list[Edge] = list(permutations(range(4), 2))
    assert fas_cuts.find_two_cycles(edges) == [((0, 1), (1, 0))]
    assert fas_cuts.find_three_cycles(edges) == [((0, 1), (1, 2), (2, 0))]
    assert fas_cuts.find_three_cycles(edges, max_cycles=0) == []
    assert len(fas_cuts.find_three_cycles(k4_edges, max_cycles=2)) == 2
    cycles = fas_cuts.find_violated_cycles([0, 1, 2], edges)
    assert cycles[0] == [(2, 2)]
    assert set().union(*map(set, cycles)) == set(edges)
    assert all(
        u == v
        for cycle in cycles
        for (_, u), (v, _) in zip(cycle, cycle[1:] + cycle[:1])
    )
    assert fas_cuts.find_violated_cycles([0, 1, 2], [(0, 1), (1, 2)]) == []


@pytest.mark.parametrize(
    "edges",
    [
        [(0, 1), (1, 2), (2, 3), (3, 0)],
        [(0, 1), (1, 0)],
        list(permutations(range(5), 2)),
    ],
)
def test_lazy_fas_matches_exhaustive_orderings(edges, local_solver):
    nodes = sorted({node for edge in edges for node in edge})
    expected = min(
        sum(order.index(u) > order.index(v) for u, v in edges)
        for order in permutations(nodes)
    )
    calls = []

    def optimize_hook(model):
        calls.append(model.ModelName)
        model.Params.TimeLimit = 10
        model.optimize(callback=None)

    flags, count, status, normalized, _ = fas_cuts.solve_min_fas_component_gurobi(
        nodes, edges, env_factory=local_solver, optimize_fn=optimize_hook
    )
    assert calls == ["Torus_MinFAS_LazyCut"]
    assert count == expected and status == GRB.OPTIMAL and normalized == "OPTIMAL"
    assert flags is not None
    assert (
        fas_cuts.find_violated_cycles(
            nodes, [edge for edge in edges if not flags[edge]]
        )
        == []
    )


def _assignment_objective(assignment, edges, layers, spans, weights):
    ranks, flags = assignment.node_to_layer, assignment.torus_flags
    assert all(type(rank) is int and 0 <= rank < layers for rank in ranks.values())
    total = 0.0
    for edge in edges:
        u, v = edge
        assert flags[edge] == (ranks[u] > ranks[v])
        span = ranks[v] - ranks[u] + layers * flags[edge]
        assert spans[edge] <= span <= layers - spans[edge]
        total += weights[edge] * span
    return total


@pytest.mark.parametrize("uniform", [True, False])
def test_diff_uses_simplified_objective_and_improves_warm_start(
    uniform, local_solver, monkeypatch
):
    monkeypatch.setattr(diff, "create_gurobi_env", local_solver)
    nodes: list[Node] = [0, 1, 2]
    edges: list[Edge] = [(0, 1), (1, 0), (1, 2)]
    spans: dict[Edge, int] = dict.fromkeys(edges, 1)
    weights: dict[Edge, float] = (
        dict.fromkeys(edges, 2.0) if uniform else dict(zip(edges, [2.0, 0.5, 4.0]))
    )
    fixed: frozenset[Edge] = frozenset({(1, 2)})
    initial = LayerAssignmentResult(
        {0: 0, 1: 1, 2: 3}, {(0, 1): False, (1, 0): True, (1, 2): False}, 0
    )
    objectives = []

    def inspect(model):
        model.update()
        variables = {var.VarName: var for var in model.getVars()}
        assert all(
            var.VType == GRB.INTEGER
            for name, var in variables.items()
            if name.startswith("y")
        )
        assert "t[1,2]" not in variables
        objective = model.getObjective()
        assert objective.getConstant() == (8.0 if uniform else 0.0)
        assert sum(
            objective.getVar(i).VType == GRB.BINARY for i in range(objective.size())
        ) == (0 if uniform else 2)
        assert variables["y[2]"].Start - variables["y[1]"].Start == 1
        optimize(model)
        objectives.append(model.ObjVal)

    monkeypatch.setattr(diff, "optimize", inspect)
    assignment = diff.optimize_diff(
        nodes,
        edges,
        1,
        4,
        weights,
        spans,
        initial_assignment=initial,
        fixed_zero_edges=fixed,
    )
    assert objectives == pytest.approx(
        [_assignment_objective(assignment, edges, 4, spans, weights)]
    )


def test_diff_recovers_fractional_optimum(local_solver, monkeypatch):
    monkeypatch.setattr(diff, "create_gurobi_env", local_solver)

    def fractional_solution(model):
        model.update()
        # Relax y to continuous inside the hook to exercise fractional recovery.
        for var in model.getVars():
            if var.VarName.startswith("y["):
                var.VType = GRB.CONTINUOUS
        model.addConstr(model.getVarByName("y[0]") == 0.5)
        optimize(model)
        assert model.getVarByName("y[1]").X == pytest.approx(1.5)

    monkeypatch.setattr(diff, "optimize", fractional_solution)
    edge = (0, 1)
    assignment = diff.optimize_diff([0, 1], [edge], 0, 3, {edge: 1.0}, {edge: 1})
    assert _assignment_objective(assignment, [edge], 3, {edge: 1}, {edge: 1.0}) == 1


def test_capped_probe_proves_infeasible_via_best_bound_stop(local_solver, monkeypatch):
    monkeypatch.setattr(minimize_wraps, "create_gurobi_env", local_solver)
    nodes: list[Node] = list(range(4))
    edges: list[Edge] = list(pairwise([*nodes, 0]))
    result = minimize_wraps.solve_fixed_layers(nodes, edges, 4, max_torus_count=0)
    assert result.torus_count is None
    assert result.normalized_status == "INFEASIBLE"


@pytest.mark.parametrize(
    "nodes,edges,min_span",
    [
        (*CASES[0], 1),
        (*CASES[1], 1),
        ((0, 1), ((0, 1), (1, 0)), 1),
        ((0, 1, 2, 3, 4), ((0, 1), (1, 0), (1, 2), (2, 3), (3, 4), (4, 2)), 1),
        (tuple(range(5)), tuple(permutations(range(5), 2)), 1),
        ((0, 1, 2), ((0, 1), (1, 2), (0, 2)), 2),
        ((0, 1, 2, 3), ((0, 1), (1, 0), (1, 2), (2, 3), (3, 2)), 2),
    ],
)
def test_gurobi_lexicographic_optimum_matches_exhaustive_oracle(
    nodes, edges, min_span, local_solver, monkeypatch
):
    for module in (diff, minimize_wraps):
        monkeypatch.setattr(module, "create_gurobi_env", local_solver)
    spans = {
        edge: min_span if min_span == 1 or index % 3 != 1 else 1
        for index, edge in enumerate(edges)
    }
    weights = {edge: 0.5 + index % 4 for index, edge in enumerate(edges)}
    expected = None
    for layers in range(2, len(nodes) * min_span + 1):
        for values in product(range(layers), repeat=len(nodes)):
            ranks = dict(zip(nodes, values))
            diffs = {edge: ranks[edge[1]] - ranks[edge[0]] for edge in edges}
            if not all(
                spans[e] <= abs(delta) <= layers - spans[e]
                for e, delta in diffs.items()
            ):
                continue
            objective = (
                sum(delta < 0 for delta in diffs.values()),
                layers,
                sum(weights[e] * (delta % layers) for e, delta in diffs.items()),
            )
            if expected is None or objective < expected:
                expected = objective

    result = assign_layers(Graph(nodes, edges), w=weights, lam=spans)
    assert result is not None and expected is not None
    search, assignment = result
    assert search.normalized_status == assignment.normalized_status == "OPTIMAL"
    assert (search.torus_count, search.layer_count) == expected[:2]
    assert sum(assignment.torus_flags.values()) == expected[0]
    assert _assignment_objective(
        assignment, edges, search.layer_count, spans, weights
    ) == pytest.approx(expected[2])


@pytest.mark.parametrize("reject_first_read", [False, True])
def test_large_layer_count_four_cycle(local_solver, monkeypatch, reject_first_read):
    from torus_layout.layering.lib import results

    monkeypatch.setattr(minimize_wraps, "create_gurobi_env", local_solver)
    nodes: list[Node] = list(range(4))
    edges: list[Edge] = list(pairwise([*nodes, 0]))
    spans: dict[Edge, int] = dict.fromkeys(edges, 1)
    attempts = []

    def inspect(model):
        model.update()
        attempts.append(
            (model.Params.IntFeasTol, model.Params.FeasibilityTol, model.NumGenConstrs)
        )
        optimize(model)

    def reject_once(*args, **kwargs):
        return ({}, {}) if len(attempts) == 1 else read_assignment(*args, **kwargs)

    if reject_first_read:
        monkeypatch.setattr(results, "read_assignment", reject_once)
    monkeypatch.setattr(minimize_wraps, "optimize", inspect)
    result = minimize_wraps.solve_fixed_layers(nodes, edges, 100_000, spans)
    assert result.torus_count == 1
    assert result.normalized_status == "OPTIMAL"
    assert ranks_fit(
        nodes,
        edges,
        result.assignment.node_to_layer,
        result.assignment.torus_flags,
        spans,
        100_000,
    )
    assert attempts[0] == (pytest.approx(1e-7), pytest.approx(1e-7), 0)
    if reject_first_read:
        assert attempts[1:] == [(1e-9, 1e-9, 8)]


@pytest.mark.parametrize("solver", ["gurobi", "cpsat"])
def test_search_tightens_unproved_wrap_count(solver, local_solver, monkeypatch):
    nodes: tuple[Node, ...] = tuple(range(7))
    cycle: tuple[Edge, ...] = tuple(pairwise((0, 1, 2, 3, 0)))
    edges: tuple[Edge, ...] = cycle + ((0, 2), (0, 4), (4, 5), (5, 6))
    graph = Graph(nodes, edges)
    monkeypatch.setattr(minimize_wraps, "create_gurobi_env", local_solver)
    old_ranks: dict[Node, int] = dict(enumerate((3, 0, 1, 2, 4, 5, 6)))
    old_flags: Flags = {(u, v): old_ranks[u] > old_ranks[v] for u, v in edges}
    queries = []
    step2 = []

    def solve_fas(nodes, edges, **kwargs):
        flags = {e: old_flags[e] for e in edges}
        return flags, sum(flags.values()), GRB.TIME_LIMIT, "FEASIBLE", 0.0

    def solve_trial(nodes, edges, layers, lam, **kwargs):
        cap = kwargs.get("max_torus_count")
        if cap is None:
            return minimize_wraps.FixedLayerSolve(
                LayerAssignmentResult(old_ranks, old_flags, 0),
                sum(old_flags.values()),
                GRB.TIME_LIMIT,
                "FEASIBLE",
            )
        queries.append((layers, cap))
        assert kwargs.get("fixed_zero_edges") is None
        assert kwargs.get("scc_torus_counts") is None
        if layers < 4:
            return minimize_wraps.FixedLayerSolve(
                LayerAssignmentResult({}, {}, 0), None, GRB.INFEASIBLE, "INFEASIBLE"
            )
        ranks: dict[Node, int] = dict(enumerate((0, 1, 2, 3, 1, 2, 3)))
        flags: Flags = {(u, v): ranks[u] > ranks[v] for u, v in edges}
        return minimize_wraps.FixedLayerSolve(
            LayerAssignmentResult(ranks, flags, 0), 1, GRB.OPTIMAL, "OPTIMAL"
        )

    def balance(*args, **kwargs):
        step2.append(kwargs)
        return kwargs["initial_assignment"]

    monkeypatch.setattr(fas_cuts, "solve_min_fas_component_gurobi", solve_fas)
    monkeypatch.setattr(search, "solve_fixed_layers", solve_trial)
    from torus_layout.layering import router

    monkeypatch.setattr(router, "optimize_diff", balance)
    assigned = assign_layers(graph, solver=solver)
    assert assigned is not None
    result, assignment = assigned
    assert queries == [(4, 2), (2, 1), (3, 1)]
    assert (result.torus_count, result.layer_count, result.normalized_status) == (
        1,
        4,
        "FEASIBLE",
    )
    assert result.fixed_zero_edges is result.scc_torus_counts is None
    assert step2[0].get("fixed_zero_edges") is step2[0].get("scc_torus_counts") is None
    assert sum(assignment.torus_flags.values()) == 1


@pytest.mark.parametrize("size", [15, 16])
def test_dense_graph_cycle_rows_fit_local_license(size, local_solver, monkeypatch):
    nodes: list[Node] = list(range(size))
    edges: list[Edge] = list(permutations(nodes, 2))
    row_counts = []

    def inspect(model):
        model.update()
        row_counts.append(model.NumConstrs)
        model.optimize()

    flags, cap, _, status, _ = fas_cuts.solve_min_fas_component_gurobi(
        nodes, [*edges, edges[0]], env_factory=local_solver, optimize_fn=inspect
    )
    assert status == "OPTIMAL" and cap == len(edges) // 2
    assert flags is not None
    initial = LayerAssignmentResult(
        {node: i for i, node in enumerate(nodes)}, flags, 0
    )
    monkeypatch.setattr(minimize_wraps, "create_gurobi_env", local_solver)
    monkeypatch.setattr(minimize_wraps, "optimize", inspect)
    trial = minimize_wraps.solve_fixed_layers(
        nodes, edges, size, max_torus_count=cap, initial_assignment=initial
    )
    assert trial.torus_count == cap
    assert all(0 < rows <= 1600 for rows in row_counts)
    assert len(row_counts) == 2


@pytest.mark.parametrize("solver", ["gurobi", "cpsat"])
def test_unused_minimum_span_is_ignored(solver, local_solver, monkeypatch):
    monkeypatch.setattr(minimize_wraps, "create_gurobi_env", local_solver)
    graph = Graph((0, 1), ((0, 1),))
    spans: dict[Edge, int] = {(0, 1): 1, (1, 0): 3}
    result = find_minimum_configuration(graph, lam=spans, solver=solver)
    assert (result.layer_count, result.torus_count) == (2, 0)
    trial = minimize_wraps.solve_fixed_layers([0, 1], [(0, 1)], 2, spans, solver=solver)
    assert trial.torus_count == 0


def test_shared_environment_respects_license_scope_and_lifetime():
    modes = []

    def factory() -> Any:
        modes.append(_local_license.get())
        return nullcontext(object())

    with shared_gurobi_env(factory) as outer:
        inherited_context = copy_context()
        with use_local_license(True), shared_gurobi_env(factory) as local:
            assert outer is not local
            with acquire_gurobi_env(factory) as acquired:
                assert acquired is local
        with acquire_gurobi_env(factory) as acquired:
            assert acquired is outer

    def check_expired_environment():
        with shared_gurobi_env(factory) as replacement:
            assert replacement is not outer

    inherited_context.run(check_expired_environment)
    assert modes == [False, True, False]

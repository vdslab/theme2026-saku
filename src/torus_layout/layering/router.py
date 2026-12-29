"""既存の階層調整手法を、同じデータ契約で選択する。"""

from contextlib import nullcontext
from time import perf_counter
from typing import Protocol

from .. import constants
from ..models import (
    BalanceMethod,
    Edge,
    Graph,
    LayerAssignmentResult,
    LayerSearchResult,
    Node,
    SolverBackend,
    SolverOptions,
    Weights,
)
from . import minimize_wraps
from .balance.barycenter import optimize_barycenter
from .balance.diff import optimize_diff
from .search import find_minimum_configuration


class BalanceFunction(Protocol):
    def __call__(
        self,
        V: list[Node],
        A: list[Edge],
        torus_count: int,
        layer_count: int,
        w: Weights,
        lam: dict[Edge, int],
        *,
        initial_assignment: LayerAssignmentResult | None = None,
    ) -> LayerAssignmentResult: ...


def _load_gurobi_method(method: str) -> BalanceFunction:
    if method == "diff_square":
        from .balance.diff_square import optimize_diff_square

        return optimize_diff_square
    if method == "qp":
        from .balance.qp import optimize_qp

        return optimize_qp
    raise ValueError(f"Unknown func_type: {method}")


def balance_layers(
    graph: Graph,
    torus_count: int,
    layer_count: int,
    method: BalanceMethod = constants.DEFAULT_BALANCE_METHOD,
    *,
    w: Weights | None = None,
    lam: dict[Edge, int] | None = None,
    initial_assignment: LayerAssignmentResult | None = None,
    solver: SolverBackend = constants.DEFAULT_LAYER_SOLVER,
    solver_options: SolverOptions | None = None,
) -> LayerAssignmentResult:
    return _balance_layers_internal(
        graph,
        torus_count,
        layer_count,
        method,
        w=w,
        lam=lam,
        initial_assignment=initial_assignment,
        solver=solver,
        solver_options=solver_options,
    )


def _balance_layers_internal(
    graph: Graph,
    torus_count: int,
    layer_count: int,
    method: BalanceMethod = constants.DEFAULT_BALANCE_METHOD,
    *,
    w: Weights | None = None,
    lam: dict[Edge, int] | None = None,
    initial_assignment: LayerAssignmentResult | None = None,
    solver: SolverBackend = constants.DEFAULT_LAYER_SOLVER,
    solver_options: SolverOptions | None = None,
    fixed_zero_edges: frozenset[Edge] | None = None,
    scc_torus_counts: tuple[tuple[tuple[Edge, ...], int], ...] | None = None,
) -> LayerAssignmentResult:
    edges = list(set(graph.edges))
    weights: Weights = {edge: 1 for edge in edges} if w is None else w
    spans: dict[Edge, int] = {edge: 1 for edge in edges} if lam is None else lam
    if solver == "cpsat":
        if method == "diff":
            return optimize_diff(
                list(graph.nodes),
                edges,
                torus_count,
                layer_count,
                weights,
                spans,
                initial_assignment=initial_assignment,
                solver="cpsat",
                solver_options=solver_options,
            )
        if method == "barycenter":
            return optimize_barycenter(
                list(graph.nodes),
                edges,
                torus_count,
                layer_count,
                weights,
                spans,
                initial_assignment=initial_assignment,
            )
        raise ValueError(
            f"balance_method={method!r} is not supported with solver='cpsat'; use 'diff' or 'barycenter'"
        )
    if solver != "gurobi":
        raise ValueError(f"Unknown solver backend: {solver!r}")

    if method == "diff":
        return optimize_diff(
            list(graph.nodes),
            edges,
            torus_count,
            layer_count,
            weights,
            spans,
            initial_assignment=initial_assignment,
            solver="gurobi",
            fixed_zero_edges=fixed_zero_edges,
            scc_torus_counts=scc_torus_counts,
        )
    if method == "barycenter":
        return optimize_barycenter(
            list(graph.nodes),
            edges,
            torus_count,
            layer_count,
            weights,
            spans,
            initial_assignment=initial_assignment,
        )
    return _load_gurobi_method(method)(
        list(graph.nodes),
        edges,
        torus_count,
        layer_count,
        weights,
        spans,
        initial_assignment=initial_assignment,
    )


def balance_diff(
    graph: Graph,
    torus_count: int,
    layer_count: int,
    w: Weights | None = None,
    lam: dict[Edge, int] | None = None,
    *,
    solver: SolverBackend = constants.DEFAULT_LAYER_SOLVER,
    solver_options: SolverOptions | None = None,
) -> LayerAssignmentResult:
    return balance_layers(
        graph,
        torus_count,
        layer_count,
        "diff",
        w=w,
        lam=lam,
        solver=solver,
        solver_options=solver_options,
    )


def _split_budget(
    options: SolverOptions | None,
) -> tuple[SolverOptions | None, SolverOptions | None, float | None]:
    if options is None or options.max_time_in_seconds is None:
        return options, options, None
    total = options.max_time_in_seconds
    search_budget = total * 0.7
    return (
        SolverOptions(
            max_time_in_seconds=search_budget,
            num_search_workers=options.num_search_workers,
        ),
        options,
        total,
    )


def assign_layers(
    graph: Graph,
    method: BalanceMethod = constants.DEFAULT_BALANCE_METHOD,
    *,
    w: Weights | None = None,
    lam: dict[Edge, int] | None = None,
    solver: SolverBackend = constants.DEFAULT_LAYER_SOLVER,
    solver_options: SolverOptions | None = None,
) -> tuple[LayerSearchResult, LayerAssignmentResult] | None:
    started = perf_counter()
    search_options, base_options, total_budget = (
        _split_budget(solver_options)
        if solver == "cpsat"
        else (solver_options, solver_options, None)
    )
    factory = minimize_wraps.create_gurobi_env
    env_context = nullcontext()
    if solver == "gurobi" and callable(factory):
        from .lib.solver import shared_gurobi_env

        env_context = shared_gurobi_env(factory)

    with env_context:
        search = find_minimum_configuration(
            graph, w, lam, solver=solver, solver_options=search_options
        )
        if search.layer_count is None or search.torus_count is None:
            return None
        balance_options = base_options
        if total_budget is not None and solver == "cpsat":
            remaining = max(0.05, total_budget - (perf_counter() - started))
            workers = (
                base_options.num_search_workers if base_options is not None else None
            )
            balance_options = SolverOptions(
                max_time_in_seconds=remaining, num_search_workers=workers
            )
        assignment = _balance_layers_internal(
            graph,
            search.torus_count,
            search.layer_count,
            method,
            w=w,
            lam=lam,
            initial_assignment=search.initial_assignment,
            solver=solver,
            solver_options=balance_options,
            fixed_zero_edges=search.fixed_zero_edges,
            scc_torus_counts=search.scc_torus_counts,
        )
        if not assignment.node_to_layer:
            return None
        return search, assignment

"""折返し辺数の目標値を達成する最小のレイヤー数を二分探索する。"""

from dataclasses import replace
from time import perf_counter

from ..models import (
    Edge,
    Graph,
    LayerAssignmentResult,
    LayerSearchResult,
    Node,
    SolverBackend,
    SolverOptions,
    Weights,
)
from .lib.cpsat_model import compress_layers_unit_span
from .minimize_wraps import FixedLayerSolve, solve_fixed_layers


def _remaining_options(
    options: SolverOptions | None, deadline: float | None
) -> tuple[SolverOptions | None, bool]:
    """残り時間予算から SolverOptions を構成し、期限切れかどうかも返す。"""
    if deadline is None:
        return options, False
    remaining = deadline - perf_counter()
    if remaining <= 0.0:
        return options, True
    workers = options.num_search_workers if options is not None else None
    return SolverOptions(
        max_time_in_seconds=remaining, num_search_workers=workers
    ), False


def _compress_solve(
    nodes: list[Node],
    solve: FixedLayerSolve,
    max_span: int,
) -> tuple[int, FixedLayerSolve]:
    """lam=1 のとき使用済み層を詰めた等価解へ圧縮し、実効層数を返す。"""
    if max_span != 1 or not solve.assignment.node_to_layer:
        return len(
            solve.assignment.layers
        ) if solve.assignment.node_to_layer else 1, solve
    compressed_layers, compressed_ranks = compress_layers_unit_span(
        nodes, solve.assignment.node_to_layer
    )
    compressed_assignment = replace(solve.assignment, node_to_layer=compressed_ranks)
    return compressed_layers, replace(solve, assignment=compressed_assignment)


def _find_minimum_configuration_gurobi(
    nodes: list[Node],
    edges: list[Edge],
    lam: dict[Edge, int] | None,
    started: float,
) -> LayerSearchResult:
    max_span = max(lam.values(), default=1) if lam is not None else 1
    max_layers = max(1, len(nodes) * max_span)
    target = solve_fixed_layers(nodes, edges, max_layers, lam)
    solver_time = target.assignment.runtime
    target_count = target.torus_count
    if target_count is None:
        return LayerSearchResult(
            None,
            None,
            perf_counter() - started,
            solver_time=solver_time,
            solver_status=target.status,
            normalized_status=target.normalized_status,
        )

    best_layers, best = max_layers, target
    left, right = 1, max_layers
    while left <= right:
        mid = (left + right) // 2
        trial = solve_fixed_layers(nodes, edges, mid, lam)
        solver_time += trial.assignment.runtime
        if trial.torus_count is not None and trial.torus_count <= target_count:
            best_layers, best = mid, trial
            right = mid - 1
        else:
            left = mid + 1
    return LayerSearchResult(
        best_layers,
        best.torus_count,
        perf_counter() - started,
        solver_time=solver_time,
        solver_status=best.status,
        initial_assignment=best.assignment,
        normalized_status=best.normalized_status,
    )


def _find_minimum_configuration_cpsat(
    nodes: list[Node],
    edges: list[Edge],
    lam: dict[Edge, int] | None,
    started: float,
    solver_options: SolverOptions | None,
) -> LayerSearchResult:
    if not edges:
        ranks = {node: 0 for node in nodes}
        elapsed = perf_counter() - started
        assignment = LayerAssignmentResult(
            ranks, {}, elapsed, None, 0.0, normalized_status="OPTIMAL"
        )
        return LayerSearchResult(
            1,
            0,
            elapsed,
            solver_time=0.0,
            solver_status=assignment.solver_status,
            initial_assignment=assignment,
            normalized_status="OPTIMAL",
        )

    deadline = (
        started + solver_options.max_time_in_seconds
        if solver_options is not None and solver_options.max_time_in_seconds is not None
        else None
    )
    max_span = max(lam.values(), default=1) if lam is not None else 1
    max_layers = max(1, len(nodes) * max_span)

    step_options, expired = _remaining_options(solver_options, deadline)
    if expired:
        return LayerSearchResult(
            None,
            None,
            perf_counter() - started,
            solver_time=0.0,
            normalized_status="UNKNOWN",
        )

    target = solve_fixed_layers(
        nodes,
        edges,
        max_layers,
        lam,
        solver="cpsat",
        solver_options=step_options,
    )
    solver_time = target.assignment.runtime
    target_count = target.torus_count
    if target_count is None:
        return LayerSearchResult(
            None,
            None,
            perf_counter() - started,
            solver_time=solver_time,
            solver_status=target.status,
            normalized_status=target.normalized_status,
        )

    proved_optimal = target.normalized_status == "OPTIMAL"
    if max_span == 1:
        best_layers, best = _compress_solve(nodes, target, max_span)
    else:
        best_layers, best = max_layers, target

    # 自明な層数下界: 辺が存在すれば 1 辺あたり最小スパン lam かつ順/逆とも L - lam 以下が必要。
    left = max(2, 2 * max_span)
    right = best_layers - 1

    while left <= right:
        mid = (left + right) // 2
        if max(best.assignment.node_to_layer.values(), default=-1) < mid:
            best_layers = mid
            right = mid - 1
            continue

        step_options, expired = _remaining_options(solver_options, deadline)
        if expired:
            proved_optimal = False
            break

        trial = solve_fixed_layers(
            nodes,
            edges,
            mid,
            lam,
            solver="cpsat",
            solver_options=step_options,
            max_torus_count=target_count,
            initial_assignment=best.assignment,
        )
        solver_time += trial.assignment.runtime
        if trial.torus_count is not None and trial.torus_count <= target_count:
            if max_span == 1:
                compressed_layers, compressed_trial = _compress_solve(
                    nodes, trial, max_span
                )
                best_layers, best = min(mid, compressed_layers), compressed_trial
                right = best_layers - 1
            else:
                best_layers, best = mid, trial
                right = mid - 1
        elif trial.normalized_status == "INFEASIBLE":
            left = mid + 1
        else:
            # 時間切れ等で実行不能を証明できなかったため、全体としての最適性証明は未完了となる。
            proved_optimal = False
            left = mid + 1

    final_status = "OPTIMAL" if proved_optimal else "FEASIBLE"
    return LayerSearchResult(
        best_layers,
        best.torus_count,
        perf_counter() - started,
        solver_time=solver_time,
        solver_status=best.status,
        initial_assignment=best.assignment,
        normalized_status=final_status,
    )


def find_minimum_configuration(
    graph: Graph,
    w: Weights | None = None,
    lam: dict[Edge, int] | None = None,
    *,
    solver: SolverBackend = "gurobi",
    solver_options: SolverOptions | None = None,
) -> LayerSearchResult:
    started = perf_counter()
    nodes, edges = list(graph.nodes), list(set(graph.edges))
    if solver == "gurobi":
        return _find_minimum_configuration_gurobi(nodes, edges, lam, started)
    if solver == "cpsat":
        return _find_minimum_configuration_cpsat(
            nodes, edges, lam, started, solver_options
        )
    raise ValueError(f"Unknown solver backend: {solver!r}")

"""折返し辺数の目標値を達成する最小のレイヤー数を二分探索する。"""

from contextlib import nullcontext
from dataclasses import replace
from time import perf_counter

from ..models import (
    Edge,
    Flags,
    Graph,
    LayerAssignmentResult,
    LayerSearchResult,
    Node,
    SolverBackend,
    SolverOptions,
    SolverStatus,
    Weights,
)
from . import minimize_wraps
from .lib.cpsat_model import compress_layers_unit_span
from .lib.scc import canonicalize_fas_flags, decompose_scc, ranks_fit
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
    if not edges:
        elapsed = perf_counter() - started
        assignment = LayerAssignmentResult(
            dict.fromkeys(nodes, 0),
            {},
            elapsed,
            solver_time=0.0,
            normalized_status="OPTIMAL",
        )
        return LayerSearchResult(
            1, 0, elapsed, initial_assignment=assignment, normalized_status="OPTIMAL"
        )

    spans = dict.fromkeys(edges, 1) if lam is None else lam
    if any(spans[edge] < 1 for edge in edges):
        raise ValueError("Minimum edge spans must be at least 1")
    max_span = max((spans[edge] for edge in edges), default=1)
    max_layers = max(1, len(nodes) * max_span)
    decomp = decompose_scc(nodes, edges)
    fixed_zero_edges = decomp.inter_edges
    scc_budgets: tuple[tuple[tuple[Edge, ...], int], ...] | None = None
    solver_time = 0.0

    def failed(
        status: int | None, normalized: SolverStatus | None
    ) -> LayerSearchResult:
        return LayerSearchResult(
            None,
            None,
            perf_counter() - started,
            solver_time=solver_time,
            solver_status=status,
            normalized_status=normalized,
        )

    factory = minimize_wraps.create_gurobi_env
    env_context = nullcontext()
    if callable(factory):
        from .lib.solver import shared_gurobi_env

        env_context = shared_gurobi_env(factory)

    with env_context:
        if max_span == 1:
            from gurobipy import GRB

            from .lib.fas_cuts import solve_min_fas_component_gurobi

            proved_optimal = True
            best_status = int(GRB.OPTIMAL)
            flags: Flags = dict.fromkeys(fixed_zero_edges, False)
            budgets: list[tuple[tuple[Edge, ...], int]] = []
            for component, comp_edges in zip(decomp.components, decomp.intra_edges):
                if not comp_edges:
                    continue
                if factory is None:
                    raise ImportError("gurobipy is required when solver='gurobi'")
                comp_flags, count, status, normalized, runtime = (
                    solve_min_fas_component_gurobi(
                        list(component),
                        list(comp_edges),
                        env_factory=factory,
                        optimize_fn=minimize_wraps.optimize,
                    )
                )
                solver_time += runtime
                if comp_flags is None or count is None:
                    return failed(status, normalized)
                best_status = status
                proved_optimal = proved_optimal and normalized == "OPTIMAL"
                flags.update(comp_flags)
                budgets.append((comp_edges, count))

            canonical = canonicalize_fas_flags(nodes, edges, flags)
            if canonical is None:
                return failed(best_status, "UNKNOWN")
            flags, ranks, best_layers = canonical
            target_count = sum(flags.values())
            if proved_optimal:
                scc_budgets = tuple(budgets)
            best_assignment = LayerAssignmentResult(
                ranks,
                flags,
                solver_time,
                best_status,
                solver_time,
                normalized_status="OPTIMAL" if proved_optimal else "FEASIBLE",
            )
        else:
            target = solve_fixed_layers(
                nodes, edges, max_layers, lam, fixed_zero_edges=fixed_zero_edges
            )
            solver_time = target.assignment.runtime
            if target.torus_count is None:
                return failed(target.status, target.normalized_status)
            proved_optimal = target.normalized_status == "OPTIMAL"
            target_count = target.torus_count
            best_layers = max_layers
            best_assignment = target.assignment
            best_status = target.status

        probe_fixed_zero = fixed_zero_edges if proved_optimal else None
        left, right = max(2, 2 * max_span), best_layers - 1
        while left <= right:
            mid = (left + right) // 2
            if ranks_fit(
                nodes,
                edges,
                best_assignment.node_to_layer,
                best_assignment.torus_flags,
                spans,
                mid,
            ):
                best_layers = mid
                right = mid - 1
                continue

            trial = solve_fixed_layers(
                nodes,
                edges,
                mid,
                lam,
                max_torus_count=target_count,
                initial_assignment=best_assignment,
                fixed_zero_edges=probe_fixed_zero,
                scc_torus_counts=scc_budgets,
            )
            solver_time += trial.assignment.runtime
            if trial.torus_count is not None and trial.torus_count <= target_count:
                if trial.torus_count < target_count:
                    target_count = trial.torus_count
                    scc_budgets = None
                    probe_fixed_zero = None
                    proved_optimal = False
                best_layers, best = (
                    _compress_solve(nodes, trial, max_span)
                    if max_span == 1
                    else (mid, trial)
                )
                best_assignment = best.assignment
                best_status = best.status
                right = best_layers - 1
            else:
                if trial.normalized_status != "INFEASIBLE":
                    proved_optimal = False
                left = mid + 1

    return LayerSearchResult(
        best_layers,
        target_count,
        perf_counter() - started,
        solver_time=solver_time,
        solver_status=best_status,
        initial_assignment=best_assignment,
        normalized_status="OPTIMAL" if proved_optimal else "FEASIBLE",
        fixed_zero_edges=probe_fixed_zero,
        scc_torus_counts=scc_budgets,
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
    spans = dict.fromkeys(edges, 1) if lam is None else lam
    max_span = max((spans[edge] for edge in edges), default=1)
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
        if ranks_fit(
            nodes,
            edges,
            best.assignment.node_to_layer,
            best.assignment.torus_flags,
            spans,
            mid,
        ):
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
            if trial.torus_count < target_count:
                target_count = trial.torus_count
                proved_optimal = False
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
    nodes = list(graph.nodes)
    if solver == "gurobi":
        return _find_minimum_configuration_gurobi(
            nodes, list(dict.fromkeys(graph.edges)), lam, started
        )
    if solver == "cpsat":
        return _find_minimum_configuration_cpsat(
            nodes, list(set(graph.edges)), lam, started, solver_options
        )
    raise ValueError(f"Unknown solver backend: {solver!r}")

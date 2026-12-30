"""固定したレイヤー数でトーラス辺数を最小化する。"""

import math
from dataclasses import dataclass
from time import perf_counter
from typing import TYPE_CHECKING

from ..models import (
    Edge,
    Flags,
    LayerAssignmentResult,
    Layers,
    Node,
    SolverBackend,
    SolverOptions,
    SolverStatus,
    Weights,
)
from .lib.cpsat_model import (
    add_cpsat_layer_variables_and_constraints,
    configure_cpsat_solver,
    set_cpsat_objective,
)
from .lib.status import normalize_cpsat_status, normalize_gurobi_status

if TYPE_CHECKING:
    from .lib.solver import create_gurobi_env, optimize
else:
    try:
        from .lib.solver import create_gurobi_env, optimize
    except ImportError:  # pragma: no cover - gurobipy 未導入環境向け
        create_gurobi_env = None  # type: ignore[assignment]
        optimize = None  # type: ignore[assignment]


@dataclass(frozen=True)
class FixedLayerSolve:
    assignment: LayerAssignmentResult
    torus_count: int | None
    status: int
    normalized_status: SolverStatus | None = None


def _solve_fixed_layers_gurobi(
    nodes: list[Node],
    edges: list[Edge],
    layer_count: int,
    spans: dict[Edge, int],
    *,
    max_torus_count: int | None = None,
    initial_assignment: LayerAssignmentResult | None = None,
    fixed_zero_edges: frozenset[Edge] | None = None,
    scc_torus_counts: tuple[tuple[tuple[Edge, ...], int], ...] | None = None,
) -> FixedLayerSolve:
    import gurobipy as gp
    from gurobipy import GRB

    from .lib.model import add_layer_variables_and_constraints
    from .lib.results import has_assignment, read_assignment
    from .lib.solver import acquire_gurobi_env, run_optimize

    if edges and layer_count < 2 * max((spans[edge] for edge in edges), default=1):
        status = int(GRB.INFEASIBLE)
        return FixedLayerSolve(
            LayerAssignmentResult({}, {}, 0.0, status, 0.0, "INFEASIBLE"),
            None,
            status,
            "INFEASIBLE",
        )
    env_factory = create_gurobi_env
    optimize_fn = optimize
    if env_factory is None or optimize_fn is None:
        raise ImportError("gurobipy is required when solver='gurobi'")
    if max_torus_count is not None and len(scc_torus_counts or ()) < 2:
        scc_torus_counts = None
    runtime = 0.0
    with acquire_gurobi_env(env_factory) as env:
        for strict in (False, True):
            with gp.Model(name="Torus_Minimize_Torus_Edges", env=env) as model:
                y, t = add_layer_variables_and_constraints(
                    model,
                    nodes,
                    edges,
                    layer_count,
                    spans,
                    continuous=False,
                    max_torus_count=max_torus_count,
                    initial_assignment=initial_assignment,
                    fixed_zero_edges=fixed_zero_edges,
                    scc_torus_counts=scc_torus_counts,
                    scc_bound_mode="ge" if max_torus_count is not None else "eq",
                    use_indicators=layer_count >= (10**5 if strict else 10**7),
                    strict_tolerances=strict,
                )
                model.setObjective(gp.quicksum(t.values()), GRB.MINIMIZE)
                if max_torus_count is not None:
                    # Keep integer y and full feasible space so Gurobi preserves
                    # integer bound tightening, cuts, and primal heuristics.
                    model.Params.BestBdStop = max_torus_count + 0.01
                    model.Params.BestObjStop = max_torus_count + 0.01
                run_optimize(optimize_fn, model)
                runtime += float(model.Runtime)
                status = int(model.Status)
                solved = has_assignment(model)
                normalized = normalize_gurobi_status(status, solved)
                ranks, flags = read_assignment(
                    model,
                    nodes,
                    edges,
                    y,
                    t,
                    report_failure=False,
                    fixed_zero_edges=fixed_zero_edges,
                    minimum_spans=spans,
                    layer_count=layer_count,
                    restore_integer=True,
                )
                count = sum(flags.values()) if solved else None
                if solved and len(ranks) != len(nodes):
                    ranks, flags, count, normalized = {}, {}, None, "UNKNOWN"
                    continue
                if max_torus_count is not None and (
                    count is None or count > max_torus_count
                ):
                    ranks, flags, count = {}, {}, None
                    if status == GRB.INFEASIBLE or (
                        status
                        in (GRB.OPTIMAL, GRB.USER_OBJ_LIMIT, GRB.TIME_LIMIT, GRB.CUTOFF)
                        and math.isfinite(model.ObjBound)
                        and model.ObjBound > max_torus_count + 1e-4
                    ):
                        normalized = "INFEASIBLE"
                    else:
                        normalized = "UNKNOWN"
                break

    return FixedLayerSolve(
        LayerAssignmentResult(ranks, flags, runtime, status, runtime, normalized),
        count,
        status,
        normalized,
    )


def _solve_fixed_layers_cpsat(
    nodes: list[Node],
    edges: list[Edge],
    layer_count: int,
    spans: dict[Edge, int],
    *,
    solver_options: SolverOptions | None = None,
    max_torus_count: int | None = None,
    initial_assignment: LayerAssignmentResult | None = None,
) -> FixedLayerSolve:
    from ortools.sat.python import cp_model

    started = perf_counter()
    if not edges:
        ranks = {node: 0 for node in nodes}
        elapsed = perf_counter() - started
        return FixedLayerSolve(
            LayerAssignmentResult(
                ranks,
                {},
                elapsed,
                int(cp_model.OPTIMAL),
                elapsed,
                normalized_status="OPTIMAL",
            ),
            0,
            int(cp_model.OPTIMAL),
            normalized_status="OPTIMAL",
        )

    max_span = max((spans[edge] for edge in edges), default=1)
    if layer_count < 2 * max_span:
        elapsed = perf_counter() - started
        return FixedLayerSolve(
            LayerAssignmentResult(
                {},
                {},
                elapsed,
                int(cp_model.INFEASIBLE),
                elapsed,
                normalized_status="INFEASIBLE",
            ),
            None,
            int(cp_model.INFEASIBLE),
            normalized_status="INFEASIBLE",
        )

    model = cp_model.CpModel()
    y, t = add_cpsat_layer_variables_and_constraints(
        model,
        nodes,
        edges,
        layer_count,
        spans,
        max_torus_count=max_torus_count,
        initial_assignment=initial_assignment,
    )
    # 二分探索の判定ステップ (max_torus_count 指定時) は目的関数を置かず実行可能性のみ判定する。
    if max_torus_count is None:
        set_cpsat_objective(model, sum(t.values()))

    cp_solver = cp_model.CpSolver()
    configure_cpsat_solver(cp_solver, solver_options)
    raw_status = int(cp_solver.Solve(model))
    normalized = normalize_cpsat_status(raw_status)
    wall_time = float(cp_solver.WallTime())
    elapsed = perf_counter() - started

    if normalized in ("OPTIMAL", "FEASIBLE"):
        ranks = {node: int(cp_solver.Value(y[node])) for node in nodes}
        flags: Flags = {edge: bool(cp_solver.Value(t[edge])) for edge in edges}
        count = sum(1 for value in flags.values() if value)
        return FixedLayerSolve(
            LayerAssignmentResult(
                ranks,
                flags,
                elapsed,
                raw_status,
                wall_time,
                normalized_status=normalized,
            ),
            count,
            raw_status,
            normalized_status=normalized,
        )

    return FixedLayerSolve(
        LayerAssignmentResult(
            {},
            {},
            elapsed,
            raw_status,
            wall_time,
            normalized_status=normalized,
        ),
        None,
        raw_status,
        normalized_status=normalized,
    )


def solve_fixed_layers(
    nodes: list[Node],
    edges: list[Edge],
    layer_count: int,
    minimum_spans: dict[Edge, int] | None = None,
    *,
    solver: SolverBackend = "gurobi",
    solver_options: SolverOptions | None = None,
    max_torus_count: int | None = None,
    initial_assignment: LayerAssignmentResult | None = None,
    fixed_zero_edges: frozenset[Edge] | None = None,
    scc_torus_counts: tuple[tuple[tuple[Edge, ...], int], ...] | None = None,
) -> FixedLayerSolve:
    if layer_count < 1:
        raise ValueError("L must be a positive layer count")
    spans = dict.fromkeys(edges, 1) if minimum_spans is None else minimum_spans
    if solver == "gurobi":
        return _solve_fixed_layers_gurobi(
            nodes,
            edges,
            layer_count,
            spans,
            max_torus_count=max_torus_count,
            initial_assignment=initial_assignment,
            fixed_zero_edges=fixed_zero_edges,
            scc_torus_counts=scc_torus_counts,
        )
    if solver == "cpsat":
        return _solve_fixed_layers_cpsat(
            nodes,
            edges,
            layer_count,
            spans,
            solver_options=solver_options,
            max_torus_count=max_torus_count,
            initial_assignment=initial_assignment,
        )
    raise ValueError(f"Unknown solver backend: {solver!r}")


def minimize_torus_edges(
    V: list[Node],
    A: list[Edge],
    L: int,
    w: Weights | None = None,
    lam: dict[Edge, int] | None = None,
    *,
    solver: SolverBackend = "gurobi",
    solver_options: SolverOptions | None = None,
) -> tuple[dict[Node, int], Flags, Layers, float, int | None]:
    result = solve_fixed_layers(
        V,
        list(set(A)),
        L,
        lam,
        solver=solver,
        solver_options=solver_options,
    )
    assignment = result.assignment
    return (
        assignment.node_to_layer,
        assignment.torus_flags,
        assignment.layers,
        assignment.runtime,
        result.torus_count,
    )

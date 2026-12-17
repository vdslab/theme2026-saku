"""固定したレイヤー数でトーラス辺数を最小化する。"""

from dataclasses import dataclass
from time import perf_counter
from typing import TYPE_CHECKING, Any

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
    from .lib.solver import (
        create_gurobi_env as create_gurobi_env,
        optimize as optimize,
    )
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
) -> FixedLayerSolve:
    import gurobipy as gp
    from gurobipy import GRB
    from .lib.model import add_layer_variables_and_constraints
    from .lib.results import has_assignment, read_assignment

    env_factory: Any = create_gurobi_env
    optimize_fn: Any = optimize
    if env_factory is None or optimize_fn is None:
        raise ImportError("gurobipy is required when solver='gurobi'")
    with (
        env_factory() as env,
        gp.Model(name="Torus_Minimize_Torus_Edges", env=env) as model,
    ):
        y, t = add_layer_variables_and_constraints(
            model, nodes, edges, layer_count, spans
        )
        model.setObjective(gp.quicksum(t[u, v] for u, v in edges), GRB.MINIMIZE)
        optimize_fn(model)
        ranks, flags = read_assignment(model, nodes, edges, y, t, report_failure=False)
        solved = has_assignment(model)
        count = sum(flags.values()) if solved else None
        normalized = normalize_gurobi_status(int(model.Status), solved)
        return FixedLayerSolve(
            LayerAssignmentResult(
                ranks,
                flags,
                model.Runtime,
                model.Status,
                model.Runtime,
                normalized_status=normalized,
            ),
            count,
            model.Status,
            normalized_status=normalized,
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

    max_span = max(spans.values(), default=1)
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
) -> FixedLayerSolve:
    if layer_count < 1:
        raise ValueError("L must be a positive layer count")
    spans = dict.fromkeys(edges, 1) if minimum_spans is None else minimum_spans
    if solver == "gurobi":
        return _solve_fixed_layers_gurobi(nodes, edges, layer_count, spans)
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

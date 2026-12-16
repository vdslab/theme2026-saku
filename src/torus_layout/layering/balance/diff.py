"""スパン和の最小化。"""

from time import perf_counter
from typing import TYPE_CHECKING, Any

from ...models import (
    Edge,
    Flags,
    LayerAssignmentResult,
    Node,
    SolverBackend,
    SolverOptions,
    Weights,
)
from ..lib.cpsat_model import (
    add_cpsat_layer_variables_and_constraints,
    configure_cpsat_solver,
    is_valid_assignment,
    scale_weights_to_integers,
    set_cpsat_objective,
)
from ..lib.status import normalize_cpsat_status, normalize_gurobi_status

if TYPE_CHECKING:
    from ..lib.solver import (
        create_gurobi_env as create_gurobi_env,
        optimize as optimize,
    )
else:
    try:
        from ..lib.solver import create_gurobi_env, optimize
    except ImportError:  # pragma: no cover - gurobipy 未導入環境向け
        create_gurobi_env = None  # type: ignore[assignment]
        optimize = None  # type: ignore[assignment]


def _optimize_diff_gurobi(
    V: list[Node],
    A: list[Edge],
    torus_count: int,
    layer_count: int,
    w: Weights,
    lam: dict[Edge, int],
    *,
    initial_assignment: LayerAssignmentResult | None = None,
) -> LayerAssignmentResult:
    import gurobipy as gp
    from gurobipy import GRB
    from ..lib.model import add_layer_variables_and_constraints
    from ..lib.results import has_assignment, read_assignment

    env_factory: Any = create_gurobi_env
    optimize_fn: Any = optimize
    if env_factory is None or optimize_fn is None:
        raise ImportError("gurobipy is required when solver='gurobi'")
    with (
        env_factory() as env,
        gp.Model(name="Torus_Balance_Diff", env=env) as model,
    ):
        y, t = add_layer_variables_and_constraints(
            model,
            V,
            A,
            layer_count,
            lam,
            torus_count,
            continuous=False,
            initial_assignment=initial_assignment,
        )
        objective = gp.quicksum(
            w[u, v] * (y[v] - y[u] + layer_count * t[u, v]) for u, v in A
        )
        model.setObjective(objective, GRB.MINIMIZE)
        optimize_fn(model)
        ranks, flags = read_assignment(model, V, A, y, t)
        normalized = normalize_gurobi_status(int(model.Status), has_assignment(model))
        return LayerAssignmentResult(
            ranks,
            flags,
            model.Runtime,
            model.Status,
            model.Runtime,
            normalized_status=normalized,
        )


def _optimize_diff_cpsat(
    V: list[Node],
    A: list[Edge],
    torus_count: int,
    layer_count: int,
    w: Weights,
    lam: dict[Edge, int],
    *,
    initial_assignment: LayerAssignmentResult | None = None,
    solver_options: SolverOptions | None = None,
) -> LayerAssignmentResult:
    from ortools.sat.python import cp_model

    started = perf_counter()
    if not A:
        if torus_count != 0:
            elapsed = perf_counter() - started
            return LayerAssignmentResult(
                {},
                {},
                elapsed,
                int(cp_model.INFEASIBLE),
                elapsed,
                normalized_status="INFEASIBLE",
            )
        ranks = {node: 0 for node in V}
        elapsed = perf_counter() - started
        return LayerAssignmentResult(
            ranks,
            {},
            elapsed,
            int(cp_model.OPTIMAL),
            elapsed,
            normalized_status="OPTIMAL",
        )

    model = cp_model.CpModel()
    y, t = add_cpsat_layer_variables_and_constraints(
        model,
        V,
        A,
        layer_count,
        lam,
        torus_count=torus_count,
        initial_assignment=initial_assignment,
    )
    int_weights = scale_weights_to_integers(w, A)
    set_cpsat_objective(
        model,
        sum(int_weights[u, v] * (y[v] - y[u] + layer_count * t[u, v]) for u, v in A),
    )
    cp_solver = cp_model.CpSolver()
    configure_cpsat_solver(cp_solver, solver_options)
    raw_status = int(cp_solver.Solve(model))
    normalized = normalize_cpsat_status(raw_status)
    wall_time = float(cp_solver.WallTime())
    elapsed = perf_counter() - started

    if normalized in ("OPTIMAL", "FEASIBLE"):
        ranks = {node: int(cp_solver.Value(y[node])) for node in V}
        flags: Flags = {edge: bool(cp_solver.Value(t[edge])) for edge in A}
        return LayerAssignmentResult(
            ranks,
            flags,
            elapsed,
            raw_status,
            wall_time,
            normalized_status=normalized,
        )

    if normalized == "UNKNOWN" and is_valid_assignment(
        V,
        A,
        layer_count,
        lam,
        initial_assignment,
        exact_torus_count=torus_count,
    ):
        assert initial_assignment is not None
        return LayerAssignmentResult(
            dict(initial_assignment.node_to_layer),
            dict(initial_assignment.torus_flags),
            elapsed,
            raw_status,
            wall_time,
            normalized_status="FEASIBLE",
        )

    return LayerAssignmentResult(
        {},
        {},
        elapsed,
        raw_status,
        wall_time,
        normalized_status=normalized,
    )


def optimize_diff(
    V: list[Node],
    A: list[Edge],
    torus_count: int,
    layer_count: int,
    w: Weights,
    lam: dict[Edge, int],
    *,
    initial_assignment: LayerAssignmentResult | None = None,
    solver: SolverBackend = "gurobi",
    solver_options: SolverOptions | None = None,
) -> LayerAssignmentResult:
    if layer_count < 1:
        raise ValueError("layer_count must be positive")
    if solver == "gurobi":
        return _optimize_diff_gurobi(
            V,
            A,
            torus_count,
            layer_count,
            w,
            lam,
            initial_assignment=initial_assignment,
        )
    if solver == "cpsat":
        return _optimize_diff_cpsat(
            V,
            A,
            torus_count,
            layer_count,
            w,
            lam,
            initial_assignment=initial_assignment,
            solver_options=solver_options,
        )
    raise ValueError(f"Unknown solver backend: {solver!r}")

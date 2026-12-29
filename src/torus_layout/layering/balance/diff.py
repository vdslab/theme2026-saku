"""スパン和の最小化。"""

from __future__ import annotations

from dataclasses import replace
from time import perf_counter
from typing import TYPE_CHECKING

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
from ..lib.scc import ranks_fit
from ..lib.status import normalize_cpsat_status, normalize_gurobi_status

if TYPE_CHECKING:
    import gurobipy as gp

    from ..lib.solver import create_gurobi_env, optimize
else:
    try:
        from ..lib.solver import create_gurobi_env, optimize
    except ImportError:  # pragma: no cover - gurobipy 未導入環境向け
        create_gurobi_env = None  # type: ignore[assignment]
        optimize = None  # type: ignore[assignment]


def _span_coefficients(
    nodes: list[Node], edges: list[Edge], weights: Weights
) -> dict[Node, float]:
    coefficients = dict.fromkeys(nodes, 0.0)
    for u, v in edges:
        coefficients[u] -= weights[u, v]
        coefficients[v] += weights[u, v]
    return coefficients


def _solve_fixed_t_lp(
    V: list[Node],
    A: list[Edge],
    flags: Flags,
    layer_count: int,
    w: Weights,
    lam: dict[Edge, int],
    env: gp.Env,
) -> tuple[dict[Node, int] | None, float]:
    import gurobipy as gp
    from gurobipy import GRB

    from ..lib.results import INTEGER_TOLERANCE, has_assignment

    coeff = _span_coefficients(V, A, w)
    with gp.Model(name="Torus_Balance_Diff_WarmLP", env=env) as model:
        y = model.addVars(V, vtype=GRB.CONTINUOUS, lb=0, ub=layer_count - 1, name="y")
        for u, v in A:
            diff = y[u] - y[v] if flags[u, v] else y[v] - y[u]
            span = lam[u, v]
            model.addConstr(diff >= span)
            if span > 1:
                model.addConstr(diff <= layer_count - span)
        fixed_cost = layer_count * sum(w[edge] for edge in A if flags[edge])
        model.setObjective(
            gp.quicksum(coeff[v] * y[v] for v in V if coeff[v] != 0) + fixed_cost,
            GRB.MINIMIZE,
        )
        # Simplex yields a vertex of the integral difference-constraint polytope.
        model.Params.Method = 1
        model.Params.Threads = 1
        model.Params.Seed = 0
        model.Params.TimeLimit = 5.0
        model.optimize()
        runtime = float(model.Runtime)
        if not has_assignment(model):
            return None, runtime
        values = {v: y[v].X for v in V}
        ranks = {v: round(values[v]) for v in V}
        if any(abs(values[v] - ranks[v]) > INTEGER_TOLERANCE for v in V):
            return None, runtime
        if not ranks_fit(V, A, ranks, flags, lam, layer_count):
            return None, runtime
        return ranks, runtime


def _optimize_diff_gurobi(
    V: list[Node],
    A: list[Edge],
    torus_count: int,
    layer_count: int,
    w: Weights,
    lam: dict[Edge, int],
    *,
    initial_assignment: LayerAssignmentResult | None = None,
    fixed_zero_edges: frozenset[Edge] | None = None,
    scc_torus_counts: tuple[tuple[tuple[Edge, ...], int], ...] | None = None,
) -> LayerAssignmentResult:
    import gurobipy as gp
    from gurobipy import GRB

    from ..lib.model import (
        add_layer_variables_and_constraints,
        valid_warm_start,
    )
    from ..lib.results import INTEGER_TOLERANCE, has_assignment, read_assignment
    from ..lib.solver import acquire_gurobi_env, run_optimize

    env_factory = create_gurobi_env
    optimize_fn = optimize
    if env_factory is None or optimize_fn is None:
        raise ImportError("gurobipy is required when solver='gurobi'")
    coeff = _span_coefficients(V, A, w)
    with (
        acquire_gurobi_env(env_factory) as env,
        gp.Model(name="Torus_Balance_Diff", env=env) as model,
    ):
        aux_runtime = 0.0
        warm_assignment = initial_assignment
        if initial_assignment is not None and valid_warm_start(
            V,
            A,
            layer_count,
            lam,
            torus_count,
            initial_assignment,
            fixed_zero_edges=fixed_zero_edges,
            scc_torus_counts=scc_torus_counts,
        ):
            improved, aux_runtime = _solve_fixed_t_lp(
                V, A, initial_assignment.torus_flags, layer_count, w, lam, env
            )
            if improved is not None:
                gain = sum(
                    coeff[v] * (improved[v] - initial_assignment.node_to_layer[v])
                    for v in V
                )
                if gain <= 1e-7:
                    warm_assignment = replace(
                        initial_assignment, node_to_layer=improved
                    )
        y, t = add_layer_variables_and_constraints(
            model,
            V,
            A,
            layer_count,
            lam,
            torus_count,
            continuous=False,
            initial_assignment=warm_assignment,
            fixed_zero_edges=fixed_zero_edges,
            scc_torus_counts=scc_torus_counts,
        )
        objective = gp.quicksum(coeff[v] * y[v] for v in V if coeff[v] != 0)
        if A and all(w[edge] == w[A[0]] for edge in A):
            objective += layer_count * w[A[0]] * torus_count
        else:
            objective += layer_count * gp.quicksum(w[edge] * t[edge] for edge in t)
        model.setObjective(objective, GRB.MINIMIZE)
        run_optimize(optimize_fn, model)
        ranks, flags = read_assignment(
            model, V, A, y, t, fixed_zero_edges=fixed_zero_edges
        )
        solved = has_assignment(model)
        normalized = normalize_gurobi_status(int(model.Status), solved)
        if solved and (
            any(abs(y[v].X - ranks[v]) > INTEGER_TOLERANCE for v in V)
            or not ranks_fit(V, A, ranks, flags, lam, layer_count)
        ):
            restored, recovery_runtime = _solve_fixed_t_lp(
                V, A, flags, layer_count, w, lam, env
            )
            aux_runtime += recovery_runtime
            if restored is None:
                normalized = "FEASIBLE"
                if not ranks_fit(V, A, ranks, flags, lam, layer_count):
                    ranks, flags = read_assignment(
                        model,
                        V,
                        A,
                        y,
                        t,
                        fixed_zero_edges=fixed_zero_edges,
                        minimum_spans=lam,
                        layer_count=layer_count,
                        restore_integer=True,
                    )
                    if not ranks:
                        normalized = "UNKNOWN"
            else:
                ranks = restored
                recovered_cost = sum(
                    w[u, v] * (ranks[v] - ranks[u] + layer_count * flags[u, v])
                    for u, v in A
                )
                if recovered_cost > float(model.ObjVal) + 1e-5:
                    normalized = "FEASIBLE"
        total_runtime = float(model.Runtime) + aux_runtime
        return LayerAssignmentResult(
            ranks,
            flags,
            total_runtime,
            model.Status,
            total_runtime,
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
    fixed_zero_edges: frozenset[Edge] | None = None,
    scc_torus_counts: tuple[tuple[tuple[Edge, ...], int], ...] | None = None,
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
            fixed_zero_edges=fixed_zero_edges,
            scc_torus_counts=scc_torus_counts,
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

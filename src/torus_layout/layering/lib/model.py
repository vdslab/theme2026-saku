"""4手法と折返し辺数最小化で共有するBig-M制約。"""

from typing import Literal

import gurobipy as gp
from gurobipy import GRB

from ...models import Edge, LayerAssignmentResult, Node
from .fas_cuts import add_short_cycle_constraints
from .scc import ranks_fit


def _configure_big_m_tolerances(
    model: gp.Model, layer_count: int, *, strict: bool = False
) -> None:
    if strict:
        model.Params.IntFeasTol = 1e-9
        model.Params.FeasibilityTol = 1e-9
    elif layer_count >= 100:
        model.Params.IntFeasTol = max(1e-9, min(1e-5, 0.01 / layer_count))
        model.Params.FeasibilityTol = max(1e-9, min(1e-6, 0.01 / layer_count))


def valid_warm_start(
    nodes: list[Node],
    edges: list[Edge],
    layer_count: int,
    minimum_spans: dict[Edge, int],
    torus_count: int | None,
    initial_assignment: LayerAssignmentResult,
    *,
    max_torus_count: int | None = None,
    fixed_zero_edges: frozenset[Edge] | None = None,
    scc_torus_counts: tuple[tuple[tuple[Edge, ...], int], ...] | None = None,
    scc_bound_mode: Literal["eq", "ge"] = "eq",
) -> bool:
    ranks = initial_assignment.node_to_layer
    flags = initial_assignment.torus_flags
    if not ranks_fit(nodes, edges, ranks, flags, minimum_spans, layer_count):
        return False
    if fixed_zero_edges and any(
        flags[edge] for edge in edges if edge in fixed_zero_edges
    ):
        return False
    wrapped = {edge for edge in edges if flags[edge]}
    count = len(wrapped)
    if torus_count is not None and count != torus_count:
        return False
    if max_torus_count is not None and count > max_torus_count:
        return False
    for component, budget in scc_torus_counts or ():
        component_count = sum(edge in wrapped for edge in component)
        if component_count < budget or (
            scc_bound_mode == "eq" and component_count > budget
        ):
            return False
    return True


def apply_warm_start(
    nodes: list[Node],
    edges: list[Edge],
    layer_count: int,
    minimum_spans: dict[Edge, int],
    torus_count: int | None,
    y: gp.tupledict[Node, gp.Var],
    t: gp.tupledict[Edge, gp.Var],
    initial_assignment: LayerAssignmentResult | None,
    *,
    max_torus_count: int | None = None,
    fixed_zero_edges: frozenset[Edge] | None = None,
    scc_torus_counts: tuple[tuple[tuple[Edge, ...], int], ...] | None = None,
    scc_bound_mode: Literal["eq", "ge"] = "eq",
) -> None:
    """初期解が現在の制約と整合する場合のみGurobiのMIP Startを設定する。"""
    if initial_assignment is None or not valid_warm_start(
        nodes,
        edges,
        layer_count,
        minimum_spans,
        torus_count,
        initial_assignment,
        max_torus_count=max_torus_count,
        fixed_zero_edges=fixed_zero_edges,
        scc_torus_counts=scc_torus_counts,
        scc_bound_mode=scc_bound_mode,
    ):
        return
    for node in nodes:
        y[node].Start = float(initial_assignment.node_to_layer[node])
    for edge in t:
        t[edge].Start = float(initial_assignment.torus_flags[edge])


def add_layer_variables_and_constraints(
    model: gp.Model,
    nodes: list[Node],
    edges: list[Edge],
    layer_count: int,
    minimum_spans: dict[Edge, int],
    torus_count: int | None = None,
    *,
    continuous: bool = False,
    initial_assignment: LayerAssignmentResult | None = None,
    max_torus_count: int | None = None,
    fixed_zero_edges: frozenset[Edge] | None = None,
    scc_torus_counts: tuple[tuple[tuple[Edge, ...], int], ...] | None = None,
    scc_bound_mode: Literal["eq", "ge"] = "eq",
    use_indicators: bool = False,
    strict_tolerances: bool = False,
) -> tuple[gp.tupledict[Node, gp.Var], gp.tupledict[Edge, gp.Var]]:
    if any(minimum_spans[edge] < 1 for edge in edges):
        raise ValueError("Minimum edge spans must be at least 1")
    _configure_big_m_tolerances(model, layer_count, strict=strict_tolerances)
    fixed_zero_set = fixed_zero_edges or frozenset()
    fixed_zero = [edge for edge in edges if edge in fixed_zero_set]
    free_edges = [edge for edge in edges if edge not in fixed_zero_set]
    y = model.addVars(
        nodes,
        vtype=GRB.CONTINUOUS if continuous else GRB.INTEGER,
        lb=0,
        ub=layer_count - 1,
        name="y",
    )
    t = model.addVars(free_edges, vtype=GRB.BINARY, name="t")
    if torus_count is not None:
        model.addConstr(
            gp.quicksum(t.values()) == torus_count, name="fixed_torus_count"
        )
    for component, budget in scc_torus_counts or ():
        total = gp.quicksum(t[edge] for edge in component if edge in t)
        model.addConstr(total == budget if scc_bound_mode == "eq" else total >= budget)

    base_rows = int(torus_count is not None) + len(scc_torus_counts or ())
    for u, v in fixed_zero:
        span = minimum_spans[u, v]
        model.addConstr(y[v] - y[u] >= span)
        base_rows += 1
        if span > 1:
            model.addConstr(y[v] - y[u] <= layer_count - span)
            base_rows += 1
    for u, v in free_edges:
        span = minimum_spans[u, v]
        delta = y[v] - y[u]
        flag = t[u, v]
        base_rows += 2
        if use_indicators:
            model.addGenConstrIndicator(flag, False, delta, GRB.GREATER_EQUAL, span)
            model.addGenConstrIndicator(flag, True, -delta, GRB.GREATER_EQUAL, span)
            if span > 1:
                model.addGenConstrIndicator(
                    flag, False, delta, GRB.LESS_EQUAL, layer_count - span
                )
                model.addGenConstrIndicator(
                    flag, True, -delta, GRB.LESS_EQUAL, layer_count - span
                )
                base_rows += 2
        else:
            model.addConstr(
                -delta >= span - layer_count * (1 - flag), name=f"torus_def_b[{u},{v}]"
            )
            model.addConstr(
                delta >= span - layer_count * flag,
                name=f"normal_edge_constraint[{u},{v}]",
            )
    if free_edges:
        add_short_cycle_constraints(
            model, free_edges, t, base_rows=base_rows, bound_wrapped_cycles=True
        )
    apply_warm_start(
        nodes,
        edges,
        layer_count,
        minimum_spans,
        torus_count,
        y,
        t,
        initial_assignment,
        max_torus_count=max_torus_count,
        fixed_zero_edges=fixed_zero_edges,
        scc_torus_counts=scc_torus_counts,
        scc_bound_mode=scc_bound_mode,
    )
    return y, t

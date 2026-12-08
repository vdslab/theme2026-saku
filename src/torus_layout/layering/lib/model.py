"""4手法と折返し辺数最小化で共有するBig-M制約。"""

import gurobipy as gp
from gurobipy import GRB
from ...models import Edge, LayerAssignmentResult, Node


def apply_warm_start(
    nodes: list[Node],
    edges: list[Edge],
    layer_count: int,
    minimum_spans: dict[Edge, int],
    torus_count: int | None,
    y: gp.tupledict[Node, gp.Var],
    t: gp.tupledict[Edge, gp.Var],
    initial_assignment: LayerAssignmentResult | None,
) -> None:
    """初期解が現在の制約と整合する場合のみGurobiのMIP Startを設定する。"""
    if initial_assignment is None:
        return
    ranks = initial_assignment.node_to_layer
    flags = initial_assignment.torus_flags
    if not all(node in ranks and 0 <= ranks[node] <= layer_count - 1 for node in nodes):
        return
    if not all(edge in flags for edge in edges):
        return
    if (
        torus_count is not None
        and sum(1 for edge in edges if flags[edge]) != torus_count
    ):
        return
    for u, v in edges:
        t_val = 1 if flags[u, v] else 0
        if ranks[v] - ranks[u] + layer_count * t_val < minimum_spans[u, v]:
            return
        if ranks[u] - ranks[v] > layer_count * t_val:
            return
    for node in nodes:
        y[node].Start = float(ranks[node])
    for edge in edges:
        t[edge].Start = 1.0 if flags[edge] else 0.0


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
) -> tuple[gp.tupledict[Node, gp.Var], gp.tupledict[Edge, gp.Var]]:
    maximum = layer_count - 1
    y = model.addVars(
        nodes,
        vtype=GRB.CONTINUOUS if continuous else GRB.INTEGER,
        lb=0,
        ub=maximum,
        name="y",
    )
    t = model.addVars(edges, vtype=GRB.BINARY, name="t")
    if torus_count is not None:
        model.addConstr(
            gp.quicksum(t[u, v] for u, v in edges) == torus_count,
            name="fixed_torus_count",
        )
    model.addConstrs((y[v] <= maximum for v in nodes), name="max_layer")
    model.addConstrs(
        (y[u] - y[v] <= layer_count * t[u, v] for u, v in edges), name="torus_def_a"
    )
    model.addConstrs(
        (
            y[u] - y[v] >= minimum_spans[u, v] - layer_count * (1 - t[u, v])
            for u, v in edges
        ),
        name="torus_def_b",
    )
    model.addConstrs(
        (y[v] - y[u] >= minimum_spans[u, v] - layer_count * t[u, v] for u, v in edges),
        name="normal_edge_constraint",
    )
    apply_warm_start(
        nodes, edges, layer_count, minimum_spans, torus_count, y, t, initial_assignment
    )
    return y, t

"""二乗スパン最小化。"""

import gurobipy as gp
from gurobipy import GRB

from ...models import Edge, LayerAssignmentResult, Node, Weights
from ..lib.model import add_layer_variables_and_constraints
from ..lib.results import read_assignment
from ..lib.solver import create_gurobi_env, optimize


def optimize_diff_square(
    V: list[Node],
    A: list[Edge],
    torus_count: int,
    layer_count: int,
    w: Weights,
    lam: dict[Edge, int],
    *,
    initial_assignment: LayerAssignmentResult | None = None,
) -> LayerAssignmentResult:
    if layer_count < 1:
        raise ValueError("layer_count must be positive")
    with (
        create_gurobi_env() as env,
        gp.Model(name="Torus_Balance_DiffSquare", env=env) as model,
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
            w[u, v]
            * (y[v] - y[u] + layer_count * t[u, v])
            * (y[v] - y[u] + layer_count * t[u, v])
            for u, v in A
        )
        model.setObjective(objective, GRB.MINIMIZE)
        optimize(model)
        ranks, flags = read_assignment(model, V, A, y, t)
        return LayerAssignmentResult(
            ranks, flags, model.Runtime, model.Status, model.Runtime
        )

"""OR-Tools CP-SAT によるトーラス階層割当の変数・制約・ヒント構築。"""

from fractions import Fraction
import math
from typing import Any

from ortools.sat.python import cp_model

from ...models import Edge, LayerAssignmentResult, Node, SolverOptions, Weights


def is_valid_assignment(
    nodes: list[Node],
    edges: list[Edge],
    layer_count: int,
    minimum_spans: dict[Edge, int],
    assignment: LayerAssignmentResult | None,
    *,
    exact_torus_count: int | None = None,
    max_torus_count: int | None = None,
) -> bool:
    """割当結果が現在の層数・最小スパン・折返し辺数制約を満たすか検証する。"""
    if assignment is None:
        return False
    ranks = assignment.node_to_layer
    flags = assignment.torus_flags
    if not all(node in ranks and 0 <= ranks[node] <= layer_count - 1 for node in nodes):
        return False
    if not all(edge in flags for edge in edges):
        return False
    used_torus = sum(1 for edge in edges if flags[edge])
    if exact_torus_count is not None and used_torus != exact_torus_count:
        return False
    if max_torus_count is not None and used_torus > max_torus_count:
        return False
    for u, v in edges:
        lam = minimum_spans[u, v]
        if flags[u, v]:
            diff = ranks[u] - ranks[v]
        else:
            diff = ranks[v] - ranks[u]
        if diff < lam or diff > layer_count - lam:
            return False
    return True


def compress_layers_unit_span(
    nodes: list[Node],
    ranks: dict[Node, int],
) -> tuple[int, dict[Node, int]]:
    """lam=1 の実行可能解で使用済み層を 0..k-1 へ詰め直し、層数を最小化する。"""
    if not nodes:
        return 1, {}
    used = sorted({ranks[node] for node in nodes})
    mapping = {layer: index for index, layer in enumerate(used)}
    compressed = {node: mapping[ranks[node]] for node in nodes}
    return max(1, len(used)), compressed


def add_cpsat_layer_variables_and_constraints(
    model: cp_model.CpModel,
    nodes: list[Node],
    edges: list[Edge],
    layer_count: int,
    minimum_spans: dict[Edge, int],
    *,
    torus_count: int | None = None,
    max_torus_count: int | None = None,
    initial_assignment: LayerAssignmentResult | None = None,
) -> tuple[dict[Node, cp_model.IntVar], dict[Edge, cp_model.IntVar]]:
    """Gurobi Big-M 制約と数学的に等価な OnlyEnforceIf 制約を CP-SAT モデルへ追加する。"""
    maximum = layer_count - 1
    raw_model: Any = model
    y: dict[Node, cp_model.IntVar] = {
        node: raw_model.NewIntVar(0, maximum, f"y_{index}")
        for index, node in enumerate(nodes)
    }
    t: dict[Edge, cp_model.IntVar] = {
        edge: raw_model.NewBoolVar(f"t_{index}") for index, edge in enumerate(edges)
    }

    if torus_count is not None:
        raw_model.Add(sum(t.values()) == torus_count)
    if max_torus_count is not None:
        raw_model.Add(sum(t.values()) <= max_torus_count)

    for u, v in edges:
        lam = minimum_spans[u, v]
        flag = t[u, v]
        raw_model.Add(y[v] - y[u] >= lam).OnlyEnforceIf(flag.Not())
        raw_model.Add(y[u] - y[v] >= lam).OnlyEnforceIf(flag)
        # lam == 1 のときは変数ドメイン [0, L-1] により y[v]-y[u] <= L-1 が自動成立する。
        if lam > 1:
            raw_model.Add(y[v] - y[u] <= layer_count - lam).OnlyEnforceIf(flag.Not())
            raw_model.Add(y[u] - y[v] <= layer_count - lam).OnlyEnforceIf(flag)

    if is_valid_assignment(
        nodes,
        edges,
        layer_count,
        minimum_spans,
        initial_assignment,
        exact_torus_count=torus_count,
        max_torus_count=max_torus_count,
    ):
        assert initial_assignment is not None
        for node in nodes:
            raw_model.AddHint(y[node], initial_assignment.node_to_layer[node])
        for edge in edges:
            raw_model.AddHint(t[edge], 1 if initial_assignment.torus_flags[edge] else 0)

    return y, t


def configure_cpsat_solver(
    solver: cp_model.CpSolver,
    options: SolverOptions | None,
    *,
    time_limit_override: float | None = None,
) -> None:
    """CP-SAT ソルバーの制限時間とワーカー数を設定する。"""
    limit = (
        time_limit_override
        if time_limit_override is not None
        else (options.max_time_in_seconds if options is not None else None)
    )
    if limit is not None:
        if not math.isfinite(limit) or limit <= 0:
            raise ValueError("max_time_in_seconds must be a positive finite number")
        solver.parameters.max_time_in_seconds = float(limit)
    if options is not None and options.num_search_workers is not None:
        if options.num_search_workers < 1:
            raise ValueError("num_search_workers must be >= 1")
        solver.parameters.num_search_workers = int(options.num_search_workers)


def set_cpsat_objective(model: cp_model.CpModel, expr: Any) -> None:
    """CP-SAT モデルに最小化目的を設定する。"""
    cast_model: Any = model
    cast_model.Minimize(expr)


def scale_weights_to_integers(weights: Weights, edges: list[Edge]) -> dict[Edge, int]:
    """浮動小数点重みを有理数近似の最小公倍数で厳密な整数比へスケーリングする。"""
    fractions: dict[Edge, Fraction] = {}
    lcm = 1
    for edge in edges:
        raw = weights[edge]
        if not math.isfinite(raw):
            raise ValueError(f"weight must be finite for edge {edge!r}: {raw!r}")
        frac = Fraction(raw).limit_denominator(10**6)
        fractions[edge] = frac
        lcm = math.lcm(lcm, frac.denominator)
    return {edge: int(fractions[edge] * lcm) for edge in edges}

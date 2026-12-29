"""取得可能なソルバー解を読み、元と同じ規則で丸める。"""

import gurobipy as gp
from gurobipy import GRB

from ...models import Edge, Flags, Node
from .scc import ranks_fit, reconstruct_integer_layers

INTEGER_TOLERANCE = 1e-6


def has_assignment(model: gp.Model) -> bool:
    return (
        model.Status
        in (GRB.OPTIMAL, GRB.TIME_LIMIT, GRB.SUBOPTIMAL, GRB.USER_OBJ_LIMIT)
        and model.SolCount > 0
    )


def _is_valid_integer_assignment(
    nodes: list[Node],
    edges: list[Edge],
    ranks: dict[Node, int],
    flags: Flags,
    minimum_spans: dict[Edge, int],
    layer_count: int,
) -> bool:
    return all(isinstance(ranks.get(node), int) for node in nodes) and ranks_fit(
        nodes, edges, ranks, flags, minimum_spans, layer_count
    )


def read_assignment(
    model: gp.Model,
    nodes: list[Node],
    edges: list[Edge],
    y: gp.tupledict[Node, gp.Var],
    t: gp.tupledict[Edge, gp.Var],
    *,
    report_failure: bool = True,
    fixed_zero_edges: frozenset[Edge] | None = None,
    minimum_spans: dict[Edge, int] | None = None,
    layer_count: int | None = None,
    restore_integer: bool = False,
) -> tuple[dict[Node, int], Flags]:
    ranks: dict[Node, int] = {}
    flags: Flags = {}
    if has_assignment(model):
        values = {node: y[node].X for node in nodes}
        ranks = {node: round(value) for node, value in values.items()}
        fixed_zero_set = fixed_zero_edges or frozenset()
        flags = {edge: edge not in fixed_zero_set and t[edge].X > 0.5 for edge in edges}
        if (
            restore_integer
            and minimum_spans is not None
            and layer_count is not None
            and (
                any(value != ranks[node] for node, value in values.items())
                or not _is_valid_integer_assignment(
                    nodes, edges, ranks, flags, minimum_spans, layer_count
                )
            )
        ):
            restored = reconstruct_integer_layers(
                nodes, edges, flags, minimum_spans, layer_count
            )
            if restored is None or not _is_valid_integer_assignment(
                nodes, edges, restored[0], flags, minimum_spans, layer_count
            ):
                return {}, {}
            ranks, _ = restored
    elif report_failure:
        reason = {
            GRB.INFEASIBLE: "実行不能",
            GRB.TIME_LIMIT: "時間切れ（実行可能解なし）",
        }.get(model.Status, "実行可能解なし")
        print(f"最適化失敗: {reason} (status={model.Status})")
    return ranks, flags

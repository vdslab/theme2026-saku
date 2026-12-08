"""既存の4手法を、同じデータ契約で選択する。"""

from .. import constants

from typing import Protocol
from ..models import (
    Node,
    Graph,
    Edge,
    Weights,
    BalanceMethod,
    LayerAssignmentResult,
    LayerSearchResult,
)
from .balance.diff import optimize_diff
from .balance.diff_square import optimize_diff_square
from .balance.qp import optimize_qp
from .balance.barycenter import optimize_barycenter
from .search import find_minimum_configuration


class BalanceFunction(Protocol):
    def __call__(
        self,
        V: list[Node],
        A: list[Edge],
        torus_count: int,
        layer_count: int,
        w: Weights,
        lam: dict[Edge, int],
        *,
        initial_assignment: LayerAssignmentResult | None = None,
    ) -> LayerAssignmentResult: ...


_METHODS: dict[str, BalanceFunction] = {
    "diff": optimize_diff,
    "diff_square": optimize_diff_square,
    "qp": optimize_qp,
    "barycenter": optimize_barycenter,
}


def balance_layers(
    graph: Graph,
    torus_count: int,
    layer_count: int,
    method: BalanceMethod = constants.DEFAULT_BALANCE_METHOD,
    *,
    w: Weights | None = None,
    lam: dict[Edge, int] | None = None,
    initial_assignment: LayerAssignmentResult | None = None,
) -> LayerAssignmentResult:
    edges = list(set(graph.edges))
    weights: Weights = {edge: 1 for edge in edges} if w is None else w
    spans: dict[Edge, int] = {edge: 1 for edge in edges} if lam is None else lam
    if method not in _METHODS:
        raise ValueError(f"Unknown func_type: {method}")
    return _METHODS[method](
        list(graph.nodes),
        edges,
        torus_count,
        layer_count,
        weights,
        spans,
        initial_assignment=initial_assignment,
    )


def balance_diff(
    graph: Graph,
    torus_count: int,
    layer_count: int,
    w: Weights | None = None,
    lam: dict[Edge, int] | None = None,
) -> LayerAssignmentResult:
    return balance_layers(graph, torus_count, layer_count, "diff", w=w, lam=lam)


def assign_layers(
    graph: Graph,
    method: BalanceMethod = constants.DEFAULT_BALANCE_METHOD,
    *,
    w: Weights | None = None,
    lam: dict[Edge, int] | None = None,
) -> tuple[LayerSearchResult, LayerAssignmentResult] | None:
    search = find_minimum_configuration(graph, w, lam)
    if search.layer_count is None or search.torus_count is None:
        return None
    assignment = balance_layers(
        graph,
        search.torus_count,
        search.layer_count,
        method,
        w=w,
        lam=lam,
        initial_assignment=search.initial_assignment,
    )
    if not assignment.node_to_layer:
        return None
    return search, assignment

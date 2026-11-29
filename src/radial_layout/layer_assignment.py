"""Assign DAG vertices to concentric radial levels."""

from graphlib import CycleError, TopologicalSorter
from heapq import heapify, heappop, heappush
from typing import Hashable, Iterable, TypeAlias

import networkx as nx

Node: TypeAlias = Hashable
Edge: TypeAlias = tuple[Node, Node]
LAYERING_METHODS = ("longest-path", "coffman-graham")
DEFAULT_LAYER_WIDTH = 2


def assign_layers(
    nodes: Iterable[Node],
    edges: Iterable[Edge],
    *,
    method: str = "longest-path",
    width: int = DEFAULT_LAYER_WIDTH,
) -> dict[Node, int]:
    """Apply either of the radial layering methods from Bachmaier §III."""
    if method not in LAYERING_METHODS:
        raise ValueError(f"unknown radial layering method: {method!r}")

    successors = {node: [] for node in nodes}
    for source, target in edges:
        if source not in successors or target not in successors:
            raise ValueError("every edge endpoint must occur in nodes")
        successors[source].append(target)
    try:
        # A vertex can be placed as soon as its successors have been placed.
        outside_in = tuple(TopologicalSorter(successors).static_order())
    except CycleError as exc:
        raise ValueError("layer assignment requires an acyclic graph") from exc
    if method == "coffman-graham":
        if not isinstance(width, int) or width < 1:
            raise ValueError("Coffman–Graham width must be a positive integer")
        return _coffman_graham(successors, width)

    distance_to_sink: dict[Node, int] = {}
    for node in outside_in:
        distance_to_sink[node] = max(
            (distance_to_sink[target] + 1 for target in successors[node]), default=0,
        )
    outermost = max(distance_to_sink.values(), default=0)
    return {node: outermost - distance for node, distance in distance_to_sink.items()}


def _coffman_graham(successors: dict[Node, list[Node]], width: int) -> dict[Node, int]:
    nodes = tuple(successors)
    index = {node: i for i, node in enumerate(nodes)}
    graph = nx.DiGraph()
    graph.add_nodes_from(range(len(nodes)))
    graph.add_edges_from((index[u], index[v]) for u, targets in successors.items() for v in targets)
    reduced = nx.transitive_reduction(graph)

    # Insert each vertex in the queue once all its successors are numbered.
    # The input index makes otherwise equal priority keys deterministic.
    remaining = dict(reduced.out_degree())
    ready = [((), i) for i in reduced if not remaining[i]]
    heapify(ready)
    numbers: dict[int, int] = {}
    while ready:
        _, vertex = heappop(ready)
        numbers[vertex] = len(numbers)
        for predecessor in reduced.predecessors(vertex):
            remaining[predecessor] -= 1
            if remaining[predecessor] == 0:
                key = tuple(sorted((numbers[v] for v in reduced[predecessor]), reverse=True))
                heappush(ready, (key, predecessor))

    ranks: dict[int, int] = {}
    rank = count = 0
    for vertex in reversed(numbers):
        if count == width * (rank + 1) or any(ranks[p] == rank for p in reduced.predecessors(vertex)):
            rank += 1
            count = 0
        ranks[vertex] = rank
        count += 1
    return {nodes[vertex]: rank for vertex, rank in ranks.items()}


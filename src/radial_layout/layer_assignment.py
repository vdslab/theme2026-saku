"""Assign DAG vertices to concentric radial levels."""

from graphlib import CycleError, TopologicalSorter
from typing import Hashable, Iterable, TypeAlias

Node: TypeAlias = Hashable
Edge: TypeAlias = tuple[Node, Node]


def assign_layers(nodes: Iterable[Node], edges: Iterable[Edge]) -> dict[Node, int]:
    """Place sinks on the outer ring and pull their predecessors inward.

    This is the radial variant of longest-path layering: all sinks share the
    outermost level, while every edge still points strictly outwards.
    """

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
    distance_to_sink: dict[Node, int] = {}
    for node in outside_in:
        distance_to_sink[node] = max(
            (distance_to_sink[target] + 1 for target in successors[node]), default=0,
        )
    outermost = max(distance_to_sink.values(), default=0)
    return {node: outermost - distance for node, distance in distance_to_sink.items()}


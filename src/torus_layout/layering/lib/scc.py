"""Strongly connected components and exact ranks for fixed wrap flags."""

from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass

from ...models import Edge, Flags, Node


@dataclass(frozen=True)
class SCCDecomposition:
    components: tuple[tuple[Node, ...], ...]
    intra_edges: tuple[tuple[Edge, ...], ...]
    inter_edges: frozenset[Edge]


def decompose_scc(nodes: list[Node], edges: list[Edge]) -> SCCDecomposition:
    adjacency: dict[Node, list[Node]] = {node: [] for node in nodes}
    for u, v in edges:
        adjacency[u].append(v)

    indices: dict[Node, int] = {}
    low: dict[Node, int] = {}
    active: set[Node] = set()
    stack: list[Node] = []
    component_of: dict[Node, int] = {}
    component_count = 0

    def enter(node: Node) -> tuple[Node, Iterator[Node]]:
        indices[node] = low[node] = len(indices)
        active.add(node)
        stack.append(node)
        return node, iter(adjacency[node])

    for root in nodes:
        if root in indices:
            continue
        dfs = [enter(root)]
        while dfs:
            u, neighbors = dfs[-1]
            v = next(neighbors, None)
            if v is not None:
                if v not in indices:
                    dfs.append(enter(v))
                elif v in active:
                    low[u] = min(low[u], indices[v])
                continue

            dfs.pop()
            if dfs:
                parent = dfs[-1][0]
                low[parent] = min(low[parent], low[u])
            if low[u] == indices[u]:
                while True:
                    member = stack.pop()
                    active.remove(member)
                    component_of[member] = component_count
                    if member == u:
                        break
                component_count += 1

    # Group in input order, independently of the DFS finishing order.
    components: dict[int, list[Node]] = {}
    for node in nodes:
        components.setdefault(component_of[node], []).append(node)
    intra: dict[int, list[Edge]] = {component: [] for component in components}
    inter: set[Edge] = set()
    for u, v in edges:
        component = component_of[u]
        if component == component_of[v]:
            intra[component].append((u, v))
        else:
            inter.add((u, v))
    return SCCDecomposition(
        tuple(tuple(group) for group in components.values()),
        tuple(tuple(group) for group in intra.values()),
        frozenset(inter),
    )


def topological_order(nodes: list[Node], edges: list[Edge]) -> list[Node] | None:
    adjacency: dict[Node, list[Node]] = {node: [] for node in nodes}
    indegree = dict.fromkeys(nodes, 0)
    for u, v in edges:
        adjacency[u].append(v)
        indegree[v] += 1
    queue = deque(node for node in nodes if indegree[node] == 0)
    order: list[Node] = []
    while queue:
        u = queue.popleft()
        order.append(u)
        for v in adjacency[u]:
            indegree[v] -= 1
            if indegree[v] == 0:
                queue.append(v)
    return order if len(order) == len(nodes) else None


def ranks_fit(
    nodes: list[Node],
    edges: list[Edge],
    ranks: dict[Node, int],
    flags: Flags,
    minimum_spans: dict[Edge, int],
    layer_count: int,
) -> bool:
    if not all(node in ranks and 0 <= ranks[node] < layer_count for node in nodes):
        return False
    for u, v in edges:
        if (u, v) not in flags:
            return False
        diff = ranks[u] - ranks[v] if flags[u, v] else ranks[v] - ranks[u]
        span = minimum_spans[u, v]
        if not span <= diff <= layer_count - span:
            return False
    return True


def reconstruct_integer_layers(
    nodes: list[Node],
    edges: list[Edge],
    flags: Flags,
    minimum_spans: dict[Edge, int],
    layer_count: int,
) -> tuple[dict[Node, int], int] | None:
    oriented = [(v, u) if flags[u, v] else (u, v) for u, v in edges]
    if max(minimum_spans.values(), default=1) == 1:
        order = topological_order(nodes, oriented)
        if order is None:
            return None
        successors: dict[Node, list[Node]] = {node: [] for node in nodes}
        for u, v in oriented:
            successors[u].append(v)
        ranks = dict.fromkeys(nodes, 0)
        for u in order:
            for v in successors[u]:
                ranks[v] = max(ranks[v], ranks[u] + 1)
        used = max(ranks.values(), default=-1) + 1
        return (ranks, used) if used <= layer_count else None

    # Each arc (u, v, w) encodes y[v] <= y[u] + w.
    index = {node: i for i, node in enumerate(nodes)}
    source = len(nodes)
    maximum = layer_count - 1
    arcs: list[tuple[int, int, int]] = []
    for edge, (u, v) in zip(edges, oriented):
        span = minimum_spans[edge]
        arcs.extend(
            ((index[v], index[u], -span), (index[u], index[v], layer_count - span))
        )
    for i in range(source):
        arcs.extend(((source, i, maximum), (i, source, 0)))

    distances = [0] * (source + 1)
    for _ in distances:
        changed = False
        for u, v, weight in arcs:
            candidate = distances[u] + weight
            if candidate < distances[v]:
                distances[v] = candidate
                changed = True
        if not changed:
            break
    else:
        return None  # A relaxation on the last pass implies a negative cycle.

    minimum = min(distances[:source], default=0)
    ranks = {node: distances[i] - minimum for node, i in index.items()}
    if not ranks_fit(nodes, edges, ranks, flags, minimum_spans, layer_count):
        return None
    return ranks, max(ranks.values(), default=-1) + 1


def canonicalize_fas_flags(
    nodes: list[Node], edges: list[Edge], flags: Flags
) -> tuple[Flags, dict[Node, int], int] | None:
    order = topological_order(nodes, [edge for edge in edges if not flags[edge]])
    if order is None:
        return None
    position = {node: i for i, node in enumerate(order)}
    canonical = {(u, v): position[u] > position[v] for u, v in edges}
    result = reconstruct_integer_layers(
        nodes, edges, canonical, dict.fromkeys(edges, 1), max(1, len(nodes))
    )
    if result is None:
        return None
    ranks, used = result
    return canonical, ranks, used

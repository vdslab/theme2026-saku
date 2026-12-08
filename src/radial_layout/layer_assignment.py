"""Assign DAG vertices to concentric radial levels."""

from collections import Counter, defaultdict
from graphlib import CycleError, TopologicalSorter
from heapq import heapify, heappop, heappush
from typing import Hashable, Iterable, TypeAlias

import networkx as nx

Node: TypeAlias = Hashable
Edge: TypeAlias = tuple[Node, Node]
LAYERING_METHODS = ("network-simplex", "longest-path", "coffman-graham")
DEFAULT_LAYER_WIDTH = 2


def assign_layers(
    nodes: Iterable[Node],
    edges: Iterable[Edge],
    *,
    method: str = "network-simplex",
    width: int = DEFAULT_LAYER_WIDTH,
) -> dict[Node, int]:
    """Assign DAG vertices to concentric radial levels.

    Defaults to Gansner et al. (1993) Network Simplex (minimum total edge length
    / dummy count) with zero-cost radial density balancing, as Bachmaier §III
    allows any horizontal leveling method. Also supports Bachmaier §III's
    longest-path and radial Coffman–Graham methods.
    """
    if method not in LAYERING_METHODS:
        raise ValueError(f"unknown radial layering method: {method!r}")

    node_list = tuple(dict.fromkeys(nodes))
    successors = {node: [] for node in node_list}
    edge_list: list[Edge] = []
    for source, target in edges:
        if source not in successors or target not in successors:
            raise ValueError("every edge endpoint must occur in nodes")
        successors[source].append(target)
        edge_list.append((source, target))
    try:
        # A vertex can be placed as soon as its successors have been placed.
        outside_in = tuple(TopologicalSorter(successors).static_order())
    except CycleError as exc:
        raise ValueError("layer assignment requires an acyclic graph") from exc
    if method == "coffman-graham":
        if not isinstance(width, int) or width < 1:
            raise ValueError("Coffman–Graham width must be a positive integer")
        return _coffman_graham(successors, width)
    if method == "network-simplex":
        return _network_simplex(node_list, edge_list)

    distance_to_sink: dict[Node, int] = {}
    for node in outside_in:
        distance_to_sink[node] = max(
            (distance_to_sink[target] + 1 for target in successors[node]),
            default=0,
        )
    outermost = max(distance_to_sink.values(), default=0)
    return {node: outermost - distance for node, distance in distance_to_sink.items()}


def _network_simplex(nodes: tuple[Node, ...], edges: list[Edge]) -> dict[Node, int]:
    """Minimize total edge span via Network Simplex (Gansner et al. 1993)."""
    if not nodes:
        return {}

    undirected: dict[Node, list[Node]] = {node: [] for node in nodes}
    for u, v in edges:
        undirected[u].append(v)
        undirected[v].append(u)

    visited: set[Node] = set()
    components: list[list[Node]] = []
    for start in nodes:
        if start in visited:
            continue
        comp: list[Node] = [start]
        visited.add(start)
        head = 0
        while head < len(comp):
            cur = comp[head]
            head += 1
            for nxt in undirected[cur]:
                if nxt not in visited:
                    visited.add(nxt)
                    comp.append(nxt)
        node_index = {node: i for i, node in enumerate(nodes)}
        comp.sort(key=node_index.__getitem__)
        components.append(comp)

    ranks: dict[Node, int] = {}
    comp_ranks_list: list[tuple[list[Node], dict[Node, int]]] = []
    for comp in components:
        comp_set = set(comp)
        comp_edges = [edge for edge in edges if edge[0] in comp_set]
        if not comp_edges:
            comp_ranks = {node: 0 for node in comp}
        else:
            comp_ranks = _network_simplex_component(comp, comp_edges)
        comp_ranks_list.append((comp, comp_ranks))
        ranks.update(comp_ranks)

    if len(comp_ranks_list) > 1 and ranks:
        outermost = max(ranks.values())
        for comp, comp_ranks in comp_ranks_list:
            shift = outermost - max(comp_ranks.values())
            if shift:
                for node in comp:
                    ranks[node] += shift

    min_rank = min(ranks.values(), default=0)
    if min_rank:
        ranks = {node: r - min_rank for node, r in ranks.items()}
    return ranks


def _network_simplex_component(nodes: list[Node], edges: list[Edge]) -> dict[Node, int]:
    """Run Network Simplex on a single weakly connected DAG component."""
    weights: Counter[Edge] = Counter(edges)
    unique_edges = list(weights.keys())
    preds: dict[Node, list[Node]] = {node: [] for node in nodes}
    succs: dict[Node, list[Node]] = {node: [] for node in nodes}
    in_weight: dict[Node, int] = dict.fromkeys(nodes, 0)
    out_weight: dict[Node, int] = dict.fromkeys(nodes, 0)
    for (u, v), w in weights.items():
        succs[u].append(v)
        preds[v].append(u)
        out_weight[u] += w
        in_weight[v] += w

    # Initial feasible ranking via topological forward pass.
    indegree = {node: len(preds[node]) for node in nodes}
    queue = [node for node in nodes if indegree[node] == 0]
    rank: dict[Node, int] = {}
    q_idx = 0
    while q_idx < len(queue):
        u = queue[q_idx]
        q_idx += 1
        rank[u] = max((rank[p] + 1 for p in preds[u]), default=0)
        for v in succs[u]:
            indegree[v] -= 1
            if indegree[v] == 0:
                queue.append(v)

    # Build a tight feasible spanning tree from the feasible ranking.
    tree_edges: list[Edge] = []
    tree_set: set[Edge] = set()
    in_tree: set[Node] = {nodes[0]}
    while len(in_tree) < len(nodes):
        added = True
        while added:
            added = False
            for edge in unique_edges:
                u, v = edge
                if (u in in_tree) != (v in in_tree) and rank[v] - rank[u] == 1:
                    tree_edges.append(edge)
                    tree_set.add(edge)
                    in_tree.add(u)
                    in_tree.add(v)
                    added = True
        if len(in_tree) == len(nodes):
            break
        best_slack: int | None = None
        best_edge: Edge | None = None
        best_dir = 0
        for edge in unique_edges:
            u, v = edge
            if u in in_tree and v not in in_tree:
                slack = (rank[v] - rank[u]) - 1
                if best_slack is None or slack < best_slack:
                    best_slack, best_edge, best_dir = slack, edge, -1
            elif v in in_tree and u not in in_tree:
                slack = (rank[v] - rank[u]) - 1
                if best_slack is None or slack < best_slack:
                    best_slack, best_edge, best_dir = slack, edge, 1
        assert best_edge is not None and best_slack is not None
        delta = best_slack * (-best_dir)
        if delta:
            for node in in_tree:
                rank[node] += delta
        tree_edges.append(best_edge)
        tree_set.add(best_edge)
        in_tree.add(best_edge[0])
        in_tree.add(best_edge[1])

    max_pivots = max(100, 10 * len(nodes) * len(unique_edges))
    seen_zero_trees: set[frozenset[Edge]] = set()
    for _ in range(max_pivots):
        adj: dict[Node, list[tuple[Node, Edge]]] = {node: [] for node in nodes}
        for edge in tree_edges:
            u, v = edge
            adj[u].append((v, edge))
            adj[v].append((u, edge))

        best_cut_val = 0
        leave: Edge | None = None
        leave_tail: set[Node] = set()
        for te in tree_edges:
            tu = te[0]
            tail = {tu}
            bfs = [tu]
            idx = 0
            while idx < len(bfs):
                cur = bfs[idx]
                idx += 1
                for nxt, e in adj[cur]:
                    if e != te and nxt not in tail:
                        tail.add(nxt)
                        bfs.append(nxt)
            val = 0
            for (a, b), w in weights.items():
                a_in = a in tail
                b_in = b in tail
                if a_in and not b_in:
                    val += w
                elif not a_in and b_in:
                    val -= w
            if val < best_cut_val:
                best_cut_val = val
                leave = te
                leave_tail = tail

        if leave is None:
            break

        enter: Edge | None = None
        min_slack: int | None = None
        for edge in unique_edges:
            a, b = edge
            if a not in leave_tail and b in leave_tail:
                slack = (rank[b] - rank[a]) - 1
                if min_slack is None or slack < min_slack:
                    min_slack = slack
                    enter = edge
        if enter is None or min_slack is None:
            break

        if min_slack == 0:
            next_tree = frozenset(tree_set - {leave} | {enter})
            if next_tree in seen_zero_trees:
                break
            seen_zero_trees.add(next_tree)
        else:
            seen_zero_trees.clear()

        tree_edges.remove(leave)
        tree_set.remove(leave)
        tree_edges.append(enter)
        tree_set.add(enter)
        if min_slack:
            for node in leave_tail:
                rank[node] -= min_slack

    min_r = min(rank.values())
    if min_r:
        rank = {node: r - min_r for node, r in rank.items()}

    # Zero-cost radial density balancing for vertices with balanced incident weights.
    counts = Counter(rank.values())
    for _ in range(3):
        moved = False
        for node in nodes:
            if in_weight[node] == out_weight[node] > 0:
                lo = max(rank[p] for p in preds[node]) + 1
                hi = min(rank[s] for s in succs[node]) - 1
                if lo < hi:
                    cur = rank[node]
                    counts[cur] -= 1
                    best_r = min(
                        range(lo, hi + 1),
                        key=lambda r: (counts[r] / (r + 1), -r),
                    )
                    rank[node] = best_r
                    counts[best_r] += 1
                    if best_r != cur:
                        moved = True
        if not moved:
            break

    return rank


def _coffman_graham(successors: dict[Node, list[Node]], width: int) -> dict[Node, int]:
    nodes = tuple(successors)
    index = {node: i for i, node in enumerate(nodes)}
    graph = nx.DiGraph()
    graph.add_nodes_from(range(len(nodes)))
    graph.add_edges_from(
        (index[u], index[v]) for u, targets in successors.items() for v in targets
    )
    reduced = nx.transitive_reduction(graph)

    # Insert each vertex in the queue once all its successors are numbered.
    # The input index makes otherwise equal priority keys deterministic.
    remaining = dict(reduced.out_degree())
    ready: list[tuple[tuple[int, ...], int]] = [
        ((), i) for i in reduced if not remaining[i]
    ]
    heapify(ready)
    numbers: dict[int, int] = {}
    while ready:
        _, vertex = heappop(ready)
        numbers[vertex] = len(numbers)
        for predecessor in reduced.predecessors(vertex):
            remaining[predecessor] -= 1
            if remaining[predecessor] == 0:
                key = tuple(
                    sorted((numbers[v] for v in reduced[predecessor]), reverse=True)
                )
                heappush(ready, (key, predecessor))

    ranks: dict[int, int] = {}
    rank = count = 0
    for vertex in reversed(numbers):
        if count == width * (rank + 1) or any(
            ranks[p] == rank for p in reduced.predecessors(vertex)
        ):
            rank += 1
            count = 0
        ranks[vertex] = rank
        count += 1
    return {nodes[vertex]: rank for vertex, rank in ranks.items()}

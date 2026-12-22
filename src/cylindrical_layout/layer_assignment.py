"""循環階層割当（Bachmaier et al., 2008: Cyclic Leveling of Directed Graphs）。"""

from __future__ import annotations

import heapq
import math
import random
from collections import deque
from collections.abc import Sequence

from . import constants
from .models import CyclicLevelingResult, Edge, LayerMethod, Node

LAYERING_METHODS: tuple[LayerMethod, ...] = (
    "se-mst",
    "se-rnd",
    "mst-min-avg",
    "mst-min",
    "mst-max-avg",
    "mst-max",
    "bfs",
)


def cyclic_span(u_layer: int, v_layer: int, layer_count: int) -> int:
    """循環 k 層上の有向辺 (u -> v) のスパンを返す。同一層なら k。"""
    if u_layer < v_layer:
        return v_layer - u_layer
    return v_layer - u_layer + layer_count


def total_cyclic_span(
    edges: Sequence[Edge], node_to_layer: dict[Node, int], layer_count: int
) -> int:
    """全有向辺の循環スパン総和を返す。"""
    return sum(
        cyclic_span(node_to_layer[u], node_to_layer[v], layer_count) for u, v in edges
    )


def default_layers_and_capacity(node_count: int) -> tuple[int, int]:
    """Bachmaier et al. (2008) §5 の実験設定に従い (k, ω) ≈ (√(2|V|), √(2|V|)) を返す。"""
    if node_count <= 1:
        return 1, 1
    k = max(2, math.ceil(math.sqrt(2 * node_count)))
    omega = max(1, math.ceil(math.sqrt(2 * node_count)), math.ceil(node_count / k))
    return k, omega


def normalize_simple_digraph(
    nodes: Sequence[Node], edges: Sequence[Edge]
) -> tuple[tuple[Node, ...], tuple[Edge, ...]]:
    """自己ループと同方向多重辺を除き、入力順を保って返す。"""
    unique_nodes = tuple(dict.fromkeys(nodes))
    node_set = set(unique_nodes)
    clean_edges: list[Edge] = []
    seen: set[Edge] = set()
    for u, v in edges:
        if u not in node_set or v not in node_set or u == v:
            continue
        edge = (u, v)
        if edge in seen:
            continue
        seen.add(edge)
        clean_edges.append(edge)
    return unique_nodes, tuple(clean_edges)


def _build_adjacency(
    nodes: Sequence[Node], edges: Sequence[Edge]
) -> tuple[dict[Node, list[Node]], dict[Node, list[Node]], dict[Node, list[Node]]]:
    outgoing: dict[Node, list[Node]] = {v: [] for v in nodes}
    incoming: dict[Node, list[Node]] = {v: [] for v in nodes}
    undirected: dict[Node, list[Node]] = {v: [] for v in nodes}
    for u, v in edges:
        outgoing[u].append(v)
        incoming[v].append(u)
        undirected[u].append(v)
        undirected[v].append(u)
    return outgoing, incoming, undirected


def _first_non_full_layer(start: int, counts: list[int], capacity: int) -> int:
    k = len(counts)
    for offset in range(k):
        candidate = (start + offset) % k
        if counts[candidate] < capacity:
            return candidate
    raise ValueError("capacity constraint cannot hold all vertices")


def _bfs_leveling(
    nodes: Sequence[Node],
    outgoing: dict[Node, list[Node]],
    incoming: dict[Node, list[Node]],
    k: int,
    capacity: int,
    start_index: int,
) -> dict[Node, int]:
    """Algorithm 1: Breadth First Search Leveling."""
    n = len(nodes)
    rotated = list(nodes[start_index:]) + list(nodes[:start_index])
    level: dict[Node, int] = {}
    counts = [0] * k
    queue: deque[Node] = deque()

    for root in rotated:
        if root in level:
            continue
        chosen = _first_non_full_layer(0, counts, capacity)
        level[root] = chosen
        counts[chosen] += 1
        queue.append(root)
        while queue:
            v = queue.popleft()
            next_layer = (level[v] + 1) % k
            for w in outgoing[v]:
                if w not in level:
                    assigned = _first_non_full_layer(next_layer, counts, capacity)
                    level[w] = assigned
                    counts[assigned] += 1
                    queue.append(w)
            for u in incoming[v]:
                if u not in level:
                    prev_layer = (level[v] - 1) % k
                    assigned = _first_non_full_layer(prev_layer, counts, capacity)
                    level[u] = assigned
                    counts[assigned] += 1
                    queue.append(u)
    assert len(level) == n
    return level


def _best_level_for_node(
    node: Node,
    outgoing: dict[Node, list[Node]],
    incoming: dict[Node, list[Node]],
    level: dict[Node, int],
    counts: list[int],
    capacity: int,
    k: int,
    *,
    include_self_layer: bool = False,
) -> tuple[int, int, int]:
    """空き層から既配置隣接辺のスパン和最小（同点は二乗和最小）の層を選ぶ。

    Returns:
        (best_layer, best_span_sum, incident_leveled_count)
    """
    out_leveled = [level[w] for w in outgoing[node] if w in level]
    in_leveled = [level[u] for u in incoming[node] if u in level]
    incident = len(out_leveled) + len(in_leveled)
    if incident == 0:
        return _first_non_full_layer(0, counts, capacity), 0, 0

    best_layer = -1
    best_sum = 0
    best_sq = 0
    current = level.get(node)
    for cand in range(k):
        if counts[cand] >= capacity and not (include_self_layer and cand == current):
            continue
        span_sum = 0
        span_sq = 0
        for wl in out_leveled:
            s = cyclic_span(cand, wl, k)
            span_sum += s
            span_sq += s * s
        for ul in in_leveled:
            s = cyclic_span(ul, cand, k)
            span_sum += s
            span_sq += s * s
        if (
            best_layer < 0
            or span_sum < best_sum
            or (span_sum == best_sum and span_sq < best_sq)
        ):
            best_layer = cand
            best_sum = span_sum
            best_sq = span_sq
    return best_layer, best_sum, incident


def _mst_priority(span_sum: int, incident: int, variant: str) -> float:
    if incident == 0:
        return math.inf
    if variant == "mst-min":
        return float(span_sum)
    if variant == "mst-min-avg":
        return span_sum / incident
    if variant == "mst-max":
        return 1.0 / span_sum if span_sum > 0 else math.inf
    if variant == "mst-max-avg":
        avg = span_sum / incident
        return 1.0 / avg if avg > 0 else math.inf
    raise ValueError(f"unknown MST variant: {variant!r}")


def _mst_leveling(
    nodes: Sequence[Node],
    outgoing: dict[Node, list[Node]],
    incoming: dict[Node, list[Node]],
    undirected: dict[Node, list[Node]],
    k: int,
    capacity: int,
    start_index: int,
    variant: str,
) -> dict[Node, int]:
    """Algorithm 2: Minimum Spanning Tree Leveling (MST_MIN / MIN_AVG / MAX / MAX_AVG)."""
    node_order = {v: i for i, v in enumerate(nodes)}
    rotated = list(nodes[start_index:]) + list(nodes[:start_index])
    level: dict[Node, int] = {}
    counts = [0] * k
    version: dict[Node, int] = {v: 0 for v in nodes}
    heap: list[tuple[float, int, int, Node]] = []

    for root in rotated:
        if root in level:
            continue
        # 新しい連結成分の先頭頂点は空き層に配置（最初は層 0）。
        chosen = _first_non_full_layer(0, counts, capacity)
        level[root] = chosen
        counts[chosen] += 1
        for nb in undirected[root]:
            if nb not in level:
                _, span_sum, incident = _best_level_for_node(
                    nb, outgoing, incoming, level, counts, capacity, k
                )
                version[nb] += 1
                prio = _mst_priority(span_sum, incident, variant)
                heapq.heappush(heap, (prio, node_order[nb], version[nb], nb))

        while heap:
            _, _, ver, v = heapq.heappop(heap)
            if v in level or ver != version[v]:
                continue
            chosen, _, _ = _best_level_for_node(
                v, outgoing, incoming, level, counts, capacity, k
            )
            level[v] = chosen
            counts[chosen] += 1
            for nb in undirected[v]:
                if nb not in level:
                    _, span_sum, incident = _best_level_for_node(
                        nb, outgoing, incoming, level, counts, capacity, k
                    )
                    version[nb] += 1
                    prio = _mst_priority(span_sum, incident, variant)
                    heapq.heappush(heap, (prio, node_order[nb], version[nb], nb))

    return level


def _node_force(
    node: Node,
    outgoing: dict[Node, list[Node]],
    incoming: dict[Node, list[Node]],
    level: dict[Node, int],
    k: int,
) -> int:
    ul = level[node]
    return sum(cyclic_span(ul, level[w], k) for w in outgoing[node]) + sum(
        cyclic_span(level[u], ul, k) for u in incoming[node]
    )


def _force_based_leveling(
    nodes: Sequence[Node],
    outgoing: dict[Node, list[Node]],
    incoming: dict[Node, list[Node]],
    undirected: dict[Node, list[Node]],
    initial_level: dict[Node, int],
    k: int,
    capacity: int,
    max_iterations: int,
) -> dict[Node, int]:
    """Algorithm 3: Force-Based (SE) cyclic leveling."""
    level = dict(initial_level)
    counts = [0] * k
    for v in nodes:
        counts[level[v]] += 1
    node_order = {v: i for i, v in enumerate(nodes)}

    for _ in range(max_iterations):
        improved = False
        version: dict[Node, int] = {v: 0 for v in nodes}
        forces: dict[Node, int] = {
            v: _node_force(v, outgoing, incoming, level, k) for v in nodes
        }
        heap: list[tuple[int, int, int, Node]] = [
            (-forces[v], node_order[v], 0, v) for v in nodes
        ]
        heapq.heapify(heap)
        visited: set[Node] = set()

        while heap:
            _, _, ver, v = heapq.heappop(heap)
            if v in visited or ver != version[v]:
                continue
            visited.add(v)
            old_layer = level[v]
            old_force = forces[v]
            best_layer, best_force, incident = _best_level_for_node(
                v,
                outgoing,
                incoming,
                level,
                counts,
                capacity,
                k,
                include_self_layer=True,
            )
            if incident == 0 or best_layer == old_layer or best_force >= old_force:
                continue
            counts[old_layer] -= 1
            counts[best_layer] += 1
            level[v] = best_layer
            forces[v] = best_force
            improved = True
            for nb in undirected[v]:
                if nb not in visited:
                    forces[nb] = _node_force(nb, outgoing, incoming, level, k)
                    version[nb] += 1
                    heapq.heappush(heap, (-forces[nb], node_order[nb], version[nb], nb))
        if not improved:
            break

    return level


def _random_leveling(
    nodes: Sequence[Node], k: int, capacity: int, rng: random.Random
) -> dict[Node, int]:
    slots = [layer for layer in range(k) for _ in range(capacity)]
    rng.shuffle(slots)
    return {node: slots[i] for i, node in enumerate(nodes)}


def assign_layers(
    nodes: Sequence[Node],
    edges: Sequence[Edge],
    *,
    layer_count: int | None = None,
    capacity: int | None = None,
    method: LayerMethod = constants.DEFAULT_LAYER_METHOD,
    max_starts: int = constants.DEFAULT_MAX_STARTS,
    max_iterations: int = constants.DEFAULT_SE_MAX_ITERATIONS,
    seed: int = 0,
) -> CyclicLevelingResult:
    """Bachmaier et al. (2008) の循環階層割当を実行し、総循環スパン最小解を返す。"""
    if method not in LAYERING_METHODS:
        raise ValueError(f"unknown layering method: {method!r}")
    clean_nodes, clean_edges = normalize_simple_digraph(nodes, edges)
    n = len(clean_nodes)
    if n == 0:
        return CyclicLevelingResult({}, 0, 0, 0, method)

    default_k, default_omega = default_layers_and_capacity(n)
    k = default_k if layer_count is None else layer_count
    if k < 1:
        raise ValueError("layer_count must be at least 1")
    min_capacity = math.ceil(n / k)
    if capacity is None:
        omega = max(default_omega, min_capacity)
    else:
        if capacity < min_capacity:
            raise ValueError(
                f"capacity ({capacity}) * layer_count ({k}) must be >= |V| ({n})"
            )
        omega = capacity

    if n == 1 or k == 1:
        node_to_layer = dict.fromkeys(clean_nodes, 0)
        return CyclicLevelingResult(
            node_to_layer,
            k,
            omega,
            total_cyclic_span(clean_edges, node_to_layer, k),
            method,
        )

    outgoing, incoming, undirected = _build_adjacency(clean_nodes, clean_edges)
    starts = max(1, min(n, max_starts))
    rng = random.Random(seed)
    start_indices = list(range(n))
    if starts < n:
        start_indices = [round(i * (n - 1) / max(1, starts - 1)) for i in range(starts)]

    best_level: dict[Node, int] | None = None
    best_span = 0
    for idx in start_indices:
        if method == "bfs":
            cand = _bfs_leveling(clean_nodes, outgoing, incoming, k, omega, idx)
        elif method.startswith("mst-"):
            cand = _mst_leveling(
                clean_nodes, outgoing, incoming, undirected, k, omega, idx, method
            )
        elif method == "se-rnd":
            init = _random_leveling(clean_nodes, k, omega, rng)
            cand = _force_based_leveling(
                clean_nodes,
                outgoing,
                incoming,
                undirected,
                init,
                k,
                omega,
                max_iterations,
            )
        else:  # "se-mst"
            init = _mst_leveling(
                clean_nodes,
                outgoing,
                incoming,
                undirected,
                k,
                omega,
                idx,
                "mst-min-avg",
            )
            cand = _force_based_leveling(
                clean_nodes,
                outgoing,
                incoming,
                undirected,
                init,
                k,
                omega,
                max_iterations,
            )
        cand_span = total_cyclic_span(clean_edges, cand, k)
        if best_level is None or cand_span < best_span:
            best_level = cand
            best_span = cand_span

    assert best_level is not None
    return CyclicLevelingResult(best_level, k, omega, best_span, method)

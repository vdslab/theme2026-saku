"""循環 k 層グラフの交差削減（Bachmaier et al., 2011: Global k-Level Sifting）。"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from . import constants
from .models import (
    CrossingMethod,
    CyclicOrderingResult,
    Edge,
    Layers,
    Node,
    ProperCyclicGraph,
)

CROSSING_METHODS: tuple[CrossingMethod, ...] = ("global-sifting", "barycenter")


def _strip_edges(graph: ProperCyclicGraph) -> dict[int, list[Edge]]:
    """各層 i -> (i+1)%k の有向セグメント集合を返す。"""
    strips: dict[int, list[Edge]] = {i: [] for i in range(graph.layer_count)}
    for u, v in graph.edges:
        strips[graph.node_to_layer[u]].append((u, v))
    return strips


def _strip_crossings(
    upper_order: Sequence[Node],
    lower_order: Sequence[Node],
    segments: Sequence[Edge],
) -> int:
    """2 層間の通常交差数（反転数）を数える。"""
    if len(segments) < 2:
        return 0
    up_pos = {v: i for i, v in enumerate(upper_order)}
    lo_pos = {v: i for i, v in enumerate(lower_order)}
    pairs = sorted((up_pos[u], lo_pos[v]) for u, v in segments)
    # Fenwick tree で下側の反転数を O(m log m) で数える。
    max_lo = len(lower_order)
    if max_lo == 0:
        return 0
    tree = [0] * (max_lo + 1)
    crossings = 0
    i = 0
    m = len(pairs)
    while i < m:
        u_key = pairs[i][0]
        j = i
        while j < m and pairs[j][0] == u_key:
            lo = pairs[j][1] + 1
            # strictly greater than lo -> query total - prefix(lo)
            s = 0
            idx = lo
            while idx > 0:
                s += tree[idx]
                idx -= idx & -idx
            crossings += i - s
            j += 1
        for k in range(i, j):
            idx = pairs[k][1] + 1
            while idx <= max_lo:
                tree[idx] += 1
                idx += idx & -idx
        i = j
    return crossings


def count_crossings(graph: ProperCyclicGraph, order: Layers) -> int:
    """全循環ストリップ i -> (i+1)%k の交差数合計を返す。"""
    k = graph.layer_count
    if k < 2:
        return 0
    strips = _strip_edges(graph)
    return sum(
        _strip_crossings(order[i], order[(i + 1) % k], strips[i]) for i in range(k)
    )


def _build_blocks(graph: ProperCyclicGraph) -> list[tuple[Node, ...]]:
    """各元頂点を単独ブロック、各長辺の最大ダミー鎖を 1 ブロックにまとめる。"""
    blocks: list[tuple[Node, ...]] = [(v,) for v in graph.original_nodes]
    for path in graph.edge_paths.values():
        if len(path) > 2:
            chain = path[1:-1]
            blocks.append(chain)
    return blocks


def _initial_block_sequence(
    graph: ProperCyclicGraph,
    blocks: Sequence[tuple[Node, ...]],
    node_block: dict[Node, int],
) -> list[int]:
    """初期層順の正規化位置平均から全層共通の初期ブロック順を作る。"""
    k = graph.layer_count
    norm_pos: dict[Node, float] = {}
    for layer in range(k):
        nodes = graph.layers[layer]
        denom = max(1, len(nodes))
        for idx, v in enumerate(nodes):
            norm_pos[v] = (idx + 0.5) / denom
    # 重心スコア付きで並べ、同点はブロック ID 昇順。
    scores = [
        (sum(norm_pos[v] for v in block) / len(block), b_id)
        for b_id, block in enumerate(blocks)
    ]
    scores.sort()
    return [b_id for _, b_id in scores]


def _order_from_sequence(
    graph: ProperCyclicGraph,
    sequence: Sequence[int],
    node_block: dict[Node, int],
) -> Layers:
    rank = {b_id: i for i, b_id in enumerate(sequence)}
    return {
        layer: sorted(graph.layers[layer], key=lambda v: rank[node_block[v]])
        for layer in range(graph.layer_count)
    }


def _neighbor_crossing_delta(
    left: list[Node], right: list[Node], position: dict[Node, int]
) -> int:
    """片側の端点だけを交換したときの差分を、整列済み隣接リストから求める。"""
    if not left or not right:
        return 0
    if len(left) == len(right) == 1:
        a, b = position[left[0]], position[right[0]]
        return (a < b) - (a > b)

    delta = 0
    j = 0
    for node in left:
        rank = position[node]
        while j < len(right) and position[right[j]] < rank:
            j += 1
        # 同じ端点を共有する辺対の寄与は 0。
        equal = j < len(right) and right[j] == node
        delta += len(right) - 2 * j - equal
    return delta


def _swap_shared_neighbors(
    left: Node,
    right: Node,
    neighbors: list[Node],
    reverse: dict[Node, list[Node]],
    slots: dict[Node, dict[Node, int]],
) -> None:
    """両頂点を含む逆向き隣接リストで、隣り合う2項を交換する。"""
    for node in neighbors:
        indices = slots[node]
        right_idx = indices.get(right)
        if right_idx is not None:
            left_idx = indices[left]
            reverse[node][left_idx], reverse[node][right_idx] = right, left
            indices[left], indices[right] = right_idx, left_idx


def _sift_blocks_global(
    graph: ProperCyclicGraph,
    rounds: int,
) -> tuple[Layers, int]:
    """全層共通ブロック順に対する Global k-Level Sifting（巻き数 0 固定）。"""
    k = graph.layer_count
    if k < 2:
        order = {layer: list(graph.layers[layer]) for layer in range(k)}
        return order, 0

    blocks = _build_blocks(graph)
    node_block = {v: b_id for b_id, block in enumerate(blocks) for v in block}
    block_layers = [{graph.node_to_layer[v]: v for v in block} for block in blocks]
    for b_id, (block, layer_map) in enumerate(zip(blocks, block_layers)):
        if len(layer_map) != len(block):
            raise ValueError(f"block {b_id} has multiple vertices on the same layer")

    sequence = _initial_block_sequence(graph, blocks, node_block)
    order = _order_from_sequence(graph, sequence, node_block)
    total_cross = count_crossings(graph, order)
    position = {node: i for nodes in order.values() for i, node in enumerate(nodes)}

    incoming: dict[Node, list[Node]] = {node: [] for node in position}
    outgoing: dict[Node, list[Node]] = {node: [] for node in position}
    for u, v in graph.edges:
        outgoing[u].append(v)
        incoming[v].append(u)
    for adjacency in (incoming, outgoing):
        for neighbors in adjacency.values():
            neighbors.sort(key=position.__getitem__)
    in_slots = {
        node: {neighbor: i for i, neighbor in enumerate(neighbors)}
        for node, neighbors in incoming.items()
    }
    out_slots = {
        node: {neighbor: i for i, neighbor in enumerate(neighbors)}
        for node, neighbors in outgoing.items()
    }

    def swap(left_idx: int) -> int:
        left, right = sequence[left_idx], sequence[left_idx + 1]
        sequence[left_idx], sequence[left_idx + 1] = right, left
        left_layers, right_layers = block_layers[left], block_layers[right]
        shared = left_layers.keys() & right_layers.keys()
        delta = 0
        for layer in shared:
            u, v = left_layers[layer], right_layers[layer]
            delta += _neighbor_crossing_delta(incoming[u], incoming[v], position)
            delta += _neighbor_crossing_delta(outgoing[u], outgoing[v], position)

            next_layer = (layer + 1) % k
            if next_layer in shared:
                u_next, v_next = left_layers[next_layer], right_layers[next_layer]
                # 両端の順序が反転する辺対は交差の有無が変わらない。
                # 始点側と終点側の両方で加えた仮の差分を取り消す。
                u_out, v_out = out_slots[u], out_slots[v]
                if u_next in u_out and v_next in v_out:
                    delta -= 2
                if v_next in u_out and u_next in v_out:
                    delta += 2

        for layer in shared:
            u, v = left_layers[layer], right_layers[layer]
            _swap_shared_neighbors(u, v, outgoing[u], incoming, in_slots)
            _swap_shared_neighbors(u, v, incoming[u], outgoing, out_slots)
            position[u], position[v] = position[v], position[u]
        return delta

    for _ in range(rounds):
        if total_cross == 0:
            break
        improved = False
        for block in tuple(sequence):
            original = sequence.index(block)
            best_index = original
            best_delta = delta = 0
            for idx in range(original - 1, -1, -1):
                delta += swap(idx)
            for idx in range(len(sequence)):
                if delta < best_delta:
                    best_index, best_delta = idx, delta
                if idx + 1 < len(sequence):
                    delta += swap(idx)
            for idx in range(len(sequence) - 2, best_index - 1, -1):
                swap(idx)
            if best_delta < 0:
                total_cross += best_delta
                improved = True

        if not improved:
            break

    return _order_from_sequence(graph, sequence, node_block), total_cross


def _barycenter_sweep(
    graph: ProperCyclicGraph,
    rounds: int,
) -> tuple[Layers, int]:
    """循環 k 層に対する重心掃引（補助手法・比較用）。"""
    k = graph.layer_count
    order: Layers = {layer: list(graph.layers[layer]) for layer in range(k)}
    if k < 2:
        return order, 0

    incoming: dict[Node, list[Node]] = defaultdict(list)
    outgoing: dict[Node, list[Node]] = defaultdict(list)
    for u, v in graph.edges:
        outgoing[u].append(v)
        incoming[v].append(u)

    best_order = {layer: list(nodes) for layer, nodes in order.items()}
    best_cross = count_crossings(graph, order)

    for _ in range(rounds):
        if best_cross == 0:
            break
        for forward in (True, False):
            layer_seq = range(k) if forward else range(k - 1, -1, -1)
            for layer in layer_seq:
                nodes = order[layer]
                if len(nodes) <= 1:
                    continue
                adj_layer = (layer - 1) % k if forward else (layer + 1) % k
                adj_pos = {v: i for i, v in enumerate(order[adj_layer])}
                cur_pos = {v: i for i, v in enumerate(nodes)}
                keyed: list[tuple[float, int, Node]] = []
                for v in nodes:
                    nbs = incoming[v] if forward else outgoing[v]
                    if nbs:
                        avg = sum(adj_pos[nb] for nb in nbs) / len(nbs)
                    else:
                        avg = float(cur_pos[v])
                    keyed.append((avg, cur_pos[v], v))
                keyed.sort()
                order[layer] = [v for _, _, v in keyed]
            c = count_crossings(graph, order)
            if c < best_cross:
                best_cross = c
                best_order = {layer: list(nodes) for layer, nodes in order.items()}

    return best_order, best_cross


def reduce_crossings(
    graph: ProperCyclicGraph,
    *,
    method: CrossingMethod = constants.DEFAULT_CROSSING_METHOD,
    rounds: int = constants.DEFAULT_ROUNDS,
) -> CyclicOrderingResult:
    """交差削減を実行して各層の線形順序と交差数を返す。"""
    if method not in CROSSING_METHODS:
        raise ValueError(f"unknown crossing method: {method!r}")
    if rounds < 0:
        raise ValueError("rounds must be non-negative")
    if rounds == 0:
        order = {layer: list(graph.layers[layer]) for layer in range(graph.layer_count)}
        return CyclicOrderingResult(order, count_crossings(graph, order))
    if method == "global-sifting":
        order, crossings = _sift_blocks_global(graph, rounds)
    else:
        order, crossings = _barycenter_sweep(graph, rounds)
    return CyclicOrderingResult(order, crossings)

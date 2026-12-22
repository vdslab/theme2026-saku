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
    block_layers: list[dict[int, Node]] = [
        {graph.node_to_layer[v]: v for v in block} for block in blocks
    ]
    for b_id, (block, layer_map) in enumerate(zip(blocks, block_layers)):
        if len(layer_map) != len(block):
            raise ValueError(f"block {b_id} has multiple vertices on the same layer")

    sequence = _initial_block_sequence(graph, blocks, node_block)
    order = _order_from_sequence(graph, sequence, node_block)
    strips = _strip_edges(graph)
    if len(sequence) <= 1:
        return order, count_crossings(graph, order)

    # ブロック b が変更したときに交差数が変わり得るストリップの集合。
    affected_strips: list[list[int]] = []
    for layer_map in block_layers:
        touched: set[int] = set()
        for layer in layer_map:
            touched.add((layer - 1) % k)
            touched.add(layer)
        affected_strips.append(sorted(touched))

    strip_cross: list[int] = [
        _strip_crossings(order[i], order[(i + 1) % k], strips[i]) for i in range(k)
    ]
    total_cross = sum(strip_cross)

    for _ in range(rounds):
        if total_cross == 0:
            break
        improved = False
        visits = list(sequence)
        for b_id in visits:
            touched_strips = affected_strips[b_id]
            if not touched_strips:
                continue
            current_local_score = sum(strip_cross[s] for s in touched_strips)
            if current_local_score == 0:
                continue

            cur_index = sequence.index(b_id)
            remaining = sequence[:cur_index] + sequence[cur_index + 1 :]
            best_index = cur_index
            best_strip_scores = {s: strip_cross[s] for s in touched_strips}
            best_local = current_local_score

            # b_id が属する層に存在する他ブロック境界の直後のみ順序が変わる。
            rem_rank = {m: i for i, m in enumerate(remaining)}
            layer_map = block_layers[b_id]
            local_others = {
                layer: [v for v in order[layer] if node_block[v] != b_id]
                for layer in layer_map
            }
            boundaries = {0}
            for others in local_others.values():
                for v in others:
                    boundaries.add(rem_rank[node_block[v]] + 1)

            for cand_idx in sorted(boundaries):
                if cand_idx == cur_index:
                    continue
                cand_orders: dict[int, list[Node]] = {}
                for layer, others in local_others.items():
                    before = sum(rem_rank[node_block[v]] < cand_idx for v in others)
                    cand_orders[layer] = (
                        others[:before] + [layer_map[layer]] + others[before:]
                    )
                local_sum = 0
                cand_scores: dict[int, int] = {}
                for s in touched_strips:
                    up_nodes = cand_orders.get(s, order[s])
                    nxt = (s + 1) % k
                    lo_nodes = cand_orders.get(nxt, order[nxt])
                    sc = _strip_crossings(up_nodes, lo_nodes, strips[s])
                    cand_scores[s] = sc
                    local_sum += sc
                    if local_sum >= best_local:
                        break
                else:
                    if local_sum < best_local:
                        best_local = local_sum
                        best_index = cand_idx
                        best_strip_scores = cand_scores

            if best_index != cur_index:
                sequence = remaining[:best_index] + [b_id] + remaining[best_index:]
                rank = {m: i for i, m in enumerate(sequence)}
                for layer in layer_map:
                    order[layer] = sorted(
                        order[layer], key=lambda v: rank[node_block[v]]
                    )
                for s, sc in best_strip_scores.items():
                    total_cross += sc - strip_cross[s]
                    strip_cross[s] = sc
                improved = True

        if not improved:
            break

    return order, total_cross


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

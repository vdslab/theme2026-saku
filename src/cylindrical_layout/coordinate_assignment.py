"""循環座標割当（Bachmaier et al., 2012: Drawing Recurrent Hierarchies, Algorithms 1–8）。"""

from __future__ import annotations

import itertools
from collections import deque
from dataclasses import dataclass

from . import constants
from .models import (
    CylindricalCoordinates,
    Edge,
    Layers,
    Node,
    ProperCyclicGraph,
)


@dataclass
class _RunGraph:
    """1 方向ラン（left-upwards 基準）の内部表現。"""

    nodes: list[Node]
    dummy_nodes: frozenset[Node]
    layer_count: int
    order: list[list[Node]]
    node_layer: dict[Node, int]
    node_pos: dict[Node, int]
    upper_neighbors: dict[Node, list[Node]]


def _make_run_graph(
    graph: ProperCyclicGraph,
    order: Layers,
    *,
    flip_horizontal: bool,
    flip_vertical: bool,
) -> _RunGraph:
    k = graph.layer_count
    new_order: list[list[Node]] = [[] for _ in range(k)]
    node_layer: dict[Node, int] = {}
    node_pos: dict[Node, int] = {}

    for layer in range(k):
        target_layer = (k - 1 - layer) if flip_vertical else layer
        nodes_in_layer = list(order[layer])
        if flip_horizontal:
            nodes_in_layer.reverse()
        new_order[target_layer] = nodes_in_layer
        for pos, v in enumerate(nodes_in_layer):
            node_layer[v] = target_layer
            node_pos[v] = pos

    upper_neighbors: dict[Node, list[Node]] = {v: [] for v in graph.nodes}
    for u, v in graph.edges:
        src, dst = (v, u) if flip_vertical else (u, v)
        upper_neighbors[dst].append(src)

    for v in graph.nodes:
        upper_neighbors[v].sort(key=lambda u: node_pos[u])

    return _RunGraph(
        nodes=list(graph.nodes),
        dummy_nodes=graph.dummy_nodes,
        layer_count=k,
        order=new_order,
        node_layer=node_layer,
        node_pos=node_pos,
        upper_neighbors=upper_neighbors,
    )


def _is_inner(u: Node, v: Node, dummy_nodes: frozenset[Node]) -> bool:
    return u in dummy_nodes and v in dummy_nodes


def _build_cyclic_block_graph(
    rg: _RunGraph,
) -> tuple[
    dict[Node, Node | None],
    dict[Node, Node | None],
    dict[Node, Node | None],
    dict[Node, Node | None],
]:
    """Algorithm 2: buildCyclicBlockGraph (left-upwards run)."""
    up: dict[Node, Node | None] = dict.fromkeys(rg.nodes)
    down: dict[Node, Node | None] = dict.fromkeys(rg.nodes)
    left: dict[Node, Node | None] = dict.fromkeys(rg.nodes)
    right: dict[Node, Node | None] = dict.fromkeys(rg.nodes)
    marked: set[Edge] = set()
    k = rg.layer_count

    for i in range(k):
        j = (i + 1) % k
        upper_layer = rg.order[i]
        lower_layer = rg.order[j]
        if not lower_layer:
            continue

        # Type 1 衝突のマーク（Algorithm 2, lines 5–18）。
        k0 = 0
        left_idx = 0
        upper_last = max(0, len(upper_layer) - 1)
        for c, vc in enumerate(lower_layer):
            inner_pred: Node | None = None
            if vc in rg.dummy_nodes:
                for cand_u in rg.upper_neighbors[vc]:
                    if cand_u in rg.dummy_nodes:
                        inner_pred = cand_u
                        break
            if c == len(lower_layer) - 1 or inner_pred is not None:
                k1 = rg.node_pos[inner_pred] if inner_pred is not None else upper_last
                while left_idx <= c:
                    vl = lower_layer[left_idx]
                    for vk in rg.upper_neighbors[vl]:
                        if _is_inner(vk, vl, rg.dummy_nodes):
                            continue
                        pk = rg.node_pos[vk]
                        if pk < k0 or pk > k1:
                            marked.add((vk, vl))
                    left_idx += 1
                if inner_pred is not None:
                    k0 = k1

        # ブロック間辺の構築と中央値整列（Algorithm 2, lines 19–28）。
        r = -1
        for c, vc in enumerate(lower_layer):
            if c + 1 < len(lower_layer):
                nxt = lower_layer[c + 1]
                right[vc] = nxt
                left[nxt] = vc
            preds = rg.upper_neighbors[vc]
            d = len(preds)
            if d == 0:
                continue
            medians = ((d - 1) // 2, d // 2)
            for m in medians:
                if up[vc] is not None:
                    break
                um = preds[m]
                if (um, vc) not in marked and r < rg.node_pos[um] and down[um] is None:
                    up[vc] = um
                    down[um] = vc
                    r = rg.node_pos[um]

    return up, down, left, right


def _normalize_blocks(
    rg: _RunGraph,
    up: dict[Node, Node | None],
    down: dict[Node, Node | None],
) -> None:
    """Algorithm 3: 全ブロックの高さを k-1 以下の開いたブロックへ正規化する。"""
    k = rg.layer_count
    visited: set[Node] = set()

    for start in rg.nodes:
        if start in visited:
            continue
        # まず up 方向に辿って top か閉路を判定する。
        cur: Node = start
        seen_local: list[Node] = []
        seen_set: set[Node] = set()
        is_closed = False
        while cur is not None:
            if cur in seen_set:
                is_closed = True
                break
            seen_set.add(cur)
            seen_local.append(cur)
            prv = up[cur]
            if prv is None:
                break
            cur = prv

        if is_closed:
            # 閉じたブロック：cycle を構成して外辺を 1 本除去する。
            cycle_start = seen_local.index(cur)
            cycle = seen_local[cycle_start:]
            cut_done = False
            for idx, v in enumerate(cycle):
                u = cycle[(idx + 1) % len(cycle)]
                # cycle は up 方向で集めたので intra 辺は (u -> v)。
                if not _is_inner(u, v, rg.dummy_nodes):
                    down[u] = None
                    up[v] = None
                    cut_done = True
                    break
            if not cut_done:
                # 理論上 k 層未満の辺しかないため外辺が必ず存在するが、念のため切る。
                v = cycle[0]
                u = cycle[1 % len(cycle)]
                down[u] = None
                up[v] = None
            top = cur
        else:
            top = cur

        # top から下へ辿って高さ >= k の螺旋ブロックを分割する。
        trace: Node | None = top
        last_outer_src: Node | None = None
        last_outer_w = 0
        w = 0
        while trace is not None:
            visited.add(trace)
            nxt = down[trace]
            if nxt is None:
                break
            w += 1
            if not _is_inner(trace, nxt, rg.dummy_nodes):
                last_outer_src = trace
                last_outer_w = w
            if w == k:
                assert last_outer_src is not None
                cut_dst = down[last_outer_src]
                assert cut_dst is not None
                down[last_outer_src] = None
                up[cut_dst] = None
                w -= last_outer_w
                last_outer_src = None
                last_outer_w = 0
            trace = nxt


def _compute_blocks(
    nodes: list[Node],
    up: dict[Node, Node | None],
    down: dict[Node, Node | None],
) -> tuple[list[list[Node]], dict[Node, int]]:
    """正規化済みブロック（開いたパス）の列挙。"""
    blocks: list[list[Node]] = []
    block_of: dict[Node, int] = {}
    for v in nodes:
        if up[v] is not None:
            continue
        b_id = len(blocks)
        block: list[Node] = []
        cur: Node | None = v
        while cur is not None:
            block.append(cur)
            block_of[cur] = b_id
            cur = down[cur]
        blocks.append(block)
    return blocks, block_of


def _compute_sccs(
    nodes: list[Node],
    up: dict[Node, Node | None],
    down: dict[Node, Node | None],
    right: dict[Node, Node | None],
) -> tuple[list[list[Node]], dict[Node, int]]:
    """Tarjan 法（非再帰）でブロックグラフの SCC を分解する。"""
    adj: dict[Node, list[Node]] = {}
    for v in nodes:
        nbs: list[Node] = []
        if up[v] is not None:
            nbs.append(up[v])  # type: ignore[arg-type]
        if down[v] is not None:
            nbs.append(down[v])  # type: ignore[arg-type]
        if right[v] is not None:
            nbs.append(right[v])  # type: ignore[arg-type]
        adj[v] = nbs

    index_counter = 0
    indices: dict[Node, int] = {}
    lowlink: dict[Node, int] = {}
    on_stack: set[Node] = set()
    tarjan_stack: list[Node] = []
    sccs: list[list[Node]] = []
    scc_of: dict[Node, int] = {}

    for start in nodes:
        if start in indices:
            continue
        call_stack: list[tuple[Node, int]] = [(start, 0)]
        indices[start] = index_counter
        lowlink[start] = index_counter
        index_counter += 1
        tarjan_stack.append(start)
        on_stack.add(start)

        while call_stack:
            v, nb_idx = call_stack[-1]
            nbs = adj[v]
            if nb_idx < len(nbs):
                call_stack[-1] = (v, nb_idx + 1)
                w = nbs[nb_idx]
                if w not in indices:
                    indices[w] = index_counter
                    lowlink[w] = index_counter
                    index_counter += 1
                    tarjan_stack.append(w)
                    on_stack.add(w)
                    call_stack.append((w, 0))
                elif w in on_stack and indices[w] < lowlink[v]:
                    lowlink[v] = indices[w]
            else:
                call_stack.pop()
                if lowlink[v] == indices[v]:
                    scc_id = len(sccs)
                    comp: list[Node] = []
                    while True:
                        w = tarjan_stack.pop()
                        on_stack.remove(w)
                        scc_of[w] = scc_id
                        comp.append(w)
                        if w == v:
                            break
                    sccs.append(comp)
                if call_stack:
                    parent = call_stack[-1][0]
                    lowlink[parent] = min(lowlink[parent], lowlink[v])

    return sccs, scc_of


def _scc_winding(
    comp_set: set[Node],
    k: int,
    up: dict[Node, Node | None],
    down: dict[Node, Node | None],
    right: dict[Node, Node | None],
) -> int:
    """complex SCC 内の単純リングを 1 つ探し、その巻き数（+1 または -1）を返す。"""
    # inter 辺 (a -> b) を 1 つ選び、b から a への最短路（必ず単純）を BFS で求める。
    for a in comp_set:
        b = right[a]
        if b is None or b not in comp_set:
            continue
        parent: dict[Node, tuple[Node, int] | None] = {b: None}
        queue: deque[Node] = deque([b])
        found = False
        while queue and not found:
            cur = queue.popleft()
            if cur == a:
                found = True
                break
            candidates: list[tuple[Node, int]] = []
            if down[cur] is not None and down[cur] in comp_set:
                candidates.append((down[cur], 1))  # type: ignore[arg-type]
            if up[cur] is not None and up[cur] in comp_set:
                candidates.append((up[cur], -1))  # type: ignore[arg-type]
            if right[cur] is not None and right[cur] in comp_set:
                candidates.append((right[cur], 0))  # type: ignore[arg-type]
            for nxt, dl in candidates:
                if nxt not in parent:
                    parent[nxt] = (cur, dl)
                    queue.append(nxt)
        if found:
            total = 0
            cur_n: Node = a
            while cur_n != b:
                step = parent[cur_n]
                assert step is not None
                prev_n, dl = step
                total += dl
                cur_n = prev_n
            if total == 0:
                raise ValueError("found a ring with zero winding inside complex SCC")
            return 1 if total > 0 else -1
    raise ValueError("could not locate a simple ring inside complex SCC")


def _compact_and_skew_complex_scc(
    comp: list[Node],
    rg: _RunGraph,
    up: dict[Node, Node | None],
    down: dict[Node, Node | None],
    left: dict[Node, Node | None],
    right: dict[Node, Node | None],
) -> dict[Node, float]:
    """Algorithm 4 (cutSCC) + Algorithm 5 (compactBlocks) + Algorithm 6 (skew)。"""
    k = rg.layer_count
    comp_set = set(comp)
    wind = _scc_winding(comp_set, k, up, down, right)

    # wind == -1 の場合は層順と up/down を反転して wind == +1 として処理する。
    flip = wind < 0
    if flip:
        s_up: dict[Node, Node | None] = {
            v: down[v] if down[v] in comp_set else None for v in comp
        }
        s_down: dict[Node, Node | None] = {
            v: up[v] if up[v] in comp_set else None for v in comp
        }
        s_layer: dict[Node, int] = {v: (k - 1 - rg.node_layer[v]) for v in comp}
    else:
        s_up = {v: up[v] if up[v] in comp_set else None for v in comp}
        s_down = {v: down[v] if down[v] in comp_set else None for v in comp}
        s_layer = {v: rg.node_layer[v] for v in comp}

    s_left: dict[Node, Node | None] = {
        v: left[v] if left[v] in comp_set else None for v in comp
    }
    s_right: dict[Node, Node | None] = {
        v: right[v] if right[v] in comp_set else None for v in comp
    }

    # Algorithm 4, line 1: SCC 内で最左かつブロック最下端の頂点 v を選ぶ。
    start_v: Node | None = None
    for v in comp:
        if s_left[v] is None and s_down[v] is None:
            start_v = v
            break
    if start_v is None:
        raise ValueError("complex SCC violates Lemma 4 (no leftmost block bottom)")

    # Algorithm 4, lines 2–12: カットパスを辿り左側の inter 辺を EI へ移す。
    cut_edges: list[tuple[Node, Node]] = []
    cur: Node | None = start_v
    steps = 0
    while cur is not None:
        steps += 1
        if steps > len(comp) + 2:
            raise ValueError("cutSCC path did not terminate")
        if s_up[cur] is not None:
            cur = s_up[cur]
            assert cur is not None
            lu = s_left[cur]
            if lu is not None:
                s_left[cur] = None
                s_right[lu] = None
                cut_edges.append((lu, cur))
        else:
            cur = s_right[cur]

    # Algorithm 4, lines 13–30: 非周期な展開層番号 l'(u) を BFS で割り当てる。
    unfolded_layer: dict[Node, int] = {start_v: s_layer[start_v]}
    queue: deque[Node] = deque([start_v])
    while queue:
        u = queue.popleft()
        lu_val = unfolded_layer[u]
        if s_left[u] is not None and s_left[u] not in unfolded_layer:
            nb = s_left[u]
            assert nb is not None
            unfolded_layer[nb] = lu_val
            queue.append(nb)
        if s_right[u] is not None and s_right[u] not in unfolded_layer:
            nb = s_right[u]
            assert nb is not None
            unfolded_layer[nb] = lu_val
            queue.append(nb)
        if s_up[u] is not None and s_up[u] not in unfolded_layer:
            nb = s_up[u]
            assert nb is not None
            unfolded_layer[nb] = lu_val - 1
            queue.append(nb)
        if s_down[u] is not None and s_down[u] not in unfolded_layer:
            nb = s_down[u]
            assert nb is not None
            unfolded_layer[nb] = lu_val + 1
            queue.append(nb)

    if len(unfolded_layer) != len(comp):
        raise ValueError("cutSCC disconnected the strongly connected component")

    # ブロック DAG を構築してトポロジカルソートする。
    blocks, block_of = _compute_blocks(comp, s_up, s_down)
    b_count = len(blocks)
    b_out: list[set[int]] = [set() for _ in range(b_count)]
    indeg = [0] * b_count
    for u in comp:
        ru = s_right[u]
        if ru is not None:
            bu = block_of[u]
            bv = block_of[ru]
            if bu != bv and bv not in b_out[bu]:
                b_out[bu].add(bv)
                indeg[bv] += 1

    topo: list[int] = []
    q_b: deque[int] = deque(b for b in range(b_count) if indeg[b] == 0)
    while q_b:
        b = q_b.popleft()
        topo.append(b)
        for nxt_b in b_out[b]:
            indeg[nxt_b] -= 1
            if indeg[nxt_b] == 0:
                q_b.append(nxt_b)
    if len(topo) != b_count:
        raise ValueError("block graph remained cyclic after cutSCC")

    # Algorithm 5: compactBlocks
    l_min = min(unfolded_layer.values())
    l_max = max(unfolded_layer.values())
    x_last: dict[int, float] = {lv: -1.0 for lv in range(l_min, l_max + 1)}
    x_prime: dict[Node, float] = {}

    for b in topo:
        pos_val = max(x_last[unfolded_layer[v]] for v in blocks[b]) + 1.0
        for v in blocks[b]:
            x_prime[v] = pos_val
            x_last[unfolded_layer[v]] = pos_val

    # 右詰めパス（Algorithm 5, lines 12–18）。
    x_right: dict[int, float] = {lv: float("inf") for lv in range(l_min, l_max + 1)}
    for b in reversed(topo):
        if b_out[b]:
            out_levels = [
                unfolded_layer[v] for v in blocks[b] if s_right[v] is not None
            ]
            if out_levels:
                min_r = min(x_right[lv] for lv in out_levels)
                if min_r < float("inf"):
                    pos_val = min_r - 1.0
                    for v in blocks[b]:
                        x_prime[v] = pos_val
        for v in blocks[b]:
            lv = unfolded_layer[v]
            x_right[lv] = min(x_right[lv], x_prime[v])

    # 最大単純リングの幅（Algorithm 5, line 19）。
    width_s = max(x_prime[u] - x_prime[v] + 1.0 for u, v in cut_edges)
    if width_s <= 0:
        width_s = 1.0

    # Algorithm 6: skew（Theorem 2）。
    # wind=+1 でカット辺 (u, v) は l'(v) = l'(u) - k となるため、
    # x(v) = x'(v) - (width(S) / k) * l'(v) とすると
    # x(v) - x(u) = (x'(v) - x'(u)) + width(S) >= 1 が成立する。
    inv_slope = width_s / float(k)
    return {v: x_prime[v] - inv_slope * unfolded_layer[v] for v in comp}


def _compact_sccs(
    rg: _RunGraph,
    sccs: list[list[Node]],
    scc_of: dict[Node, int],
    right: dict[Node, Node | None],
    x_local: dict[Node, float],
) -> dict[Node, float]:
    """Algorithm 7: 全 SCC を大域的に左詰め・右詰め圧縮する。"""
    k = rg.layer_count
    s_count = len(sccs)
    s_out: list[set[int]] = [set() for _ in range(s_count)]
    indeg = [0] * s_count
    for u in rg.nodes:
        ru = right[u]
        if ru is not None:
            su = scc_of[u]
            sv = scc_of[ru]
            if su != sv and sv not in s_out[su]:
                s_out[su].add(sv)
                indeg[sv] += 1

    topo: list[int] = []
    q: deque[int] = deque(s for s in range(s_count) if indeg[s] == 0)
    while q:
        s = q.popleft()
        topo.append(s)
        for nxt in s_out[s]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                q.append(nxt)
    if len(topo) != s_count:
        raise ValueError("SCC graph is not acyclic")

    x_left: list[float] = [-1.0] * k
    x_global: dict[Node, float] = {}
    for s in topo:
        comp = sccs[s]
        dx = min(x_local[v] - x_left[rg.node_layer[v]] for v in comp)
        for v in comp:
            xv = x_local[v] - dx + 1.0
            x_global[v] = xv
            lv = rg.node_layer[v]
            x_left[lv] = max(x_left[lv], xv)

    x_right: list[float] = [float("inf")] * k
    for s in reversed(topo):
        comp = sccs[s]
        if s_out[s]:
            dx = min(x_right[rg.node_layer[v]] - x_global[v] for v in comp)
            if dx < float("inf"):
                for v in comp:
                    x_global[v] += dx - 1.0
        for v in comp:
            lv = rg.node_layer[v]
            x_right[lv] = min(x_right[lv], x_global[v])

    return x_global


def _run_single_direction(
    graph: ProperCyclicGraph,
    order: Layers,
    *,
    flip_horizontal: bool,
    flip_vertical: bool,
) -> tuple[dict[Node, float], int]:
    """1 方向ラン（build → normalize → SCCs → cut/compact/skew → global compact）。"""
    rg = _make_run_graph(
        graph,
        order,
        flip_horizontal=flip_horizontal,
        flip_vertical=flip_vertical,
    )
    up, down, left, right = _build_cyclic_block_graph(rg)
    _normalize_blocks(rg, up, down)
    sccs, scc_of = _compute_sccs(rg.nodes, up, down, right)

    x_local: dict[Node, float] = {}
    complex_count = 0
    for comp in sccs:
        if len(comp) == 1:
            x_local[comp[0]] = 0.0
            continue
        # 1 ブロックのみで構成されるか判定する。
        is_single_block = True
        comp_set = set(comp)
        for v in comp:
            rv = right[v]
            if rv is not None and rv in comp_set:
                is_single_block = False
                break
        if is_single_block:
            for v in comp:
                x_local[v] = 0.0
        else:
            complex_count += 1
            skewed = _compact_and_skew_complex_scc(comp, rg, up, down, left, right)
            x_local.update(skewed)

    x_global = _compact_sccs(rg, sccs, scc_of, right, x_local)
    if flip_horizontal:
        return {v: -xv for v, xv in x_global.items()}, complex_count
    return x_global, complex_count


def assign_coordinates(
    graph: ProperCyclicGraph,
    order: Layers,
    *,
    layer_gap: float = constants.LAYER_GAP,
    min_node_gap: float = constants.MIN_NODE_GAP,
) -> CylindricalCoordinates:
    """Algorithm 1 + Algorithm 8: 4 方向ランを実行し平均で統合して座標を返す。

    内部アルゴリズムは原論文どおり層インデックス 0..k-1 と層内座標 p(v) を計算し、
    出力座標は左→右の 2D 展開図（x = layer * layer_gap, y = p(v) * min_node_gap）へ変換する。
    """
    k = graph.layer_count
    if not graph.nodes:
        return CylindricalCoordinates({}, k, 0.0, 0.0)

    if k == 1:
        positions: dict[Node, tuple[float, float]] = {}
        for idx, v in enumerate(order[0]):
            positions[v] = (0.0, float(idx) * min_node_gap)
        max_y = float(max(0, len(order[0]) - 1)) * min_node_gap
        dup = {v: positions[v][1] for v in order[0]}
        return CylindricalCoordinates(positions, k, 0.0, max_y, dup, 0, 0)

    runs: list[dict[Node, float]] = []
    max_complex_sccs = 0
    skewed_runs = 0
    for flip_h in (False, True):
        for flip_v in (False, True):
            coords, c_count = _run_single_direction(
                graph,
                order,
                flip_horizontal=flip_h,
                flip_vertical=flip_v,
            )
            runs.append(coords)
            if c_count > 0:
                skewed_runs += 1
            max_complex_sccs = max(max_complex_sccs, c_count)

    # Algorithm 8: 4 ランの単純平均（Lemma 7）。
    avg_p: dict[Node, float] = {
        v: sum(run[v] for run in runs) * 0.25 for v in graph.nodes
    }
    min_p = min(avg_p.values())
    positions = {
        v: (graph.node_to_layer[v] * layer_gap, (avg_p[v] - min_p) * min_node_gap)
        for v in graph.nodes
    }

    # 不変条件検証：各層内の順序保存と最小間隔 >= min_node_gap - tol。
    tol = constants.COORDINATE_TOL
    for layer in range(k):
        nodes_in_layer = order[layer]
        for a, b in itertools.pairwise(nodes_in_layer):
            gap = positions[b][1] - positions[a][1]
            if gap < min_node_gap - tol:
                raise ValueError(
                    f"layer {layer} violates minimum spacing: {a} -> {b} gap={gap}"
                )

    ys = [pos[1] for pos in positions.values()]
    min_y = min(ys)
    max_y = max(ys)
    dup = {v: positions[v][1] for v in order[0]}
    return CylindricalCoordinates(
        positions=positions,
        layer_count=k,
        min_y=min_y,
        max_y=max_y,
        duplicated_first_layer_y=dup,
        complex_scc_count=max_complex_sccs,
        skewed_runs=skewed_runs,
    )

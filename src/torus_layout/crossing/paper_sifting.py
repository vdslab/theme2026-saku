"""Global sifting with Bachmaier et al. (2011) §5.4 monotonic parting scan."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

from ..models import Edge, Layers, Node, SubdividedGraph, Winding
from ..subdivision import build_dummy_blocks
from .lib.crossings import (
    count_all_crossings,
    crossings_between_edges,
    integer_pair_terms,
)
from .lib.embedding import (
    edges_by_directed_strip,
    map_node_layers,
)

type _ActiveDeltas = dict[tuple[int, int], dict[int, tuple[Edge, int]]]


@dataclass
class Paper54Stats:
    """Execution counters for the Bachmaier et al. (2011) §5.4 sifting kernel."""

    rounds_completed: int = 0
    swap_steps: int = 0
    wrap_steps: int = 0
    parting_tests: int = 0
    parting_advances: int = 0
    edge_pair_evals: int = 0
    round_crossings: list[int] = field(default_factory=list[int])


def sift_blocks_paper_54(
    graph: SubdividedGraph,
    initial_order: Layers,
    layers: list[int],
    rounds: int,
    *,
    early_exit: bool = True,
    optimize_work: bool = False,
    allow_y_wrap: bool = True,
    should_stop: Callable[[], bool] | None = None,
    on_round_end: Callable[[int, Layers, Winding, int], None] | None = None,
) -> tuple[Layers, Winding, Paper54Stats]:
    """Sift blocks from current position around the cyclic order with monotonic parting.

    Apply the radial scan in §5.4 to cyclically adjacent layers. The
    last-to-first strip participates in the same swaps and crossing counts.
    With ``allow_y_wrap=False``, scan from the first to the last position
    with every winding fixed at zero.

    - Incremental crossing delta updates on adjacent block swaps (Algorithm 4).
    - One cyclic pass starting from each block's current position.
    - Monotonic parting update per affected strip while crossings do not worsen
      (``after <= before``), keeping outer edge windings in ``{-1, 0, +1}`` and
      inner segment windings at ``0``.
    """
    edges = list(graph.graph.edges)
    winding: Winding = dict.fromkeys(edges, 0)
    stats = Paper54Stats()
    if len(layers) < 2:
        return (
            {layer: list(nodes) for layer, nodes in initial_order.items()},
            winding,
            stats,
        )

    blocks = build_dummy_blocks(graph)
    if any(len(nodes) >= len(layers) for nodes in blocks):
        raise ValueError(
            "global sifting requires original edge spans of at most one horizontal period"
        )
    node_block = {node: block for block, nodes in enumerate(blocks) for node in nodes}
    node_layer = map_node_layers(initial_order)
    block_layers = [{node_layer[node]: node for node in nodes} for nodes in blocks]
    if any(
        len(positions) != len(nodes) for nodes, positions in zip(blocks, block_layers)
    ):
        raise ValueError(
            "global sifting requires at most one vertex per block in each layer"
        )

    sequence = list(
        dict.fromkeys(
            node_block[node] for nodes in initial_order.values() for node in nodes
        )
    )
    rank = {block: i for i, block in enumerate(sequence)}
    order: Layers = {
        layer: sorted(initial_order[layer], key=lambda node: rank[node_block[node]])
        for layer in layers
    }
    strips = edges_by_directed_strip(order, layers, edges)
    if sum(map(len, strips.values())) != len(edges):
        raise ValueError(
            "global sifting requires edges between consecutive cyclic layers"
        )

    if len(sequence) <= 1:
        return order, winding, stats

    dummy = graph.dummy_nodes
    outer_set = {edge for edge in edges if not all(node in dummy for node in edge)}

    layer_index = {layer: i for i, layer in enumerate(layers)}
    prev_layer = {
        layer: layers[(layer_index[layer] - 1) % len(layers)] for layer in layers
    }
    next_layer = {
        layer: layers[(layer_index[layer] + 1) % len(layers)] for layer in layers
    }

    # Precompute block -> strip -> incident edges (both inner and outer).
    block_strip_edges: list[dict[tuple[int, int], list[Edge]]] = [
        defaultdict(list) for _ in blocks
    ]
    block_in_outer: list[dict[tuple[int, int], list[Edge]]] = [
        defaultdict(list) for _ in blocks
    ]
    block_out_outer: list[dict[tuple[int, int], list[Edge]]] = [
        defaultdict(list) for _ in blocks
    ]
    for pair, segments in strips.items():
        for edge in segments:
            u, v = edge
            bu, bv = node_block[u], node_block[v]
            block_strip_edges[bu][pair].append(edge)
            if bv != bu:
                block_strip_edges[bv][pair].append(edge)
            if edge in outer_set:
                block_out_outer[bu][pair].append(edge)
                block_in_outer[bv][pair].append(edge)

    pos: dict[Node, int] = {
        node: idx for nodes in order.values() for idx, node in enumerate(nodes)
    }

    def pair_cross(e1: Edge, e2: Edge) -> int:
        stats.edge_pair_evals += 1
        return crossings_between_edges(e1, e2, pos, pos, winding)

    def pair_cross_integer(e1: Edge, e2: Edge) -> int:
        stats.edge_pair_evals += 1
        left = (pos[e1[0]], pos[e1[1]], winding[e1])
        right = (pos[e2[0]], pos[e2[1]], winding[e2])
        shift, correction = integer_pair_terms(left, right)
        return max(0, (abs(2 * (right[2] - left[2]) + shift) + correction) // 2)

    count_pair = pair_cross_integer if optimize_work else pair_cross
    edge_multiplicity: dict[Edge, int] = Counter(edges) if allow_y_wrap else {}

    def parting_pair_delta(
        pos_e0: int,
        pos_e1: int,
        w_e: int,
        change: int,
        pos_f0: int,
        pos_f1: int,
        w_f: int,
    ) -> int:
        stats.edge_pair_evals += 2
        shift, correction = integer_pair_terms(
            (pos_e0, pos_e1, w_e), (pos_f0, pos_f1, w_f)
        )
        center = 2 * (w_f - w_e) + shift
        return max(0, (abs(center - 2 * change) + correction) // 2) - max(
            0, (abs(center) + correction) // 2
        )

    def parting_delta(edge: Edge, change: int, others: list[Edge]) -> int:
        p0, p1, w = pos[edge[0]], pos[edge[1]], winding[edge]
        delta = 0
        for other in others:
            if other != edge:
                u, v = other
                delta += parting_pair_delta(
                    p0, p1, w, change, pos[u], pos[v], winding[other]
                )
        return delta

    def parting_frontier(
        pair: tuple[int, int],
        change: int,
        incident: list[Edge],
        ptr: int,
    ) -> tuple[Edge, int] | None:
        m = len(incident)
        if ptr < 3 * m:
            edge = incident[ptr % m]
            if change * winding[edge] < 1:
                return edge, parting_delta(edge, change, strips[pair])
        return None

    def block_affected_crossings(block: int) -> int:
        total = 0
        for pair, inc in block_strip_edges[block].items():
            inc_set = set(inc)
            others = [e for e in strips[pair] if e not in inc_set]
            for e1 in inc:
                for e2 in others:
                    total += count_pair(e1, e2)
            for i, e1 in enumerate(inc):
                for e2 in inc[i + 1 :]:
                    total += count_pair(e1, e2)
        return total

    def swap_blocks(
        b1: int, b2: int, active_deltas: _ActiveDeltas | None = None
    ) -> tuple[int, set[tuple[int, int]]]:
        """Swap adjacent blocks b1 (left) and b2 (right) and return crossing delta."""
        shared = block_layers[b1].keys() & block_layers[b2].keys()
        if not shared:
            return 0, set()
        affected_pairs: set[tuple[int, int]] = set()
        for layer in shared:
            affected_pairs.add((prev_layer[layer], layer))
            affected_pairs.add((layer, next_layer[layer]))

        delta = 0
        for pair in affected_pairs:
            e1s = block_strip_edges[b1].get(pair)
            e2s = block_strip_edges[b2].get(pair)
            if e1s and e2s:
                for e1 in e1s:
                    for e2 in e2s:
                        if e1 != e2:
                            delta -= count_pair(e1, e2)
                if active_deltas is not None and (frontiers := active_deltas.get(pair)):
                    # Only endpoint comparisons involving the adjacent block can change.
                    for change, (edge, candidate_delta) in frontiers.items():
                        frontiers[change] = (
                            edge,
                            candidate_delta - parting_delta(edge, change, e2s),
                        )

        for layer in shared:
            n1 = block_layers[b1][layer]
            n2 = block_layers[b2][layer]
            i1, i2 = pos[n1], pos[n2]
            order[layer][i1], order[layer][i2] = n2, n1
            pos[n1], pos[n2] = i2, i1

        for pair in affected_pairs:
            e1s = block_strip_edges[b1].get(pair)
            e2s = block_strip_edges[b2].get(pair)
            if e1s and e2s:
                for e1 in e1s:
                    for e2 in e2s:
                        if e1 != e2:
                            delta += count_pair(e1, e2)
                if active_deltas is not None and (frontiers := active_deltas.get(pair)):
                    for change, (edge, candidate_delta) in frontiers.items():
                        frontiers[change] = (
                            edge,
                            candidate_delta + parting_delta(edge, change, e2s),
                        )
        return delta, affected_pairs

    def move_block_to_front_wrap(block: int) -> int:
        """Move block from the right end of sequence to index 0, shifting outer windings."""
        delta = -block_affected_crossings(block)
        for layer, node in block_layers[block].items():
            idx = pos[node]
            if idx != 0:
                nodes = order[layer]
                nodes.pop(idx)
                nodes.insert(0, node)
                for k, n in enumerate(nodes):
                    pos[n] = k
        # Re-express incident offsets after the moving block crosses the
        # within-layer cut, subject to the permitted single-turn offsets.
        for inc_edges in block_in_outer[block].values():
            for edge in inc_edges:
                winding[edge] = min(1, winding[edge] + 1)
        for out_edges in block_out_outer[block].values():
            for edge in out_edges:
                winding[edge] = max(-1, winding[edge] - 1)
        delta += block_affected_crossings(block)
        return delta

    def move_block_to_index(block: int, cur_idx: int, target_idx: int) -> None:
        """Move block within sequence (without wrap) and update order/pos."""
        while cur_idx > target_idx:
            other = sequence[cur_idx - 1]
            shared = block_layers[block].keys() & block_layers[other].keys()
            for layer in shared:
                n_other = block_layers[other][layer]
                n_block = block_layers[block][layer]
                i1, i2 = pos[n_other], pos[n_block]
                order[layer][i1], order[layer][i2] = n_block, n_other
                pos[n_other], pos[n_block] = i2, i1
            sequence[cur_idx - 1], sequence[cur_idx] = block, other
            cur_idx -= 1
        while cur_idx < target_idx:
            other = sequence[cur_idx + 1]
            shared = block_layers[block].keys() & block_layers[other].keys()
            for layer in shared:
                n_block = block_layers[block][layer]
                n_other = block_layers[other][layer]
                i1, i2 = pos[n_block], pos[n_other]
                order[layer][i1], order[layer][i2] = n_other, n_block
                pos[n_block], pos[n_other] = i2, i1
            sequence[cur_idx], sequence[cur_idx + 1] = other, block
            cur_idx += 1

    total_crossings = count_all_crossings(order, winding, layers, edges)
    n_blocks = len(sequence)

    for _round_index in range(rounds):
        visits = tuple(sequence)
        improved = False
        for block in visits:
            if should_stop is not None and should_stop():
                return order, winding, stats
            if not block_strip_edges[block]:
                continue

            orig_idx = sequence.index(block)
            if not allow_y_wrap:
                cur_delta = 0
                for idx in range(orig_idx, 0, -1):
                    other = sequence[idx - 1]
                    delta, _ = swap_blocks(other, block)
                    cur_delta += delta
                    sequence[idx - 1], sequence[idx] = block, other
                    stats.swap_steps += 1
                cur_idx = 0
                best_idx, best_delta = orig_idx, 0
                for candidate in range(n_blocks):
                    if should_stop is not None and should_stop():
                        move_block_to_index(block, cur_idx, orig_idx)
                        return order, winding, stats
                    if candidate > 0:
                        other = sequence[candidate]
                        delta, _ = swap_blocks(block, other)
                        cur_delta += delta
                        sequence[cur_idx], sequence[candidate] = other, block
                        cur_idx = candidate
                        stats.swap_steps += 1
                    if cur_delta < best_delta:
                        best_idx, best_delta = cur_idx, cur_delta
                move_block_to_index(block, cur_idx, best_idx)
                if best_delta < 0:
                    total_crossings += best_delta
                    improved = True
                continue

            in_strips: list[tuple[tuple[int, int], list[Edge]]] = []
            for pair, inc in block_in_outer[block].items():
                in_strips.append((pair, sorted(inc, key=lambda e: pos[e[0]])))
            out_strips: list[tuple[tuple[int, int], list[Edge]]] = []
            for pair, out in block_out_outer[block].items():
                out_strips.append((pair, sorted(out, key=lambda e: pos[e[1]])))

            orig_w: dict[Edge, int] = {
                edge: winding[edge] for _, inc in in_strips for edge in inc
            }
            for _, out in out_strips:
                for edge in out:
                    orig_w[edge] = winding[edge]

            best_idx = orig_idx
            best_w = orig_w
            best_delta = 0

            # Initialize outer edges at orig_idx for monotonic parting scan:
            # incoming starts at +1 (advances by -1), outgoing starts at -1 (advances by +1).
            cur_delta = -block_affected_crossings(block)
            for _, inc in in_strips:
                for edge in inc:
                    winding[edge] = 1
            for _, out in out_strips:
                for edge in out:
                    winding[edge] = -1
            cur_delta += block_affected_crossings(block)

            active_deltas: _ActiveDeltas = defaultdict(dict)
            scans = (
                (-1, in_strips, {pair: 0 for pair, _ in in_strips}),
                (1, out_strips, {pair: 0 for pair, _ in out_strips}),
            )

            cur_idx = orig_idx
            for step in range(n_blocks):
                if should_stop is not None and should_stop():
                    # Restore last committed state before returning on stop.
                    if cur_idx != orig_idx:
                        move_block_to_index(block, cur_idx, orig_idx)
                    winding.update(orig_w)
                    return order, winding, stats

                changed_strips = None
                if step > 0:
                    if cur_idx < n_blocks - 1:
                        other = sequence[cur_idx + 1]
                        delta, changed_strips = swap_blocks(block, other, active_deltas)
                        cur_delta += delta
                        sequence[cur_idx], sequence[cur_idx + 1] = other, block
                        cur_idx += 1
                        stats.swap_steps += 1
                    else:
                        cur_delta += move_block_to_front_wrap(block)
                        sequence.pop(cur_idx)
                        sequence.insert(0, block)
                        cur_idx = 0
                        stats.wrap_steps += 1

                # Initialize the frontiers at the start and rebuild them after a wrap.
                if changed_strips is None:
                    active_deltas.clear()
                    for change, scan_strips, pointers in scans:
                        for pair, incident in scan_strips:
                            frontier = parting_frontier(
                                pair, change, incident, pointers[pair]
                            )
                            if frontier is not None:
                                active_deltas[pair][change] = frontier

                # Monotonic parting update independently per strip (after <= before).
                for change, scan_strips, pointers in scans:
                    for pair, incident in scan_strips:
                        if (
                            optimize_work
                            and changed_strips is not None
                            and pair not in changed_strips
                        ):
                            continue
                        frontiers = active_deltas[pair]
                        ptr = pointers[pair]
                        while (frontier := frontiers.get(change)) is not None:
                            edge, delta = frontier
                            stats.parting_tests += 1
                            if delta > 0:
                                break

                            old_w = winding[edge]
                            new_w = old_w + change
                            winding[edge] = new_w
                            multiplicity = edge_multiplicity[edge]
                            cur_delta += multiplicity * delta
                            ptr += 1
                            stats.parting_advances += 1

                            if (opposite := frontiers.get(-change)) is not None:
                                other, other_delta = opposite
                                if other == edge:
                                    other_delta = parting_delta(
                                        other, -change, strips[pair]
                                    )
                                else:
                                    args = (
                                        pos[other[0]],
                                        pos[other[1]],
                                        winding[other],
                                        -change,
                                        pos[edge[0]],
                                        pos[edge[1]],
                                    )
                                    other_delta += multiplicity * (
                                        parting_pair_delta(*args, new_w)
                                        - parting_pair_delta(*args, old_w)
                                    )
                                frontiers[-change] = other, other_delta

                            next_frontier = parting_frontier(
                                pair, change, incident, ptr
                            )
                            if next_frontier is None:
                                del frontiers[change]
                            else:
                                frontiers[change] = next_frontier
                        pointers[pair] = ptr

                if cur_delta < best_delta:
                    best_delta = cur_delta
                    best_idx = cur_idx
                    best_w = {
                        edge: winding[edge] for _, inc in in_strips for edge in inc
                    }
                    for _, out in out_strips:
                        for edge in out:
                            best_w[edge] = winding[edge]

            # Commit best state (or restore original if no strict improvement).
            if cur_idx != best_idx:
                move_block_to_index(block, cur_idx, best_idx)
            winding.update(best_w)
            if best_delta < 0:
                total_crossings += best_delta
                improved = True

        stats.rounds_completed += 1
        stats.round_crossings.append(total_crossings)
        if on_round_end is not None:
            on_round_end(_round_index, order, winding, total_crossings)
        if early_exit and not improved:
            break

    return order, winding, stats

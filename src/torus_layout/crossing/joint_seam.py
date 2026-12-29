"""Joint seam and common-turn optimization on cyclic adjacent layer pairs."""

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from heapq import heappop, heappush
from itertools import count, pairwise
from math import inf
from typing import NamedTuple

from ..models import CrossingResult, Edge, Layers, SubdividedGraph
from ..subdivision import build_dummy_blocks
from .seam import seam_score

type _Cost = int | float
type _CostTables = list[list[list[_Cost]]]
type _BlockPair = tuple[int, int]


@dataclass
class JointSeamStats:
    used_astar: bool = False
    exact_optimal: bool = True
    expansions: int = 0
    relaxed_cost: _Cost = inf
    final_cost: _Cost = inf
    uniform_upper_bound: _Cost | None = None
    hit_expansion_limit: bool = False


class _Segment(NamedTuple):
    source: int
    target: int
    winding: int
    internal: bool
    edge: Edge
    direction: int


def _pair_costs(
    graph: SubdividedGraph,
    crossing: CrossingResult,
    layers: list[int],
) -> tuple[list[int], list[list[_Segment]], _CostTables]:
    sizes = [max(1, len(crossing.order[layer])) for layer in layers]
    location = {
        u: (i, rank)
        for i, layer in enumerate(layers)
        for rank, u in enumerate(crossing.order[layer])
    }
    strips: list[list[_Segment]] = [[] for _ in layers]
    dummy = graph.dummy_nodes
    for edge in graph.graph.edges:
        u, v = edge
        i, p = location[u]
        j, q = location[v]
        if i == j or (j - i) % len(layers) not in (1, len(layers) - 1):
            raise ValueError(
                "joint optimization requires cyclic adjacent-layer segments"
            )
        winding = crossing.winding_numbers.get(edge, 0)
        direction = 1
        if j != (i + 1) % len(layers) or (len(layers) == 2 and i == 1):
            i, p, q, winding, direction = j, q, p, -winding, -1
        strips[i].append(
            _Segment(p, q, winding, u in dummy and v in dummy, edge, direction)
        )

    tables = [
        _strip_costs(strip, sizes[i], sizes[(i + 1) % len(layers)])
        for i, strip in enumerate(strips)
    ]
    return sizes, strips, tables


def _adjust_frequency(
    counts: Counter[int],
    frequency_sizes: Counter[int],
    value: int,
    delta: int,
    maximum: int,
) -> int:
    """Update the mode frequency when a single count changes by one."""
    old = counts[value]
    new = old + delta
    if old:
        frequency_sizes[old] -= 1
    if new:
        frequency_sizes[new] += 1
        counts[value] = new
    else:
        del counts[value]
    maximum = max(maximum, new)
    return maximum if maximum == 0 or frequency_sizes[maximum] else maximum - 1


def _strip_costs(
    strip: list[_Segment],
    source_size: int,
    target_size: int,
) -> list[list[_Cost]]:
    # Sweep the target cut. Only segments ending at the crossed rank change.
    events: list[list[tuple[int, int, bool]]] = [[] for _ in range(target_size)]
    for p, q, winding, internal, _, _ in strip:
        events[q].append((p, winding, internal))

    table: list[list[_Cost]] = []
    for a in range(source_size):
        counts: Counter[int] = Counter()
        internal_counts: Counter[int] = Counter()
        for p, _, winding, internal, _, _ in strip:
            value = winding + (p < a)
            counts[value] += 1
            if internal:
                internal_counts[value] += 1
        frequency_sizes = Counter(counts.values())
        maximum = max(counts.values(), default=0)
        row: list[_Cost] = []
        for b, group in enumerate(events):
            if not internal_counts:
                row.append(len(strip) - maximum)
            elif len(internal_counts) == 1:
                row.append(len(strip) - counts[next(iter(internal_counts))])
            else:
                row.append(inf)

            if b + 1 == target_size:
                break
            for p, winding, internal in group:
                value = winding + (p < a)
                maximum = _adjust_frequency(counts, frequency_sizes, value, -1, maximum)
                maximum = _adjust_frequency(
                    counts, frequency_sizes, value - 1, 1, maximum
                )
                if internal:
                    internal_counts[value] -= 1
                    if not internal_counts[value]:
                        del internal_counts[value]
                    internal_counts[value - 1] += 1
        table.append(row)
    return table


def _relaxed_paths(
    sizes: list[int], tables: _CostTables
) -> tuple[_Cost, list[int] | None, list[list[list[_Cost]]]]:
    """Compute the exact remaining cost for each start and partial path."""
    best_cost = inf
    best_gaps: list[int] | None = None
    remaining: list[list[list[_Cost]]] = []
    for start in range(sizes[0]):
        h: list[list[_Cost]] = [[] for _ in sizes]
        h[-1] = [row[start] for row in tables[-1]]
        choices: list[list[int]] = [[] for _ in sizes[:-1]]
        # The original forward DP breaks ties by the end cut, then earlier
        # cuts in reverse order. Rank suffixes in that order to preserve it.
        suffix_rank = list(range(sizes[-1]))
        for i in range(len(sizes) - 2, -1, -1):
            for row in tables[i]:
                cost, _, b = min(
                    (edge_cost + remainder, suffix_rank[b], b)
                    for b, (edge_cost, remainder) in enumerate(zip(row, h[i + 1]))
                )
                h[i].append(cost)
                choices[i].append(b)
            if i > 0:
                ranked_cuts = sorted(
                    range(sizes[i]), key=lambda a: suffix_rank[choices[i][a]]
                )
                suffix_rank = [0] * sizes[i]
                for rank, a in enumerate(ranked_cuts):
                    suffix_rank[a] = rank
        remaining.append(h)
        if h[0][start] < best_cost:
            best_cost = h[0][start]
            best_gaps = [start]
            for cuts in choices:
                best_gaps.append(cuts[best_gaps[-1]])
    return best_cost, best_gaps, remaining


def _cut_pairs(blocks: list[int], gap: int) -> tuple[_BlockPair, ...]:
    return tuple(dict.fromkeys(pairwise(blocks[gap:] + blocks[:gap])))


def _acyclic_block_order(layer_pairs: Iterable[Iterable[_BlockPair]]) -> bool:
    successors: dict[int, list[int]] = defaultdict(list)
    indegree: dict[int, int] = {}
    for pairs in layer_pairs:
        for a, b in pairs:
            successors[a].append(b)
            indegree.setdefault(a, 0)
            indegree[b] = indegree.get(b, 0) + 1
    # Isolated blocks cannot participate in a cycle. Repeated pairs across
    # layers contribute equally to indegree and to the decrements below.
    ready = [block for block, degree in indegree.items() if degree == 0]
    processed = 0
    while ready:
        a = ready.pop()
        processed += 1
        for b in successors.get(a, ()):
            indegree[b] -= 1
            if indegree[b] == 0:
                ready.append(b)
    return processed == len(indegree)


def _uniform_cut(
    blocks_by_layer: list[list[int]], tables: _CostTables
) -> tuple[_Cost, list[int] | None]:
    sorter: TopologicalSorter[int] = TopologicalSorter()
    for blocks in blocks_by_layer:
        for block in blocks:
            sorter.add(block)
        for a, b in pairwise(blocks):
            sorter.add(b, a)
    try:
        sequence = tuple(sorter.static_order())
    except CycleError:
        return inf, None

    layer_count = len(blocks_by_layer)
    if not sequence:
        return 0, [0] * layer_count

    ranks = {block: rank for rank, block in enumerate(sequence)}
    layer_ranks = [[ranks[block] for block in blocks] for blocks in blocks_by_layer]
    layers_of_rank: list[list[int]] = [[] for _ in sequence]
    for i, row in enumerate(layer_ranks):
        for rank in dict.fromkeys(row):
            layers_of_rank[rank].append(i)

    # Every order is a restriction of the current rotation of the global
    # topological order, so the union of its constraints is acyclic.
    # Sweep the cut rank and update only strips adjacent to layers that move.
    ptrs = [0] * layer_count
    gaps = [0] * layer_count
    finite_cost: _Cost = 0
    inf_count = 0
    for s in range(layer_count):
        cost = tables[s][0][0]
        if cost == inf:
            inf_count += 1
        else:
            finite_cost += cost

    best_cost: _Cost = inf if inf_count else finite_cost
    best_gaps: list[int] | None = list(gaps) if inf_count == 0 else None

    for r in range(1, len(sequence)):
        changed = layers_of_rank[r - 1]
        if not changed:
            continue
        affected = {(i - 1) % layer_count for i in changed} | set(changed)
        for s in affected:
            old_cost = tables[s][gaps[s]][gaps[(s + 1) % layer_count]]
            if old_cost == inf:
                inf_count -= 1
            else:
                finite_cost -= old_cost

        for i in changed:
            row = layer_ranks[i]
            p = ptrs[i]
            while p < len(row) and row[p] < r:
                p += 1
            ptrs[i] = p
            gaps[i] = p % len(row)

        for s in affected:
            new_cost = tables[s][gaps[s]][gaps[(s + 1) % layer_count]]
            if new_cost == inf:
                inf_count += 1
            else:
                finite_cost += new_cost

        if inf_count == 0 and finite_cost < best_cost:
            best_cost = finite_cost
            best_gaps = list(gaps)
    return best_cost, best_gaps


def _extend_reachability(
    reach: tuple[int, ...], pairs: tuple[_BlockPair, ...]
) -> tuple[int, ...] | None:
    """Extend strict transitive closure, rejecting any cycle in the batch."""
    if not pairs:
        return reach
    cur = list(reach)
    for a, c in pairs:
        if a == c or (cur[c] >> a) & 1:
            return None
        if (cur[a] >> c) & 1:
            continue
        added = (1 << c) | cur[c]
        bit_a = 1 << a
        cur[a] |= added
        for x, mask in enumerate(cur):
            if mask & bit_a:
                cur[x] = mask | added
    return tuple(cur)


def _search_acyclic_paths(
    blocks_by_layer: list[list[int]],
    tables: _CostTables,
    remaining: list[list[list[_Cost]]],
    stats: JointSeamStats,
    max_expansions: int,
) -> list[int] | None:
    upper, best_gaps = _uniform_cut(blocks_by_layer, tables)
    if best_gaps is not None:
        stats.uniform_upper_bound = upper
    if upper == stats.relaxed_cost:
        stats.final_cost = upper
        return best_gaps

    block_index = {
        block: i
        for i, block in enumerate(
            dict.fromkeys(block for blocks in blocks_by_layer for block in blocks)
        )
    }
    indexed_layers = [
        [block_index[block] for block in blocks] for blocks in blocks_by_layer
    ]
    cut_pairs = [
        [_cut_pairs(blocks, gap) for gap in range(max(1, len(blocks)))]
        for blocks in indexed_layers
    ]
    empty_reach = (0,) * len(block_index)

    stats.used_astar = True
    tie = count()
    pq: list[tuple[_Cost, _Cost, int, int, tuple[int, ...], tuple[int, ...]]] = []
    for start, h in enumerate(remaining):
        if h[0][start] < upper:
            start_reach = _extend_reachability(empty_reach, cut_pairs[0][start])
            if start_reach is not None:
                heappush(pq, (h[0][start], 0, next(tie), start, (start,), start_reach))

    # Paths with identical endpoints can carry different block constraints.
    while pq and stats.expansions < max_expansions:
        f, g, _, start, path, reach = heappop(pq)
        if f >= upper:
            pq.clear()
            break
        stats.expansions += 1
        i = len(path) - 1
        if i == len(tables) - 1:
            upper, best_gaps = f, list(path)
            pq.clear()
            break
        for b, (cost, rem) in enumerate(
            zip(tables[i][path[-1]], remaining[start][i + 1])
        ):
            new_g = g + cost
            new_f = new_g + rem
            if new_f < upper:
                next_reach = _extend_reachability(reach, cut_pairs[i + 1][b])
                if next_reach is not None:
                    heappush(
                        pq, (new_f, new_g, next(tie), start, (*path, b), next_reach)
                    )

    stats.hit_expansion_limit = bool(pq) and stats.expansions >= max_expansions
    stats.exact_optimal = not stats.hit_expansion_limit
    stats.final_cost = upper
    return best_gaps


def optimize_joint_seam(
    graph: SubdividedGraph,
    crossing: CrossingResult,
    *,
    require_acyclic_blocks: bool = True,
    max_expansions: int = 50_000,
) -> CrossingResult | None:
    """Minimize seam segments subject to zero dummy-to-dummy seams.

    The default also requires a feasible unsplit block order. If the search
    reaches its expansion limit, return the best feasible cut found, if any.
    """
    result, _ = optimize_joint_seam_with_stats(
        graph,
        crossing,
        require_acyclic_blocks=require_acyclic_blocks,
        max_expansions=max_expansions,
    )
    return result


def optimize_joint_seam_with_stats(
    graph: SubdividedGraph,
    crossing: CrossingResult,
    *,
    require_acyclic_blocks: bool = True,
    max_expansions: int = 50_000,
) -> tuple[CrossingResult | None, JointSeamStats]:
    stats = JointSeamStats()
    if not graph.graph.edges:
        stats.relaxed_cost = stats.final_cost = 0
        return crossing, stats
    layers = sorted(crossing.order)
    if len(layers) < 2:
        internal, total = seam_score(graph, crossing, True)
        if internal == 0:
            stats.relaxed_cost = stats.final_cost = total
            return crossing, stats
        return None, stats
    start_layer = min(
        range(len(layers)), key=lambda i: max(1, len(crossing.order[layers[i]]))
    )
    layers = layers[start_layer:] + layers[:start_layer]
    sizes, strips, tables = _pair_costs(graph, crossing, layers)
    stats.relaxed_cost, best_gaps, remaining = _relaxed_paths(sizes, tables)
    if best_gaps is None:
        return None, stats

    stats.final_cost = stats.relaxed_cost
    if require_acyclic_blocks:
        block_of = {
            node: block
            for block, nodes in enumerate(build_dummy_blocks(graph))
            for node in nodes
        }
        blocks_by_layer = [
            [block_of[node] for node in crossing.order[layer]] for layer in layers
        ]
        if not _acyclic_block_order(
            _cut_pairs(blocks, gap) for blocks, gap in zip(blocks_by_layer, best_gaps)
        ):
            best_gaps = _search_acyclic_paths(
                blocks_by_layer, tables, remaining, stats, max_expansions
            )
            if best_gaps is None:
                return None, stats

    order: Layers = {}
    winding = dict(crossing.winding_numbers)
    for i, (layer, a) in enumerate(zip(layers, best_gaps)):
        nodes = crossing.order[layer]
        order[layer] = nodes[a:] + nodes[:a]
        b = best_gaps[(i + 1) % len(layers)]
        adjusted = [
            (value + (p < a) - (q < b), internal, edge, direction)
            for p, q, value, internal, edge, direction in strips[i]
        ]
        counts = Counter(value for value, _, _, _ in adjusted)
        required = next((value for value, internal, _, _ in adjusted if internal), None)
        if required is None:
            required = min(
                counts, key=lambda value: (-counts[value], abs(value), value), default=0
            )
        for value, _, edge, direction in adjusted:
            winding[edge] = direction * (value - required)
    return CrossingResult(order, winding), stats

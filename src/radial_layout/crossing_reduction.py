"""Crossing reduction for vertices arranged on concentric circles."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from math import atan2, cos, floor, fsum, hypot, sin, tau
from typing import Hashable, Iterable, TypeAlias

import networkx as nx
import numpy as np

from . import constants
from .dummy_insertion import is_dummy_node, validate_proper_hierarchy

Node: TypeAlias = Hashable
Edge: TypeAlias = tuple[Node, Node]
CROSSING_METHODS = (
    "global-sifting",
    "sifting",
    "cartesian-barycenter",
    "cartesian-median",
)


@dataclass(frozen=True)
class RadialEmbedding:
    order: dict[int, tuple[Node, ...]]
    winding: dict[Edge, int]
    crossings: int


def reduce_crossings(
    layers: Mapping[int, Iterable[Node]],
    edges: Iterable[Edge],
    *,
    rounds: int = constants.DEFAULT_ROUNDS,
    initial_winding: Mapping[Edge, int] | None = None,
    angle_difference: str = "geometric",
    method: str = "global-sifting",
    exclude_center_spokes: bool = False,
) -> RadialEmbedding:
    """Reduce crossings via Bachmaier et al. (2011) or Bachmaier (2007) §IV."""
    if rounds < 1:
        raise ValueError("rounds must be positive")
    if angle_difference not in ("printed", "geometric"):
        raise ValueError("angle_difference must be 'printed' or 'geometric'")
    if method not in CROSSING_METHODS:
        raise ValueError(f"unknown crossing reduction method: {method!r}")
    edge_list = tuple(dict.fromkeys(edges))
    order = {layer: list(nodes) for layer, nodes in sorted(layers.items())}
    node_layers = validate_proper_hierarchy(order, edge_list)
    boundaries = defaultdict(list)
    for edge in edge_list:
        boundaries[node_layers[edge[0]]].append(edge)
    spokes = ()
    if exclude_center_spokes and order and len(order[min(order)]) == 1:
        spokes = tuple(boundaries.pop(min(order), ()))
    swept_edges = (
        edge_list
        if not spokes
        else tuple(edge for band in boundaries.values() for edge in band)
    )
    inner_boundaries = {
        layer: [edge for edge in boundary if _is_inner(edge)]
        for layer, boundary in boundaries.items()
    }
    if initial_winding is not None and (
        initial_winding.keys() - set(edge_list)
        or any(not isinstance(offset, int) for offset in initial_winding.values())
    ):
        raise ValueError("initial_winding must map hierarchy edges to integer offsets")
    if method == "global-sifting" and (len(order) <= 2 or initial_winding is not None):
        method = "sifting"

    def score_boundary(layer, layer_order, offsets):
        positions = {
            node: index
            for level in (layer, layer + 1)
            for index, node in enumerate(layer_order[level])
        }
        return (
            _count_boundary(inner_boundaries[layer], positions, offsets),
            _count_boundary(boundaries[layer], positions, offsets),
        )

    def total_score(scores):
        return (
            sum(inner for inner, _ in scores.values()),
            sum(total for _, total in scores.values()),
        )

    if method == "global-sifting":
        seed = reduce_crossings(
            order,
            edge_list,
            rounds=rounds,
            method="cartesian-barycenter",
            exclude_center_spokes=exclude_center_spokes,
        )
        best = _copy_order(seed.order)
        best_winding = seed.winding.copy()
        scores = {
            layer: score_boundary(layer, best, best_winding) for layer in boundaries
        }
        best_score = total_score(scores)
        if best_score[0] == 0 and best_score[1] > 0:
            _global_radial_sifting(best, swept_edges, best_winding, rounds=rounds)
            for spoke in spokes:
                best_winding[spoke] = 0
        for layer, boundary in sorted(boundaries.items()):
            if len(best[layer + 1]) == 1:
                for edge in boundary:
                    best_winding[edge] = 0
            else:
                balance_level_rotation(
                    best,
                    best_winding,
                    layer + 1,
                    boundary,
                    boundaries.get(layer + 1, ()),
                    angle_difference=angle_difference,
                )
        frozen = {layer: tuple(nodes) for layer, nodes in best.items()}
        final_crossings = count_crossings(frozen, edge_list, best_winding)
        return RadialEmbedding(frozen, best_winding, final_crossings)

    winding = {
        edge: 0 if initial_winding is None else initial_winding.get(edge, 0)
        for edge in edge_list
    }
    winding.update(dict.fromkeys(spokes, 0))
    if method != "sifting" and initial_winding is None:
        winding.update(assign_winding_numbers(order, swept_edges))

    def sweep_boundary(fixed, free, boundary, offsets):
        if method == "sifting":
            _sift_boundary(
                fixed, free, boundary, offsets, inner_weight=len(swept_edges)
            )
        else:
            _cartesian_boundary(fixed, free, boundary, offsets, method)

    scores = {layer: score_boundary(layer, order, winding) for layer in boundaries}
    if any(inner for inner, _ in scores.values()):
        _order_dummy_chains(order, inner_boundaries)
        if method != "sifting":
            winding.update(assign_winding_numbers(order, swept_edges))
        scores = {layer: score_boundary(layer, order, winding) for layer in boundaries}
    best = _copy_order(order)
    best_winding = winding.copy()
    best_score = total_score(scores)
    best_scores = scores.copy()
    restart_order = (
        _copy_order(order)
        if method == "sifting" and initial_winding is None and len(order) > 2
        else None
    )
    for round_index in range(rounds):
        before_round = best_score
        for downward in (True,) if len(order) == 2 else (True, False):
            dirty = set()
            levels = sorted(boundaries, reverse=not downward)
            for layer in levels:
                free_layer = layer + 1 if downward else layer
                previous_order = tuple(order[free_layer])
                previous_winding = [winding[edge] for edge in boundaries[layer]]
                if downward:
                    sweep_boundary(
                        order[layer], order[layer + 1], boundaries[layer], winding
                    )
                else:
                    reversed_edges = [(v, u) for u, v in boundaries[layer]]
                    reversed_winding = {
                        (v, u): -winding[u, v] for u, v in boundaries[layer]
                    }
                    sweep_boundary(
                        order[layer + 1], order[layer], reversed_edges, reversed_winding
                    )
                    winding.update(
                        {(v, u): -offset for (u, v), offset in reversed_winding.items()}
                    )
                if tuple(order[free_layer]) != previous_order:
                    dirty.update((free_layer - 1, free_layer))
                if any(
                    winding[edge] != old
                    for edge, old in zip(boundaries[layer], previous_winding)
                ):
                    dirty.add(layer)
            if method != "sifting":
                winding.update(assign_winding_numbers(order, swept_edges))
                dirty.update(boundaries)
            for layer in dirty & boundaries.keys():
                scores[layer] = score_boundary(layer, order, winding)
            current = total_score(scores)
            if current < best_score:
                best, best_winding, best_score = (
                    _copy_order(order),
                    winding.copy(),
                    current,
                )
                best_scores = scores.copy()
        if best_score == (0, 0):
            break
        if best_score == before_round:
            if restart_order is None or round_index + 1 == rounds:
                break
            # A two-sided sweep can stall even though another embedding is
            # substantially better. Try the other §IV heuristics as seeds
            # once, keeping the same preference for noncrossing inner chains.
            for seed_method in ("cartesian-barycenter", "cartesian-median"):
                seed = reduce_crossings(
                    restart_order,
                    edge_list,
                    rounds=rounds,
                    method=seed_method,
                    exclude_center_spokes=exclude_center_spokes,
                )
                seed_scores = {
                    layer: score_boundary(layer, seed.order, seed.winding)
                    for layer in boundaries
                }
                seed_score = total_score(seed_scores)
                if seed_score < best_score:
                    best = _copy_order(seed.order)
                    best_winding, best_score, best_scores = (
                        seed.winding,
                        seed_score,
                        seed_scores,
                    )
            restart_order = None
            if best_score == before_round:
                break
        order, winding, scores = (
            _copy_order(best),
            best_winding.copy(),
            best_scores.copy(),
        )

    # Apply the two-level postprocessing along the hierarchy, inner to outer.
    if method == "sifting":
        for layer, boundary in sorted(boundaries.items()):
            if len(best[layer + 1]) == 1:
                for edge in boundary:
                    best_winding[edge] = 0
            else:
                balance_level_rotation(
                    best,
                    best_winding,
                    layer + 1,
                    boundary,
                    boundaries.get(layer + 1, ()),
                    angle_difference=angle_difference,
                )

    frozen = {layer: tuple(nodes) for layer, nodes in best.items()}
    final_crossings = count_crossings(frozen, edge_list, best_winding)
    return RadialEmbedding(frozen, best_winding, final_crossings)


def _order_dummy_chains(order, inner_boundaries):
    """Seed a conflict-free order for callers supplying reordered dummy nodes."""
    predecessors = {}
    successors = set()
    for boundary in inner_boundaries.values():
        for u, v in boundary:
            if u in successors or v in predecessors:
                raise ValueError(
                    "inner segments must form vertex-disjoint dummy chains"
                )
            successors.add(u)
            predecessors[v] = u

    chain_order = {}
    for layer, nodes in order.items():
        for node in nodes:
            if is_dummy_node(node):
                chain_order[node] = (
                    chain_order[predecessors[node]]
                    if node in predecessors
                    else len(chain_order)
                )
        dummies = iter(
            sorted(
                (node for node in nodes if node in chain_order),
                key=chain_order.__getitem__,
            )
        )
        order[layer] = [
            next(dummies) if node in chain_order else node for node in nodes
        ]


def rotate_level(order, winding, layer, steps, incoming, outgoing):
    """Move the ray clockwise by steps, preserving the radial embedding."""
    nodes = order[layer]
    if not nodes or not steps:
        return
    size = len(nodes)
    turns, split = divmod(steps, size)
    moved = set(nodes[:split])
    order[layer] = nodes[split:] + nodes[:split]
    for edge in incoming:
        winding[edge] -= turns + (edge[1] in moved)
    for edge in outgoing:
        winding[edge] += turns + (edge[0] in moved)


def balance_level_rotation(
    order, winding, level, incoming, outgoing, *, angle_difference="geometric"
):
    """Balance a band using Algorithm 2 or the signed span in Eq. (4)."""
    fixed, free = order[level - 1], order[level]
    fixed_pos = {node: i for i, node in enumerate(fixed)}
    free_pos = {node: i for i, node in enumerate(free)}
    if angle_difference not in ("printed", "geometric"):
        raise ValueError("angle_difference must be 'printed' or 'geometric'")
    # A clockwise rotation by k slots subtracts k / len(free) from each
    # signed span in Eq. (4). Round the mean to the nearest such rotation.
    sign = 1 if angle_difference == "geometric" else -1
    span = sum(
        sign * (Fraction(free_pos[v], len(free)) - Fraction(fixed_pos[u], len(fixed)))
        + winding[u, v]
        for u, v in incoming
    )
    rotation = floor(span * len(free) / len(incoming) + Fraction(1, 2))
    rotate_level(order, winding, level, rotation, incoming, outgoing)


def _is_inner(edge):
    return all(is_dummy_node(node) for node in edge)


def _sift_boundary(fixed, free, edges, winding, *, inner_weight=None):
    """One round of Algorithm 1, with the §5.1.1 inner crossing weight."""
    fixed_pos = {node: i for i, node in enumerate(fixed)}
    moving_pos = {node: i for i, node in enumerate(free)}
    incident = defaultdict(list)
    for edge in edges:
        incident[edge[1]].append(edge)
    inner = {edge for edge in edges if _is_inner(edge)}
    if inner_weight is None:
        inner_weight = len(edges)

    def crossings(first, second):
        count = _crossings_from_signs(
            _sign(fixed_pos[second[0]] - fixed_pos[first[0]]),
            _sign(moving_pos[second[1]] - moving_pos[first[1]]),
            winding[second] - winding[first],
        )
        return count * inner_weight if first in inner and second in inner else count

    if len(free) <= 1:
        for edge in edges:
            winding[edge] = 0
        return

    for node in tuple(free):
        moving = sorted(incident[node], key=lambda edge: fixed_pos[edge[0]])
        if not moving:
            continue
        free.remove(node)
        free.insert(0, node)
        moving_pos.update((member, i) for i, member in enumerate(free))
        for edge in moving:
            winding[edge] = 1
        best_position = 0
        best_offsets = [1] * len(moving)
        best_change = change = 0
        parting = 0

        for position in range(len(free) - 1):
            while parting < 2 * len(moving):
                edge = moving[parting % len(moving)]
                before = sum(crossings(edge, other) for other in edges if other != edge)
                winding[edge] -= 1
                after = sum(crossings(edge, other) for other in edges if other != edge)
                if after > before:
                    winding[edge] += 1
                    break
                change += after - before
                parting += 1

            if position == 0 or change < best_change:
                best_position, best_change = position, change
                best_offsets = [winding[edge] for edge in moving]
            if position + 1 < len(free):
                successor = free[position + 1]
                change -= sum(
                    crossings(a, b) for a in moving for b in incident[successor]
                )
                free[position], free[position + 1] = successor, node
                moving_pos[successor], moving_pos[node] = position, position + 1
                change += sum(
                    crossings(a, b) for a in moving for b in incident[successor]
                )

        free.remove(node)
        free.insert(best_position, node)
        moving_pos.update((member, i) for i, member in enumerate(free))
        winding.update(zip(moving, best_offsets))


def _cartesian_boundary(fixed, free, edges, winding, method):
    """Apply the one-sided Cartesian barycenter or median of §IV-B/C."""
    polar = {node: tau * i / len(fixed) for i, node in enumerate(fixed)}
    locations = {node: (cos(theta), sin(theta)) for node, theta in polar.items()}
    neighbors = defaultdict(list)
    for u, v in edges:
        neighbors[v].append(locations[u])

    new_angles = {}
    for i, v in enumerate(free):
        if not neighbors[v]:
            continue
        xs, ys = zip(*neighbors[v])
        if method == "cartesian-median":
            x, y = float(np.median(xs)), float(np.median(ys))
        else:
            x, y = fsum(xs) / len(xs), fsum(ys) / len(ys)
        if hypot(x, y) <= 1e-15:
            new_angles[v] = tau * i / len(free)
        else:
            new_angles[v] = atan2(0.0 if abs(y) <= 1e-15 else y, x) % tau
    active = iter(sorted(new_angles, key=new_angles.__getitem__))
    free[:] = [next(active) if v in new_angles else v for v in free]
    winding.update(assign_winding_numbers({0: fixed, 1: free}, edges))


def assign_winding_numbers(
    order: Mapping[int, Iterable[Node]], edges: Iterable[Edge]
) -> dict[Edge, int]:
    """Choose the shortest angular route (-1, 0, or +1) for each segment."""

    normalized = {layer: tuple(nodes) for layer, nodes in order.items()}
    locations = {
        node: (layer, index, len(nodes))
        for layer, nodes in normalized.items()
        for index, node in enumerate(nodes)
    }
    winding: dict[Edge, int] = {}
    for edge in edges:
        source, target = edge
        source_layer, source_index, source_count = locations[source]
        target_layer, target_index, target_count = locations[target]
        if target_layer != source_layer + 1:
            raise ValueError("winding assignment requires a proper hierarchy")
        twice_difference = 2 * (
            target_index * source_count - source_index * target_count
        )
        denominator = source_count * target_count
        winding[edge] = (
            -1
            if twice_difference > denominator
            else 1
            if twice_difference < -denominator
            else 0
        )
    return winding


def count_crossings(
    order: Mapping[int, Iterable[Node]],
    edges: Iterable[Edge],
    winding: Mapping[Edge, int] | None = None,
) -> int:
    """Count radial crossings, with zero offsets for an initial order."""

    normalized = {layer: tuple(nodes) for layer, nodes in order.items()}
    edge_list = tuple(dict.fromkeys(edges))
    node_layers = validate_proper_hierarchy(normalized, edge_list)
    if winding is None:
        winding = dict.fromkeys(edge_list, 0)
    positions = {
        node: index for nodes in normalized.values() for index, node in enumerate(nodes)
    }
    by_boundary: dict[int, list[Edge]] = defaultdict(list)
    for edge in edge_list:
        by_boundary[node_layers[edge[0]]].append(edge)

    return sum(
        _count_boundary(edges, positions, winding) for edges in by_boundary.values()
    )


def _count_boundary(edges, positions, winding):
    return sum(
        _pair_crossings(first, second, positions, winding)
        for index, first in enumerate(edges)
        for second in edges[index + 1 :]
    )


def _pair_crossings(
    first: Edge,
    second: Edge,
    positions: dict[Node, int],
    winding: Mapping[Edge, int],
) -> int:
    source_sign = _sign(positions[second[0]] - positions[first[0]])
    target_sign = _sign(positions[second[1]] - positions[first[1]])
    winding_delta = winding[second] - winding[first]
    return _crossings_from_signs(source_sign, target_sign, winding_delta)


def _crossings_from_signs(source_sign: int, target_sign: int, delta: int) -> int:
    return max(
        0,
        (
            abs(2 * delta + target_sign - source_sign)
            + abs(source_sign)
            + abs(target_sign)
            - 2
        )
        // 2,
    )


def tighten_band_windings(
    order_u: Iterable[Node],
    order_v: Iterable[Node],
    band_edges: Iterable[Edge],
    winding: dict[Edge, int],
    *,
    angles: Mapping[Node, float] | None = None,
    allow_crossing_reduction: bool = True,
    max_abs_winding: int | None = None,
) -> None:
    """Shorten non-inner spirals by ±1 turn when crossings do not increase."""
    u_list, v_list = tuple(order_u), tuple(order_v)
    nu, nv = len(u_list), len(v_list)
    if not nu or not nv:
        return
    edge_list = tuple(band_edges)
    pos = {node: i for i, node in enumerate(u_list)}
    pos.update({node: i for i, node in enumerate(v_list)})

    def span_of(u: Node, v: Node, offset: int) -> float:
        if angles is not None:
            return abs((angles[v] - angles[u] + tau * offset) / tau)
        return abs(pos[v] / nv - pos[u] / nu + offset)

    changed = True
    while changed:
        changed = False
        for edge in edge_list:
            u, v = edge
            if _is_inner(edge):
                continue
            w = winding[edge]
            if max_abs_winding is not None and abs(w) > max_abs_winding:
                continue
            best_w = w
            best_span = span_of(u, v, w)
            best_dx = 0
            cur_x = sum(
                _pair_crossings(edge, other, pos, winding)
                for other in edge_list
                if other != edge
            )
            for dw in (-1, 1):
                cand_w = w + dw
                span1 = span_of(u, v, cand_w)
                winding[edge] = cand_w
                cand_x = sum(
                    _pair_crossings(edge, other, pos, winding)
                    for other in edge_list
                    if other != edge
                )
                dx = cand_x - cur_x
                if (allow_crossing_reduction and dx < best_dx) or (
                    dx == best_dx and span1 < best_span - 1e-9
                ):
                    best_w, best_span, best_dx = cand_w, span1, dx
            winding[edge] = best_w
            if best_w != w:
                changed = True


def _global_radial_sifting(
    order: dict[int, list[Node]],
    edges: Iterable[Edge],
    winding: dict[Edge, int],
    *,
    rounds: int,
) -> None:
    """Apply incremental multi-level block sifting (Bachmaier et al. 2010)."""
    edge_list = tuple(edges)
    if not order or not edge_list:
        return
    work_order = _copy_order(order)
    work_winding = winding.copy()
    node_layers = {node: level for level, nodes in work_order.items() for node in nodes}
    first = min(work_order)
    at_center = len(work_order[first]) == 1

    bands: dict[int, list[Edge]] = defaultdict(list)
    inner_by_level: dict[int, list[Edge]] = defaultdict(list)
    next_dummy: dict[Node, Node] = {}
    prev_dummy: dict[Node, Node] = {}
    for edge in edge_list:
        u, v = edge
        bands[node_layers[u]].append(edge)
        if _is_inner(edge):
            inner_by_level[node_layers[v]].append(edge)
            next_dummy[u] = v
            prev_dummy[v] = u

    for level, nodes in work_order.items():
        if len(nodes) == 1:
            for edge in bands.get(level - 1, ()):
                work_winding[edge] = 0
            for edge in bands.get(level, ()):
                work_winding[edge] = 0

    # Ensure every inner segment has winding 0 before building the global block order.
    for level in sorted(inner_by_level):
        common = min(work_winding[edge] for edge in inner_by_level[level])
        for edge in bands[level - 1]:
            work_winding[edge] -= common
    for level in sorted(inner_by_level):
        inner = inner_by_level[level]
        if any(work_winding[edge] > 1 or work_winding[edge] < 0 for edge in inner):
            common = min(work_winding[edge] for edge in inner)
            for edge in bands[level - 1]:
                work_winding[edge] -= common
        wraps = {edge[1] for edge in inner if work_winding[edge] == 1}
        if wraps:
            steps = max(
                i + 1 for i, node in enumerate(work_order[level]) if node in wraps
            )
            rotate_level(
                work_order, work_winding, level, steps, bands[level - 1], bands[level]
            )

    blocks: list[tuple[Node, ...]] = []
    seen: set[Node] = set()
    for level, nodes in sorted(work_order.items()):
        if at_center and level == first:
            continue
        for node in nodes:
            if node in seen:
                continue
            if not is_dummy_node(node):
                blocks.append((node,))
                seen.add(node)
            elif node not in prev_dummy:
                chain = [node]
                seen.add(node)
                current = node
                while current in next_dummy:
                    current = next_dummy[current]
                    chain.append(current)
                    seen.add(current)
                blocks.append(tuple(chain))
    if len(blocks) <= 1:
        return

    node_to_block = {
        node: index for index, block in enumerate(blocks) for node in block
    }
    precedence = nx.DiGraph()
    precedence.add_nodes_from(range(len(blocks)))
    for level, nodes in sorted(work_order.items()):
        if at_center and level == first:
            continue
        for left, right in zip(nodes, nodes[1:]):
            precedence.add_edge(node_to_block[left], node_to_block[right])
    try:
        block_order = list(nx.topological_sort(precedence))
    except nx.NetworkXUnfeasible:
        # Bachmaier et al. (2011) §3.1: when cyclic level orderings produce a
        # precedence cycle across layers, build a consistent initial block order
        # from average normalized in-layer positions and align all layers to it.
        norm_pos = {}
        for level, nodes in work_order.items():
            size = max(1, len(nodes))
            for idx, node in enumerate(nodes):
                norm_pos[node] = (idx + 0.5) / size
        block_order = sorted(
            range(len(blocks)),
            key=lambda bi: (sum(norm_pos[n] for n in blocks[bi]) / len(blocks[bi]), bi),
        )
        block_rank = {bi: idx for idx, bi in enumerate(block_order)}
        for level in work_order:
            if at_center and level == first:
                continue
            work_order[level].sort(key=lambda node: block_rank[node_to_block[node]])
        for edge in edge_list:
            if _is_inner(edge):
                work_winding[edge] = 0

    block_layer_node = [{node_layers[node]: node for node in block} for block in blocks]
    block_band_edges: list[dict[int, list[Edge]]] = [defaultdict(list) for _ in blocks]
    block_in: list[list[tuple[int, Edge]]] = [[] for _ in blocks]
    block_out: list[list[tuple[int, Edge]]] = [[] for _ in blocks]
    for level, band_edges in bands.items():
        if at_center and level == first:
            continue
        for edge in band_edges:
            u, v = edge
            bu, bv = node_to_block[u], node_to_block[v]
            block_band_edges[bu][level].append(edge)
            if bv != bu:
                block_band_edges[bv][level].append(edge)
                block_out[bu].append((level, edge))
                block_in[bv].append((level, edge))

    pos = {
        node: index for nodes in work_order.values() for index, node in enumerate(nodes)
    }

    def swap_blocks(b1: int, b2: int) -> int:
        shared = block_layer_node[b1].keys() & block_layer_node[b2].keys()
        if not shared:
            return 0
        affected: set[int] = set()
        for level in shared:
            if not (at_center and level - 1 == first) and (level - 1) in bands:
                affected.add(level - 1)
            if level in bands:
                affected.add(level)
        delta = 0
        for band_level in affected:
            e1s = block_band_edges[b1].get(band_level)
            e2s = block_band_edges[b2].get(band_level)
            if e1s and e2s:
                for e1 in e1s:
                    for e2 in e2s:
                        delta -= _pair_crossings(e1, e2, pos, work_winding)
        for level in shared:
            n1, n2 = block_layer_node[b1][level], block_layer_node[b2][level]
            i1, i2 = pos[n1], pos[n2]
            work_order[level][i1], work_order[level][i2] = n2, n1
            pos[n1], pos[n2] = i2, i1
        for band_level in affected:
            e1s = block_band_edges[b1].get(band_level)
            e2s = block_band_edges[b2].get(band_level)
            if e1s and e2s:
                for e1 in e1s:
                    for e2 in e2s:
                        delta += _pair_crossings(e1, e2, pos, work_winding)
        return delta

    def move_block(bi: int, cur_idx: int, target_idx: int) -> int:
        delta = 0
        while cur_idx > target_idx:
            other = block_order[cur_idx - 1]
            delta += swap_blocks(other, bi)
            block_order[cur_idx - 1], block_order[cur_idx] = bi, other
            cur_idx -= 1
        while cur_idx < target_idx:
            other = block_order[cur_idx + 1]
            delta += swap_blocks(bi, other)
            block_order[cur_idx], block_order[cur_idx + 1] = other, bi
            cur_idx += 1
        return delta

    n_blocks = len(block_order)
    for _ in range(rounds):
        improved = False
        rank_in_order = {bi: index for index, bi in enumerate(block_order)}
        sift_list = sorted(
            range(len(blocks)),
            key=lambda bi: (
                -(len(block_in[bi]) + len(block_out[bi])),
                rank_in_order[bi],
            ),
        )
        for bi in sift_list:
            inc_in = block_in[bi]
            inc_out = block_out[bi]
            if not inc_in and not inc_out:
                continue
            if (
                len(blocks[bi]) == 1
                and len(work_order[node_layers[blocks[bi][0]]]) == 1
            ):
                continue
            inc_in_sorted = sorted(inc_in, key=lambda item: pos[item[1][0]])
            inc_out_sorted = sorted(inc_out, key=lambda item: pos[item[1][1]])
            in_layer = node_layers[blocks[bi][0]]
            out_layer = node_layers[blocks[bi][-1]]

            orig_idx = block_order.index(bi)
            orig_w = {
                edge: work_winding[edge] for _, edge in inc_in_sorted + inc_out_sorted
            }
            best_idx = orig_idx
            best_w = orig_w.copy()
            best_delta = 0
            best_abs_w = sum(abs(v) for v in orig_w.values())

            cur_delta = move_block(bi, orig_idx, 0)
            for level, edge in inc_in_sorted:
                band = bands[level]
                cur_delta -= sum(
                    _pair_crossings(edge, o, pos, work_winding)
                    for o in band
                    if o != edge
                )
                work_winding[edge] = 1
                cur_delta += sum(
                    _pair_crossings(edge, o, pos, work_winding)
                    for o in band
                    if o != edge
                )
            for level, edge in inc_out_sorted:
                band = bands[level]
                cur_delta -= sum(
                    _pair_crossings(edge, o, pos, work_winding)
                    for o in band
                    if o != edge
                )
                work_winding[edge] = -1
                cur_delta += sum(
                    _pair_crossings(edge, o, pos, work_winding)
                    for o in band
                    if o != edge
                )

            part_in = 0
            part_out = 0
            moved_in = moved_out = True
            for idx in range(n_blocks):
                if moved_in:
                    while part_in < 2 * len(inc_in_sorted):
                        level, edge = inc_in_sorted[part_in % len(inc_in_sorted)]
                        band = bands[level]
                        before = sum(
                            _pair_crossings(edge, o, pos, work_winding)
                            for o in band
                            if o != edge
                        )
                        work_winding[edge] -= 1
                        after = sum(
                            _pair_crossings(edge, o, pos, work_winding)
                            for o in band
                            if o != edge
                        )
                        if after > before:
                            work_winding[edge] += 1
                            break
                        cur_delta += after - before
                        part_in += 1
                if moved_out:
                    while part_out < 2 * len(inc_out_sorted):
                        level, edge = inc_out_sorted[part_out % len(inc_out_sorted)]
                        band = bands[level]
                        before = sum(
                            _pair_crossings(edge, o, pos, work_winding)
                            for o in band
                            if o != edge
                        )
                        work_winding[edge] += 1
                        after = sum(
                            _pair_crossings(edge, o, pos, work_winding)
                            for o in band
                            if o != edge
                        )
                        if after > before:
                            work_winding[edge] -= 1
                            break
                        cur_delta += after - before
                        part_out += 1

                cur_abs_w = sum(
                    abs(work_winding[edge])
                    for _, edge in inc_in_sorted + inc_out_sorted
                )
                if cur_delta < best_delta or (
                    cur_delta == best_delta and cur_abs_w < best_abs_w
                ):
                    best_delta = cur_delta
                    best_idx = idx
                    best_abs_w = cur_abs_w
                    best_w = {
                        edge: work_winding[edge]
                        for _, edge in inc_in_sorted + inc_out_sorted
                    }

                if idx + 1 < n_blocks:
                    other = block_order[idx + 1]
                    moved_in = in_layer in block_layer_node[other]
                    moved_out = out_layer in block_layer_node[other]
                    cur_delta += swap_blocks(bi, other)
                    block_order[idx], block_order[idx + 1] = other, bi

            move_block(bi, n_blocks - 1, best_idx)
            work_winding.update(best_w)
            if best_delta < 0:
                improved = True
        if not improved:
            break

    work_score = (
        count_crossings(work_order, edge_list, work_winding),
        sum(abs(work_winding[edge]) for edge in edge_list if not _is_inner(edge)),
    )
    orig_score = (
        count_crossings(order, edge_list, winding),
        sum(abs(winding[edge]) for edge in edge_list if not _is_inner(edge)),
    )
    if work_score <= orig_score:
        for level, nodes in work_order.items():
            order[level] = nodes
        winding.update(work_winding)


def _copy_order(order: Mapping[int, Iterable[Node]]) -> dict[int, list[Node]]:
    return {layer: list(nodes) for layer, nodes in order.items()}


def _sign(value: int) -> int:
    return (value > 0) - (value < 0)

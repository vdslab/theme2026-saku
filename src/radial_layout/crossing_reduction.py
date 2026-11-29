"""Crossing reduction for vertices arranged on concentric circles."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from math import atan2, cos, floor, fsum, hypot, sin, tau
from typing import Hashable, Iterable, TypeAlias

import numpy as np

from . import constants
from .dummy_insertion import is_dummy_node, validate_proper_hierarchy

Node: TypeAlias = Hashable
Edge: TypeAlias = tuple[Node, Node]
CROSSING_METHODS = ("sifting", "cartesian-barycenter", "cartesian-median")


@dataclass(frozen=True)
class RadialEmbedding:
    order: dict[int, tuple[Node, ...]]
    winding: dict[Edge, int]
    crossings: int


def reduce_crossings(
    layers: dict[int, Iterable[Node]],
    edges: Iterable[Edge],
    *,
    rounds: int = constants.DEFAULT_ROUNDS,
    initial_winding: Mapping[Edge, int] | None = None,
    angle_difference: str = "geometric",
    method: str = "sifting",
    exclude_center_spokes: bool = False,
) -> RadialEmbedding:
    """Apply Bachmaier (2007) §4.4 to consecutive pairs of levels."""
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
    swept_edges = edge_list if not spokes else tuple(edge for band in boundaries.values() for edge in band)
    inner_boundaries = {layer: [edge for edge in boundary if _is_inner(edge)]
                        for layer, boundary in boundaries.items()}
    if initial_winding is not None and (
        initial_winding.keys() - set(edge_list)
        or any(not isinstance(offset, int) for offset in initial_winding.values())
    ):
        raise ValueError("initial_winding must map hierarchy edges to integer offsets")
    winding = {edge: 0 if initial_winding is None else initial_winding.get(edge, 0) for edge in edge_list}
    winding.update(dict.fromkeys(spokes, 0))
    if method != "sifting" and initial_winding is None:
        winding.update(assign_winding_numbers(order, swept_edges))

    def sweep_boundary(fixed, free, boundary, offsets):
        if method == "sifting":
            _sift_boundary(fixed, free, boundary, offsets, inner_weight=len(swept_edges))
        else:
            _cartesian_boundary(fixed, free, boundary, offsets, method)

    def score_boundary(layer, layer_order, offsets):
        positions = {node: index for level in (layer, layer + 1)
                     for index, node in enumerate(layer_order[level])}
        return (
            _count_boundary(inner_boundaries[layer], positions, offsets),
            _count_boundary(boundaries[layer], positions, offsets),
        )

    def total_score(scores):
        return (sum(inner for inner, _ in scores.values()), sum(total for _, total in scores.values()))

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
        _copy_order(order) if method == "sifting" and initial_winding is None and len(order) > 2 else None
    )
    for round_index in range(rounds):
        before_round = best_score
        for downward in ((True,) if len(order) == 2 else (True, False)):
            dirty = set()
            levels = sorted(boundaries, reverse=not downward)
            for layer in levels:
                free_layer = layer + 1 if downward else layer
                previous_order = tuple(order[free_layer])
                previous_winding = [winding[edge] for edge in boundaries[layer]]
                if downward:
                    sweep_boundary(order[layer], order[layer + 1], boundaries[layer], winding)
                else:
                    reversed_edges = [(v, u) for u, v in boundaries[layer]]
                    reversed_winding = {(v, u): -winding[u, v] for u, v in boundaries[layer]}
                    sweep_boundary(order[layer + 1], order[layer], reversed_edges, reversed_winding)
                    winding.update({(v, u): -offset for (u, v), offset in reversed_winding.items()})
                if tuple(order[free_layer]) != previous_order:
                    dirty.update((free_layer - 1, free_layer))
                if any(winding[edge] != old for edge, old in zip(boundaries[layer], previous_winding)):
                    dirty.add(layer)
            if method != "sifting":
                winding.update(assign_winding_numbers(order, swept_edges))
                dirty.update(boundaries)
            for layer in dirty & boundaries.keys():
                scores[layer] = score_boundary(layer, order, winding)
            current = total_score(scores)
            if current < best_score:
                best, best_winding, best_score = _copy_order(order), winding.copy(), current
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
                    restart_order, edge_list, rounds=rounds, method=seed_method,
                    exclude_center_spokes=exclude_center_spokes,
                )
                seed_scores = {layer: score_boundary(layer, seed.order, seed.winding) for layer in boundaries}
                seed_score = total_score(seed_scores)
                if seed_score < best_score:
                    best = _copy_order(seed.order)
                    best_winding, best_score, best_scores = seed.winding, seed_score, seed_scores
            restart_order = None
            if best_score == before_round:
                break
        order, winding, scores = _copy_order(best), best_winding.copy(), best_scores.copy()

    # Apply the two-level postprocessing along the hierarchy, inner to outer.
    if method == "sifting":
        for layer, boundary in sorted(boundaries.items()):
            if len(best[layer + 1]) == 1:
                for edge in boundary:
                    best_winding[edge] = 0
            else:
                balance_level_rotation(
                    best, best_winding, layer + 1, boundary, boundaries.get(layer + 1, ()),
                    angle_difference=angle_difference,
                )

    if method == "sifting" and angle_difference == "geometric" and initial_winding is None:
        first_layer = min(best) if best else 0
        for layer, boundary in sorted(boundaries.items()):
            if (layer == first_layer and len(best[layer]) == 1) or len(best[layer + 1]) == 1:
                continue
            tighten_band_windings(
                best[layer], best[layer + 1], boundary, best_winding, allow_crossing_reduction=True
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
                raise ValueError("inner segments must form vertex-disjoint dummy chains")
            successors.add(u)
            predecessors[v] = u

    chain_order = {}
    for layer, nodes in order.items():
        for node in nodes:
            if is_dummy_node(node):
                chain_order[node] = (
                    chain_order[predecessors[node]] if node in predecessors else len(chain_order)
                )
        dummies = iter(sorted((node for node in nodes if node in chain_order), key=chain_order.__getitem__))
        order[layer] = [next(dummies) if node in chain_order else node for node in nodes]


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


def balance_level_rotation(order, winding, level, incoming, outgoing, *, angle_difference="geometric"):
    """Balance a band using Algorithm 2 or the signed span in Eq. (4)."""
    fixed, free = order[level - 1], order[level]
    fixed_pos = {node: i for i, node in enumerate(fixed)}
    free_pos = {node: i for i, node in enumerate(free)}
    if angle_difference not in ("printed", "geometric"):
        raise ValueError("angle_difference must be 'printed' or 'geometric'")
    # A clockwise rotation by k slots subtracts k / len(free) from each
    # signed span in Eq. (4). Round the mean to the nearest such rotation.
    sign = 1 if angle_difference == "geometric" else -1
    span = sum(sign * (Fraction(free_pos[v], len(free)) - Fraction(fixed_pos[u], len(fixed)))
               + winding[u, v] for u, v in incoming)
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

            if change < best_change:
                best_position, best_change = position, change
                best_offsets = [winding[edge] for edge in moving]
            if position + 1 < len(free):
                successor = free[position + 1]
                change -= sum(crossings(a, b) for a in moving for b in incident[successor])
                free[position], free[position + 1] = successor, node
                moving_pos[successor], moving_pos[node] = position, position + 1
                change += sum(crossings(a, b) for a in moving for b in incident[successor])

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
    order: dict[int, Iterable[Node]], edges: Iterable[Edge]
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
        twice_difference = 2 * (target_index * source_count - source_index * target_count)
        denominator = source_count * target_count
        winding[edge] = -1 if twice_difference > denominator else 1 if twice_difference < -denominator else 0
    return winding


def count_crossings(
    order: dict[int, Iterable[Node]],
    edges: Iterable[Edge],
    winding: dict[Edge, int] | None = None,
) -> int:
    """Count radial crossings, with zero offsets for an initial order."""

    normalized = {layer: tuple(nodes) for layer, nodes in order.items()}
    edge_list = tuple(dict.fromkeys(edges))
    node_layers = validate_proper_hierarchy(normalized, edge_list)
    if winding is None:
        winding = dict.fromkeys(edge_list, 0)
    positions = {node: index for nodes in normalized.values() for index, node in enumerate(nodes)}
    by_boundary: dict[int, list[Edge]] = defaultdict(list)
    for edge in edge_list:
        by_boundary[node_layers[edge[0]]].append(edge)

    return sum(_count_boundary(edges, positions, winding) for edges in by_boundary.values())


def _count_boundary(edges, positions, winding):
    return sum(_pair_crossings(first, second, positions, winding)
               for index, first in enumerate(edges) for second in edges[index + 1:])


def _pair_crossings(
    first: Edge,
    second: Edge,
    positions: dict[Node, int],
    winding: dict[Edge, int],
) -> int:
    source_sign = _sign(positions[second[0]] - positions[first[0]])
    target_sign = _sign(positions[second[1]] - positions[first[1]])
    winding_delta = winding[second] - winding[first]
    return _crossings_from_signs(source_sign, target_sign, winding_delta)


def _crossings_from_signs(source_sign: int, target_sign: int, delta: int) -> int:
    return max(0, (abs(2 * delta + target_sign - source_sign)
                   + abs(source_sign) + abs(target_sign) - 2) // 2)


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
            cur_x = sum(_pair_crossings(edge, other, pos, winding) for other in edge_list if other != edge)
            for dw in (-1, 1):
                cand_w = w + dw
                span1 = span_of(u, v, cand_w)
                winding[edge] = cand_w
                cand_x = sum(_pair_crossings(edge, other, pos, winding) for other in edge_list if other != edge)
                dx = cand_x - cur_x
                if (allow_crossing_reduction and dx < best_dx) or (
                    dx == best_dx and span1 < best_span - 1e-9
                ):
                    best_w, best_span, best_dx = cand_w, span1, dx
            winding[edge] = best_w
            if best_w != w:
                changed = True


def _copy_order(order: dict[int, list[Node]]) -> dict[int, list[Node]]:
    return {layer: list(nodes) for layer, nodes in order.items()}


def _sign(value: int) -> int:
    return (value > 0) - (value < 0)

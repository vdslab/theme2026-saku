"""Crossing reduction for vertices arranged on concentric circles."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from math import atan2, cos, floor, fsum, hypot, sin, tau
from statistics import median_high
from typing import Hashable, Iterable, TypeAlias

import numpy as np

from . import constants
from .dummy_insertion import is_dummy_node, validate_proper_hierarchy

Node: TypeAlias = Hashable
Edge: TypeAlias = tuple[Node, Node]
RAY_POLICIES = ("paper", "fewest-cuts")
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
    angle_difference: str = "printed",
    ray: str = "paper",
    method: str = "sifting",
    exclude_center_spokes: bool = False,
) -> RadialEmbedding:
    """Apply Bachmaier (2007) §4.4 to consecutive pairs of levels."""
    if rounds < 1:
        raise ValueError("rounds must be positive")
    if angle_difference not in ("printed", "geometric"):
        raise ValueError("angle_difference must be 'printed' or 'geometric'")
    if ray not in RAY_POLICIES:
        raise ValueError(f"unknown ray policy: {ray!r}")
    if method not in CROSSING_METHODS:
        raise ValueError(f"unknown crossing reduction method: {method!r}")
    edge_list = tuple(dict.fromkeys(edges))
    order = {layer: list(nodes) for layer, nodes in sorted(layers.items())}
    node_layers = validate_proper_hierarchy(order, edge_list)
    input_position = {node: i for level in order.values() for i, node in enumerate(level)}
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

    def score_boundary(layer):
        positions = {node: index for level in (layer, layer + 1)
                     for index, node in enumerate(order[level])}
        return (
            _count_boundary(inner_boundaries[layer], positions, winding),
            _count_boundary(boundaries[layer], positions, winding),
        )

    scores = {layer: score_boundary(layer) for layer in boundaries}
    if any(inner for inner, _ in scores.values()):
        _order_dummy_chains(order, inner_boundaries)
        if method != "sifting":
            winding.update(assign_winding_numbers(order, swept_edges))
        scores = {layer: score_boundary(layer) for layer in boundaries}
    best = _copy_order(order)
    best_winding = winding.copy()
    best_score = (sum(inner for inner, _ in scores.values()),
                  sum(total for _, total in scores.values()))
    best_scores = scores.copy()
    for _ in range(rounds):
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
                scores[layer] = score_boundary(layer)
            current = (sum(inner for inner, _ in scores.values()),
                       sum(total for _, total in scores.values()))
            if current < best_score:
                best, best_winding, best_score = _copy_order(order), winding.copy(), current
                best_scores = scores.copy()
        if best_score == before_round or best_score == (0, 0):
            break
        order, winding, scores = _copy_order(best), best_winding.copy(), best_scores.copy()

    # Apply the two-level postprocessing along the hierarchy, inner to outer.
    if method == "sifting":
        for layer, boundary in sorted(boundaries.items()):
            balance_level_rotation(
                best, best_winding, layer + 1, boundary, boundaries.get(layer + 1, ()),
                angle_difference=angle_difference,
            )
    if ray == "fewest-cuts":
        _minimize_ray_cuts(best, best_winding, boundaries, input_position)

    frozen = {layer: tuple(nodes) for layer, nodes in best.items()}
    return RadialEmbedding(frozen, best_winding, best_score[1])


def _minimize_ray_cuts(order, winding, boundaries, input_position):
    """Choose ring cuts without changing cyclic order or crossings."""
    if not order:
        return
    first_level = min(order)
    first_is_center = len(order[first_level]) == 1
    choices = {}
    previous = {0: (0, ())}
    for level, nodes in order.items():
        source_positions = {u: i for i, u in enumerate(order.get(level - 1, ()))}
        target_positions = {v: i for i, v in enumerate(nodes)}
        band = boundaries.get(level - 1, ())
        inner_indices = [i for i, edge in enumerate(band) if _is_inner(edge)]
        current = {}
        choices[level] = {}
        for cut in range(max(1, len(nodes))):
            tie = input_position[nodes[cut]] if nodes else 0
            candidates = []
            for source_cut, (prior_cost, prior_tie) in previous.items():
                offsets = [winding[u, v] + (source_positions[u] < source_cut) - (target_positions[v] < cut)
                           for u, v in band]
                if inner_indices:
                    shift = offsets[inner_indices[0]]
                    if any(offsets[i] != shift for i in inner_indices):
                        continue
                else:
                    shift = median_high(offsets) if offsets else 0
                cost = sum(abs(offset - shift) for offset in offsets)
                if first_is_center and level == first_level + 1:
                    cost = 0  # The drawing flattens the center spokes.
                candidates.append((prior_cost + cost, prior_tie + (tie,), source_cut, shift))
            if candidates:
                cost, ties, source_cut, shift = min(candidates)
                current[cut] = cost, ties
                choices[level][cut] = source_cut, shift
        if not current:
            return  # The input has no ray that avoids all inner segments.
        previous = current

    cut = min(previous, key=previous.__getitem__)
    for level in reversed(order):
        source_cut, shift = choices[level][cut]
        inbound = boundaries.get(level - 1, ())
        rotate_level(order, winding, level, cut, inbound, boundaries.get(level, ()))
        for edge in inbound:
            winding[edge] -= shift
        cut = source_cut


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


def balance_level_rotation(order, winding, level, incoming, outgoing, *, angle_difference="printed"):
    """Balance a band using Algorithm 2 or the signed span in Eq. (4)."""
    fixed, free = order[level - 1], order[level]
    fixed_pos = {node: i for i, node in enumerate(fixed)}
    free_pos = {node: i for i, node in enumerate(free)}
    if angle_difference not in ("printed", "geometric"):
        raise ValueError("angle_difference must be 'printed' or 'geometric'")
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


def _copy_order(order: dict[int, list[Node]]) -> dict[int, list[Node]]:
    return {layer: list(nodes) for layer, nodes in order.items()}


def _sign(value: int) -> int:
    return (value > 0) - (value < 0)

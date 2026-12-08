"""Assign polar and Cartesian coordinates to a radial hierarchy."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from fractions import Fraction
import math
from typing import Hashable, Iterable, TypeAlias

from . import constants
from .brandes_koepf import assign_within_layer_coordinates
from .crossing_reduction import (
    RadialEmbedding,
    balance_level_rotation,
    rotate_level,
    tighten_band_windings,
)
from .dummy_insertion import is_dummy_node, validate_proper_hierarchy

Node: TypeAlias = Hashable
Point: TypeAlias = tuple[float, float]
PolarPoint: TypeAlias = tuple[float, float]
COORDINATE_METHODS = ("brandes-koepf", "brandes-koepf-overview")


@dataclass(frozen=True)
class RadialCoordinates:
    cartesian: dict[Node, Point]
    polar: dict[Node, PolarPoint]
    radii: dict[int, float]
    winding: dict[tuple[Node, Node], int] = field(default_factory=dict)


def assign_coordinates(
    layers: Mapping[int, Iterable[Node]] | RadialEmbedding,
    *,
    inner_radius: float = constants.DEFAULT_INNER_RADIUS,
    layer_gap: float = constants.DEFAULT_LAYER_GAP,
    start_angle: float = constants.DEFAULT_START_ANGLE,
    method: str = "brandes-koepf",
) -> RadialCoordinates:
    """Draw a Bachmaier embedding, or space an order-only input evenly.

    The embedding uses the radii specified in §5.4, scaled by layer_gap.
    inner_radius applies to the order-only input.
    """
    if method not in COORDINATE_METHODS:
        raise ValueError(f"unknown radial coordinate method: {method!r}")
    if isinstance(layers, RadialEmbedding):
        return _draw_embedding(layers, layer_gap, start_angle, method)
    if method != "brandes-koepf":
        raise ValueError("this coordinate method requires an embedding")

    if inner_radius <= 0 or layer_gap <= 0:
        raise ValueError("inner_radius and layer_gap must be positive")
    cartesian: dict[Node, Point] = {}
    polar: dict[Node, PolarPoint] = {}
    radii: dict[int, float] = {}
    for layer, nodes_iterable in sorted(layers.items()):
        nodes = tuple(nodes_iterable)
        radius = inner_radius + layer * layer_gap
        radii[layer] = radius
        for index, node in enumerate(nodes):
            angle = start_angle + 2 * math.pi * index / len(nodes)
            polar[node] = (radius, angle)
            cartesian[node] = (radius * math.cos(angle), radius * math.sin(angle))
    return RadialCoordinates(cartesian, polar, radii)


def _draw_embedding(
    embedding: RadialEmbedding, gap: float, start_angle: float, method: str
) -> RadialCoordinates:
    """Unwind cut inner segments and transform the compacted strip (§5)."""
    if gap <= 0:
        raise ValueError("layer_gap must be positive")
    order = {level: list(nodes) for level, nodes in sorted(embedding.order.items())}
    winding = embedding.winding.copy()
    node_layers = validate_proper_hierarchy(order, tuple(winding))
    dummies = {node for node in node_layers if is_dummy_node(node)}
    if not node_layers:
        return RadialCoordinates({}, {}, {}, winding)
    boundaries = defaultdict(list)
    inner_by_level = defaultdict(list)
    for u, v in winding:
        level = node_layers[v]
        boundaries[level].append((u, v))
        if u in dummies and v in dummies:
            inner_by_level[level].append((u, v))
    if _has_crossing_inner_segments(order, inner_by_level, winding):
        raise ValueError(
            "Bachmaier coordinate assignment requires no crossing inner segments"
        )

    first = min(order)
    at_center = len(order[first]) == 1
    if at_center:
        for edge in boundaries[first + 1]:
            winding[edge] = 0

    def unwind(level):
        common = min(winding[edge] for edge in inner_by_level[level])
        if common:
            for edge in boundaries[level]:
                winding[edge] -= common

    # Algorithm 3 first unwinds every level. Only then move the rays.
    inner_levels = sorted(inner_by_level)
    for level in inner_levels:
        unwind(level)
    dirty_levels: set[int] = set()
    for level in sorted(order):
        if level == first or (at_center and level == first + 1):
            continue
        if level in inner_by_level:
            inner = inner_by_level[level]
            unwind(level)
            steps = _select_valid_ray_rotation(
                order[level - 1],
                order[level],
                boundaries[level],
                inner,
                winding,
                boundaries.get(level + 1, ()),
            )
            if steps:
                rotate_level(
                    order,
                    winding,
                    level,
                    steps,
                    boundaries[level],
                    boundaries[level + 1],
                )
                dirty_levels.add(level + 1)
            unwind(level)
        elif level in dirty_levels and boundaries[level]:
            if len(order[level]) == 1:
                for edge in boundaries[level]:
                    winding[edge] = 0
            else:
                previous_order = list(order[level])
                previous_winding = [winding[edge] for edge in boundaries[level]]
                balance_level_rotation(
                    order, winding, level, boundaries[level], boundaries[level + 1]
                )
                if (
                    order[level] != previous_order
                    or [winding[edge] for edge in boundaries[level]] != previous_winding
                ):
                    dirty_levels.add(level + 1)

    radii = {
        level: gap * (level - first + (0 if at_center else 0.5)) for level in order
    }
    remaining = {
        level: nodes
        for level, nodes in order.items()
        if not (at_center and level == first)
    }
    separation = {level: gap / radii[level] for level in remaining}
    uncut_edges = tuple(
        edge
        for edge, offset in winding.items()
        if offset == 0 and (not at_center or node_layers[edge[0]] != first)
    )
    horizontal = assign_within_layer_coordinates(
        remaining,
        uncut_edges,
        dummy_nodes=dummies.intersection(
            node for nodes in remaining.values() for node in nodes
        ),
        separation=separation,
        compact_globally=method == "brandes-koepf-overview",
    )
    origin = min(horizontal.values(), default=0.0)
    global_span = (
        max(horizontal.values(), default=0.0)
        - origin
        + min(separation.values(), default=0.0)
    )
    level_span = max(
        (
            max(horizontal[node] for node in nodes)
            - min(horizontal[node] for node in nodes)
            + separation[level]
            for level, nodes in remaining.items()
            if nodes
        ),
        default=1.0,
    )
    period = max(global_span, level_span)
    angles = {
        node: math.tau * (value - origin) / period for node, value in horizontal.items()
    }
    polar = {
        node: (radii[level], start_angle + angles.get(node, 0.0))
        for node, level in node_layers.items()
    }
    cartesian = {
        node: (radius * math.cos(angle), radius * math.sin(angle))
        for node, (radius, angle) in polar.items()
    }
    for level in sorted(order):
        if level == first or radii[level - 1] == 0 or not boundaries[level]:
            continue
        tighten_band_windings(
            order[level - 1],
            order[level],
            boundaries[level],
            winding,
            angles=angles,
            allow_crossing_reduction=False,
            max_abs_winding=1,
        )
    return RadialCoordinates(cartesian, polar, radii, winding)


def _select_valid_ray_rotation(
    fixed, level_order, band_edges, inner_edges, winding, outgoing_edges=()
) -> int:
    """Choose a ray rotation that keeps inner segments at 0 and minimizes incident wraps."""
    n_lvl = len(level_order)
    n_fixed = len(fixed)
    if not n_lvl or not n_fixed:
        return 0
    fixed_pos = {node: index for index, node in enumerate(fixed)}
    best_score = None
    best_k = 0
    for k in range(n_lvl):
        cand_order = level_order[k:] + level_order[:k]
        moved = set(level_order[:k])
        cand_in = {edge: winding[edge] - (edge[1] in moved) for edge in band_edges}
        common = min(cand_in[edge] for edge in inner_edges)
        if common:
            for edge in band_edges:
                cand_in[edge] -= common
        if any(cand_in[edge] != 0 for edge in inner_edges):
            continue
        cand_pos = {node: index for index, node in enumerate(cand_order)}
        in_abs_w = sum(abs(cand_in[edge]) for edge in band_edges)
        out_abs_w = sum(
            abs(winding[edge] + (edge[0] in moved)) for edge in outgoing_edges
        )
        mean_abs_span = abs(
            sum(
                Fraction(cand_pos[v], n_lvl)
                - Fraction(fixed_pos[u], n_fixed)
                + cand_in[u, v]
                for u, v in band_edges
            )
        )
        score = (in_abs_w + out_abs_w, in_abs_w, mean_abs_span, k)
        if best_score is None or score < best_score:
            best_score = score
            best_k = k
    return best_k


def _has_crossing_inner_segments(order, inner_by_level, winding):
    """Scan the target lifts in source order, including the wrap at the ray."""
    for level, edges in inner_by_level.items():
        target_order = order[level]
        period = len(target_order)
        positions = {node: i for i, node in enumerate(target_order)}
        lifts_by_source = defaultdict(list)
        for u, v in edges:
            lifts_by_source[u].append(positions[v] + period * winding[u, v])
        first = last = None
        for node in order[level - 1]:
            if node not in lifts_by_source:
                continue
            low = min(lifts_by_source[node])
            high = max(lifts_by_source[node])
            if first is None:
                first = low
            if (last is not None and last > low) or high - first > period:
                return True
            last = high
    return False

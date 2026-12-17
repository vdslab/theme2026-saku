"""Matplotlib-independent spiral curve sampling for radial layouts."""

from collections.abc import Hashable, Mapping, Sequence
from itertools import combinations
import math
from typing import TypeAlias

import networkx as nx

from . import constants

Node: TypeAlias = Hashable
Edge: TypeAlias = tuple[Node, Node]
Point: TypeAlias = tuple[float, float]
PolarPoint: TypeAlias = tuple[float, float]


def sample_chain(
    chain: Sequence[Node],
    polar_positions: Mapping[Node, PolarPoint],
    winding: Mapping[Edge, int],
    steps_by_segment: Mapping[Edge, int] | None = None,
) -> list[Point]:
    """Sample a radial edge chain into a polyline of Cartesian points."""
    if steps_by_segment is None:
        steps_by_segment = sampling_steps(
            polar_positions, {edge: winding[edge] for edge in zip(chain, chain[1:])}
        )
    sampled: list[Point] = []
    for segment_index, (source, target) in enumerate(zip(chain, chain[1:])):
        radius_start, angle_start = polar_positions[source]
        radius_end, angle_end = polar_positions[target]
        if radius_start == 0:
            angle_start = angle_end
            delta = 0.0
        else:
            delta = angle_end - angle_start + math.tau * winding[source, target]
        steps = steps_by_segment[source, target]
        for step in range(int(segment_index > 0), steps):
            ratio = step / steps
            radius = radius_start + ratio * (radius_end - radius_start)
            angle = angle_start + ratio * delta
            sampled.append((radius * math.cos(angle), radius * math.sin(angle)))
        sampled.append(
            (radius_end * math.cos(angle_end), radius_end * math.sin(angle_end))
        )
    return sampled


def sampling_steps[NodeT: Hashable](
    polar_positions: Mapping[NodeT, PolarPoint],
    winding: Mapping[tuple[NodeT, NodeT], int],
    *,
    quality: float = constants.CURVE_SAMPLES_PER_TURN,
) -> dict[tuple[NodeT, NodeT], int]:
    """Determine per-segment sample counts according to Eq. (5) and crossing coupling."""
    if not math.isfinite(quality) or quality <= 0:
        raise ValueError("curve quality must be finite and positive")
    steps_by_segment: dict[tuple[NodeT, NodeT], int] = {}
    bands: dict[
        tuple[float, float], list[tuple[tuple[NodeT, NodeT], float, float, float]]
    ] = {}
    for (u, v), offset in winding.items():
        inner, start = polar_positions[u]
        outer, end = polar_positions[v]
        span = abs(end - start + math.tau * offset) if inner else 0.0
        if span == 0:
            steps_by_segment[u, v] = 1
            continue
        radial_level = outer / (outer - inner)
        steps_by_segment[u, v] = max(
            math.ceil(radial_level * span / math.tau * quality),
            math.floor(radial_level * span**2 / 2) + 1,
        )
        steps = steps_by_segment[u, v]
        bands.setdefault((inner, outer), []).append(
            ((u, v), start, end + math.tau * offset, span / steps)
        )
    for segments in bands.values():
        coupled = nx.Graph()
        for (a, a_start, a_end, a_step), (b, b_start, b_end, b_step) in combinations(
            segments, 2
        ):
            diff_start = a_start - b_start
            diff_end = a_end - b_end
            lower, upper = (
                (diff_start, diff_end)
                if diff_start <= diff_end
                else (diff_end, diff_start)
            )
            error = a_step + b_step
            if math.ceil((lower - error) / math.tau) <= math.floor(
                (upper + error) / math.tau
            ):
                coupled.add_edge(a, b)
        for component in nx.connected_components(coupled):
            steps = max(steps_by_segment[edge] for edge in component)
            for edge in component:
                steps_by_segment[edge] = steps
    return steps_by_segment

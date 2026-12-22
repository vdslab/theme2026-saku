"""Shared geometric centerline routing and evaluation metrics (matplotlib-free)."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations, product
import math
from typing import Any

# Keep event tolerance below the coordinate optimizer's distance from the cut.
EPS = 1e-10


@dataclass(frozen=True)
class Route:
    edge: tuple[Any, Any]
    points: list[tuple[float, float]]
    pieces: list[tuple[tuple[float, float], tuple[float, float]]]
    corners: list[tuple[float, float]]
    x_wraps: int = 0
    y_wraps: int = 0
    x_segments: int = 0
    y_segments: int = 0


def planar_route(
    edge: tuple[Any, Any],
    points: Sequence[tuple[float, ...]],
    corners: Sequence[tuple[float, ...]] | None = None,
) -> Route:
    pts = [(float(p[0]), float(p[1])) for p in points]
    crns = pts if corners is None else [(float(p[0]), float(p[1])) for p in corners]
    segments = list(zip(pts, pts[1:]))
    return Route(edge, pts, segments, crns)


def torus_routes(
    chains: Mapping[Any, Sequence[Any]],
    graph: Any,
    crossing: Any,
    coordinates: Any,
) -> tuple[list[Route], tuple[float, float, int, float]]:
    from torus_layout.domain import vertical_bounds
    from torus_layout.drawing.geometry import periodic_edge_segments, validate_positions

    width, height = len(graph.layers), coordinates.period
    ymin, ymax = vertical_bounds(height, max(map(len, graph.layers.values())))
    bounds = (-0.5, ymin, width, height)
    validate_positions(
        coordinates.positions,
        graph.layers,
        graph.graph.edges,
        -0.5,
        width - 0.5,
        ymin,
        ymax,
    )
    routes: list[Route] = []
    for edge, chain in chains.items():
        points = [coordinates.positions[chain[0]]]
        pieces: list[tuple[tuple[float, float], tuple[float, float]]] = []
        wx: list[int] = []
        wy: list[int] = []
        for u, v in zip(chain, chain[1:]):
            horizontal = int(graph.torus_flags.get((u, v), False))
            vertical = crossing.winding_numbers.get((u, v), 0)
            wx.append(horizontal)
            wy.append(vertical)
            start, end = coordinates.positions[u], coordinates.positions[v]
            pieces.extend(
                periodic_edge_segments(
                    start,
                    end,
                    x_min=-0.5,
                    x_max=width - 0.5,
                    y_min=ymin,
                    y_max=ymax,
                    horizontal_winding=horizontal,
                    vertical_winding=vertical,
                )
            )
            dx, dy = displacement(start, end)
            points.append(
                (
                    points[-1][0] + dx + horizontal * width,
                    points[-1][1] + dy + vertical * height,
                )
            )
        routes.append(
            Route(
                edge,
                points,
                pieces,
                points,
                sum(wx),
                sum(map(abs, wy)),
                sum(bool(v) for v in wx),
                sum(bool(v) for v in wy),
            )
        )
    return routes, bounds


def displacement(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    return b[0] - a[0], b[1] - a[1]


def cross(a: tuple[float, float], b: tuple[float, float]) -> float:
    return a[0] * b[1] - a[1] * b[0]


def turns(points: list[tuple[float, float]]) -> int:
    count = 0
    for a, b, c in zip(points, points[1:], points[2:]):
        left, right = displacement(a, b), displacement(b, c)
        if min(math.hypot(*left), math.hypot(*right)) <= EPS:
            continue
        angle = math.atan2(
            abs(cross(left, right)), math.fsum(x * y for x, y in zip(left, right))
        )
        count += angle > math.radians(1)
    return count


def canonical_point(
    point: tuple[float, float],
    bounds: tuple[float, float, float, float] | None,
) -> tuple[float, float]:
    if bounds is None:
        return (point[0], point[1])
    xmin, ymin, width, height = bounds
    return (
        xmin
        if min(abs(point[0] - xmin), abs(point[0] - (xmin + width))) <= EPS
        else point[0],
        ymin
        if min(abs(point[1] - ymin), abs(point[1] - (ymin + height))) <= EPS
        else point[1],
    )


def hit(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    d: tuple[float, float],
) -> tuple[tuple[float, float] | None, bool]:
    """Inclusive intersection, with a separate report for positive overlap."""
    r, s, offset = displacement(a, b), displacement(c, d), displacement(a, c)
    denominator = cross(r, s)
    if abs(denominator) <= EPS * math.hypot(*r) * math.hypot(*s):
        if abs(cross(offset, r)) > EPS * math.hypot(*r):
            return None, False
        axis = 0 if abs(r[0]) >= abs(r[1]) else 1
        span = min(max(a[axis], b[axis]), max(c[axis], d[axis]))
        span -= max(min(a[axis], b[axis]), min(c[axis], d[axis]))
        return None, span > EPS
    t, u = cross(offset, s) / denominator, cross(offset, r) / denominator
    eps_t, eps_u = EPS / math.hypot(*r), EPS / math.hypot(*s)
    if -eps_t <= t <= 1 + eps_t and -eps_u <= u <= 1 + eps_u:
        return (a[0] + min(1, max(0, t)) * r[0], a[1] + min(1, max(0, t)) * r[1]), False
    return None, False


def rays(point: tuple[float, float], *ends: tuple[float, float]) -> list[float]:
    return [
        math.atan2(y, x) % math.tau
        for x, y in (displacement(point, end) for end in ends)
        if math.hypot(x, y) > EPS
    ]


def alternate(left: list[float], right: list[float]) -> bool:
    def distinct(angles: list[float]) -> list[float]:
        result: list[float] = []
        for angle in sorted(angles):
            if not result or angle - result[-1] > EPS:
                result.append(angle)
        if len(result) > 1 and result[0] - result[-1] + math.tau <= EPS:
            result.pop()
        return result

    left, right = distinct(left), distinct(right)
    if len(left) != 2 or len(right) != 2:
        return False
    order = sorted([(a, 0) for a in left] + [(a, 1) for a in right])
    return all(
        order[i - 1][1] != side and (angle - order[i - 1][0]) % math.tau > EPS
        for i, (angle, side) in enumerate(order)
    )


def crossing_metrics(
    routes: Any,
    bounds: tuple[float, float, float, float] | None,
    *,
    multiplicities: Mapping[Any, int] | None = None,
) -> dict[str, int]:
    """Count transverse events, including at dummy nodes and on the cut."""
    copies = multiplicities or {}
    edge_order = {route.edge: index for index, route in enumerate(routes)}
    endpoints: dict[tuple[float, float], dict[Any, set[float]]] = defaultdict(
        lambda: defaultdict(set)
    )
    events: dict[tuple[float, float], dict[Any, set[float]]] = defaultdict(
        lambda: defaultdict(set)
    )
    overlaps: set[tuple[Any, Any]] = set()
    segments: list[
        tuple[
            float,
            float,
            float,
            float,
            Any,
            tuple[float, float],
            tuple[float, float],
        ]
    ] = []
    buckets: dict[tuple[int, int], list[tuple[float, float]]] = defaultdict(list)

    def point_key(point: tuple[float, float]) -> tuple[float, float]:
        point = canonical_point(point, bounds)
        ix, iy = math.floor(point[0] / EPS), math.floor(point[1] / EPS)
        for dx, dy in product((-1, 0, 1), repeat=2):
            for candidate in buckets.get((ix + dx, iy + dy), ()):
                if math.dist(point, candidate) <= EPS:
                    return candidate
        buckets[ix, iy].append(point)
        return point

    for route in routes:
        for a, b in route.pieces:
            if math.dist(a, b) <= EPS:
                continue
            endpoints[point_key(a)][route.edge].update(rays(a, b))
            endpoints[point_key(b)][route.edge].update(rays(b, a))
            segments.append(
                (
                    min(a[0], b[0]),
                    max(a[0], b[0]),
                    min(a[1], b[1]),
                    max(a[1], b[1]),
                    route.edge,
                    a,
                    b,
                )
            )
    for point, edges in endpoints.items():
        if len(edges) > 1:
            events[point].update(edges)
    active: list[
        tuple[
            float,
            float,
            float,
            float,
            Any,
            tuple[float, float],
            tuple[float, float],
        ]
    ] = []
    for segment in sorted(segments, key=lambda segment: segment[:4]):
        left, _, bottom, top, edge, a, b = segment
        active = [other for other in active if other[1] + EPS >= left]
        for _, _, low, high, other_edge, c, d in active:
            if edge == other_edge or top + EPS < low or high + EPS < bottom:
                continue
            point, overlap = hit(a, b, c, d)
            if overlap:
                overlaps.add(
                    (edge, other_edge)
                    if edge_order[edge] <= edge_order[other_edge]
                    else (other_edge, edge)
                )
            if point is not None:
                key = point_key(point)
                contributions = events[key]
                contributions[edge].update(endpoints.get(key, {}).get(edge, ()))
                contributions[edge].update(rays(point, a, b))
                contributions[other_edge].update(
                    endpoints.get(key, {}).get(other_edge, ())
                )
                contributions[other_edge].update(rays(point, c, d))
        active.append(segment)
    pairs: set[tuple[Any, Any]] = set()
    crossings = touches = centerline_crossings = 0
    route_endpoints = {
        route.edge: {point_key(route.pieces[0][0]), point_key(route.pieces[-1][-1])}
        for route in routes
        if route.pieces
    }
    for point, contributions in events.items():
        for (edge, a), (other, b) in combinations(contributions.items(), 2):
            if (
                point in route_endpoints[edge]
                and point in route_endpoints[other]
                and set(edge) & set(other)
            ):
                continue
            weight = copies.get(edge, 1) * copies.get(other, 1)
            if alternate(list(a), list(b)):
                centerline_crossings += 1
                crossings += weight
                pairs.add(
                    (edge, other)
                    if edge_order[edge] <= edge_order[other]
                    else (other, edge)
                )
            else:
                touches += weight

    def original_pair_count(pair_set: set[tuple[Any, Any]]) -> int:
        return sum(
            copies.get(edge, 1) * copies.get(other, 1) for edge, other in pair_set
        )

    shared_pairs = sum(count * (count - 1) // 2 for count in copies.values())
    result: dict[str, int] = {
        "geometric_crossings": crossings,
        "crossing_edge_pairs": original_pair_count(pairs),
        "contact_events": touches,
        "overlapping_edge_pairs": original_pair_count(overlaps) + shared_pairs,
    }
    if multiplicities is not None:
        result["geometric_crossings_on_layout_edges"] = centerline_crossings
    return result


def route_metrics(
    routes: list[Route],
    bounds: tuple[float, float, float, float] | None = None,
    *,
    bends: bool = True,
    geometry: bool = True,
) -> dict[str, Any]:
    lengths = [
        sum(math.dist(a, b) for a, b in zip(route.points, route.points[1:]))
        for route in routes
    ]
    points = [point for route in routes for pair in route.pieces for point in pair]
    width = (max(x for x, _ in points) - min(x for x, _ in points)) if points else 0
    height = (max(y for _, y in points) - min(y for _, y in points)) if points else 0
    result: dict[str, Any] = {
        "total_edge_length": sum(lengths),
        "max_edge_length": max(lengths, default=0),
        "centerline_bbox_area": width * height,
        "centerline_bbox_width": width,
        "centerline_bbox_height": height,
        "x_seam_edges": sum(bool(r.x_wraps) for r in routes),
        "y_seam_edges": sum(bool(r.y_wraps) for r in routes),
        "either_seam_edges": sum(bool(r.x_wraps or r.y_wraps) for r in routes),
        "x_seam_segments": sum(r.x_segments for r in routes),
        "y_seam_segments": sum(r.y_segments for r in routes),
        "x_seam_events": sum(r.x_wraps for r in routes),
        "y_seam_events": sum(r.y_wraps for r in routes),
    }
    if bounds is not None:
        result["fundamental_area"] = bounds[2] * bounds[3]
    if bends:
        result["bends"] = sum(turns(route.corners) for route in routes)
    if geometry:
        result.update(crossing_metrics(routes, bounds))
    return result


def completed_metrics(
    routes: list[Route],
    bounds: tuple[float, float, float, float] | None = None,
    *,
    bends: bool = True,
    geometry: bool = True,
) -> dict[str, Any]:
    metrics = route_metrics(routes, bounds, bends=bends, geometry=geometry)
    if bounds is None:
        width, height = (
            metrics["centerline_bbox_width"],
            metrics["centerline_bbox_height"],
        )
    else:
        width, height = bounds[2:]
    diagonal = math.hypot(width, height)
    if diagonal > 0:
        metrics["length_per_frame_diagonal"] = metrics["total_edge_length"] / diagonal
        metrics["max_length_per_frame_diagonal"] = metrics["max_edge_length"] / diagonal
        metrics["frame_aspect"] = width / height if height > 0 else None
    return metrics


def radial_drawing_metrics(
    centerlines: Mapping[Any, Route],
    multiplicities: Mapping[Any, int],
    chains: Mapping[Any, Sequence[Any]],
    coordinates: Any,
) -> dict[str, Any]:
    metrics: dict[str, Any] = dict(
        crossing_metrics(centerlines.values(), None, multiplicities=multiplicities)
    )
    bends = 0
    max_bends = 0
    max_span = 0.0
    for edge, chain in chains.items():
        previous_tangent = None
        edge_bends = 0
        for u, v in zip(chain, chain[1:]):
            inner, start = coordinates.polar[u]
            outer, end = coordinates.polar[v]
            span = end - start + math.tau * coordinates.winding[u, v] if inner else 0.0
            slope = span / (outer - inner)
            if previous_tangent is not None and abs(
                math.atan(inner * slope) - previous_tangent
            ) > math.radians(1):
                edge_bends += 1
            previous_tangent = math.atan(outer * slope)
            max_span = max(max_span, abs(span) / math.tau)
        bends += edge_bends * multiplicities[edge]
        max_bends = max(max_bends, edge_bends)
    metrics.update(
        {
            "bends": bends,
            "max_bends_per_edge": max_bends,
            "max_segment_turns": max_span,
        }
    )
    return metrics

"""Matplotlib rendering for a concentric radial hierarchy."""

from . import constants

from collections.abc import Hashable, Mapping, Sequence
from itertools import combinations
import math
from pathlib import Path
from typing import TypeAlias

import matplotlib.pyplot as plt
import networkx as nx
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.patches import Circle, ConnectionStyle, FancyArrowPatch
from matplotlib.path import Path as PlotPath

Node: TypeAlias = Hashable
Edge: TypeAlias = tuple[Node, Node]
Point: TypeAlias = tuple[float, float]
PolarPoint: TypeAlias = tuple[float, float]


def draw_radial_graph(
    nodes: Sequence[Node],
    original_edges: Sequence[Edge],
    positions: Mapping[Node, Point],
    polar_positions: Mapping[Node, PolarPoint],
    radii: Mapping[int, float],
    chains: Mapping[Edge, Sequence[Node]],
    winding: Mapping[Edge, int],
    reversed_edges: frozenset[Edge],
    *,
    save_path: str | Path | None = None,
    show: bool = constants.DEFAULT_SHOW_DRAWING,
    quality: float = constants.CURVE_SAMPLES_PER_TURN,
    paper_style: bool = False,
    ray_angle: float = 0.0,
) -> None:
    """Render the radial drawing, optionally save it, and close the figure."""

    figure = create_radial_figure(
        nodes,
        original_edges,
        positions,
        polar_positions,
        radii,
        chains,
        winding,
        reversed_edges,
        quality=quality,
        paper_style=paper_style,
        ray_angle=ray_angle,
    )
    if save_path is not None:
        output = Path(save_path)
        output.parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(
            output, dpi=constants.DPI, bbox_inches="tight", facecolor="white"
        )
    if show:
        plt.show()
    plt.close(figure)


def create_radial_figure(
    nodes: Sequence[Node],
    original_edges: Sequence[Edge],
    positions: Mapping[Node, Point],
    polar_positions: Mapping[Node, PolarPoint],
    radii: Mapping[int, float],
    chains: Mapping[Edge, Sequence[Node]],
    winding: Mapping[Edge, int],
    reversed_edges: frozenset[Edge],
    *,
    figsize: tuple[float, float] | None = None,
    quality: float = constants.CURVE_SAMPLES_PER_TURN,
    paper_style: bool = False,
    ray_angle: float = 0.0,
) -> Figure:
    """Create a radial drawing without displaying or closing it."""

    outer_radius = max(radii.values(), default=1.0)
    limit = outer_radius + constants.DRAWING_MARGIN
    nearest = min(
        (math.dist(positions[u], positions[v]) for u, v in combinations(nodes, 2)),
        default=math.inf,
    )
    marker_clearance = (
        math.sqrt(constants.NODE_SIZE) + constants.NODE_EDGE_WIDTH
    ) / 0.8
    if figsize is None:
        if paper_style:
            space_for_nodes = (
                2 * limit / nearest * marker_clearance / 72 if nearest else math.inf
            )
            side = min(
                constants.FIGURE_MAX_SIDE,
                max(
                    constants.FIGURE_MIN_SIDE,
                    outer_radius * constants.FIGURE_RADIUS_SCALE,
                    space_for_nodes,
                ),
            )
        else:
            side = max(2.0, 2.0 * limit * constants.LAYER_STEP_IN)
        figsize = (side, side)
    figure, axis = plt.subplots(figsize=figsize)
    axis.set_xlim(-limit, limit)
    axis.set_ylim(-limit, limit)
    axis.set_aspect("equal")
    axis.axis("off")
    figure.tight_layout()
    axis.apply_aspect()
    points_per_unit = (axis.get_window_extent().width / (2 * limit)) * 72 / figure.dpi
    marker_scale = (
        min(1.0, nearest * points_per_unit / marker_clearance) if nearest else 1.0
    )

    for ring_number, (_, radius) in enumerate(sorted(radii.items()), start=1):
        if radius == 0:
            continue
        axis.add_patch(
            Circle(
                (0.0, 0.0),
                radius,
                fill=False,
                linewidth=constants.RING_WIDTH,
                linestyle=constants.RING_LINESTYLE,
                edgecolor="#222222" if paper_style else constants.RING_COLOR,
                zorder=0,
            )
        )
        if paper_style:
            label_angle = ray_angle + math.pi * 0.86
            axis.text(
                (radius - 0.19) * math.cos(label_angle),
                (radius - 0.19) * math.sin(label_angle),
                str(ring_number),
                fontfamily="serif",
                ha="center",
                va="center",
                zorder=1,
                gid="radial-ring-label",
            )
    if paper_style:
        ray_end = outer_radius + constants.DRAWING_MARGIN * 0.6
        axis.add_patch(
            FancyArrowPatch(
                (0.0, 0.0),
                (ray_end * math.cos(ray_angle), ray_end * math.sin(ray_angle)),
                arrowstyle="->",
                mutation_scale=12,
                shrinkA=0,
                shrinkB=0,
                linewidth=1,
                linestyle="--",
                color="#222222",
                zorder=0.5,
                gid="radial-ray",
            )
        )

    steps_by_segment = _sampling_steps(polar_positions, winding, quality=quality)
    grouped_edges: dict[Edge, list[Edge]] = {}
    for original_edge in original_edges:
        layout_edge = (
            (original_edge[1], original_edge[0])
            if original_edge in reversed_edges
            else original_edge
        )
        grouped_edges.setdefault(layout_edge, []).append(original_edge)

    base_chains = {
        layout_edge: _sample_chain(
            chains[layout_edge], polar_positions, winding, steps_by_segment
        )
        for layout_edge in grouped_edges
    }
    node_radius_data = (
        math.sqrt(constants.NODE_SIZE / math.pi) * marker_scale / points_per_unit
        if points_per_unit > 0
        else 0.0
    )
    min_offset = (
        3.0 * constants.EDGE_WIDTH / points_per_unit if points_per_unit > 0 else 0.0
    )
    ramp_distance = max(0.5, 2.5 * node_radius_data)

    for layout_edge, group in grouped_edges.items():
        base_sampled = base_chains[layout_edge]
        if len(group) == 1:
            original_edge = group[0]
            sampled = list(base_sampled)
            if original_edge in reversed_edges:
                sampled.reverse()
            _draw_sampled_edge(
                axis,
                sampled,
                reversed_edge=original_edge in reversed_edges,
                marker_scale=marker_scale,
                dpi=float(figure.dpi),
            )
            continue

        total_length = sum(
            math.dist(a, b) for a, b in zip(base_sampled, base_sampled[1:])
        )
        max_offset = 0.14 * total_length
        if math.isfinite(nearest):
            max_offset = min(max_offset, 0.18 * nearest)
        half_sep = min(max(0.42 * node_radius_data, min_offset), max_offset)
        ordered_group = sorted(
            group, key=lambda edge: (edge in reversed_edges, str(edge[0]), str(edge[1]))
        )
        k = len(ordered_group)
        for idx, original_edge in enumerate(ordered_group):
            if k == 2:
                slot = 1.0 if original_edge not in reversed_edges else -1.0
            else:
                slot = 2.0 * idx - (k - 1)
            sampled = offset_parallel_polyline(
                base_sampled, slot * half_sep, ramp_distance=ramp_distance
            )
            if original_edge in reversed_edges:
                sampled.reverse()
            _draw_sampled_edge(
                axis,
                sampled,
                reversed_edge=original_edge in reversed_edges,
                marker_scale=marker_scale,
                dpi=float(figure.dpi),
            )

    graph = nx.DiGraph()
    graph.add_nodes_from(nodes)
    nx.draw_networkx_nodes(
        graph,
        positions,
        nodelist=list(nodes),
        ax=axis,
        node_size=constants.NODE_SIZE * marker_scale**2,
        node_color="white" if paper_style else constants.NODE_COLOR,
        edgecolors="#222222" if paper_style else constants.NODE_EDGE_COLOR,
        linewidths=constants.NODE_EDGE_WIDTH * marker_scale,
    )
    nx.draw_networkx_labels(
        graph,
        positions,
        labels={node: str(node) for node in nodes},
        ax=axis,
        font_size=constants.FONT_SIZE * marker_scale,
        font_color="#111111",
        font_family="serif" if paper_style else "DejaVu Sans",
    )

    if not paper_style:
        label_angle = _choose_ring_label_angle(positions)
        for layer_idx, (_, radius) in enumerate(sorted(radii.items())):
            r = 0.42 if radius == 0 else radius
            axis.text(
                r * math.cos(label_angle),
                r * math.sin(label_angle),
                f"L{layer_idx}",
                fontsize=8,
                color="#555555",
                ha="center",
                va="center",
                zorder=2,
                bbox={
                    "facecolor": "white",
                    "edgecolor": "none",
                    "alpha": 0.85,
                    "pad": 1.0,
                },
            )

    return figure


def _choose_ring_label_angle(positions: Mapping[Node, Point]) -> float:
    node_angles = [
        math.atan2(y, x) % math.tau
        for x, y in positions.values()
        if math.hypot(x, y) > 1e-6
    ]
    if not node_angles:
        return math.pi * 0.75
    best_angle = math.pi * 0.75
    best_score = -1.0
    preferred = math.pi * 0.65
    for step in range(24):
        cand = math.tau * step / 24
        min_dist = min(
            min(abs(cand - ang), math.tau - abs(cand - ang)) for ang in node_angles
        )
        pref_bias = 1e-4 * (
            1.0 - min(abs(cand - preferred), math.tau - abs(cand - preferred)) / math.pi
        )
        score = min_dist + pref_bias
        if score > best_score:
            best_score = score
            best_angle = cand
    return best_angle


def _sample_chain(
    chain: Sequence[Node],
    polar_positions: Mapping[Node, PolarPoint],
    winding: Mapping[Edge, int],
    steps_by_segment: Mapping[Edge, int] | None = None,
) -> list[Point]:
    if steps_by_segment is None:
        steps_by_segment = _sampling_steps(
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
        # Use the original polar endpoint so adjoining segments meet exactly.
        sampled.append(
            (radius_end * math.cos(angle_end), radius_end * math.sin(angle_end))
        )
    return sampled


def _sampling_steps[NodeT: Hashable](
    polar_positions: Mapping[NodeT, PolarPoint],
    winding: Mapping[tuple[NodeT, NodeT], int],
    *,
    quality: float = constants.CURVE_SAMPLES_PER_TURN,
) -> dict[tuple[NodeT, NodeT], int]:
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
        # Eq. (5) leaves rounding and the polyline implementation open.
        # The second bound keeps each chord strictly outward in its ring.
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
            # Both the true angle and the chord angle lie between its sample
            # endpoints. A pair outside this error bound cannot change order.
            error = a_step + b_step
            if math.ceil((lower - error) / math.tau) <= math.floor(
                (upper + error) / math.tau
            ):
                coupled.add_edge(a, b)
        # Use matching radii only for spirals that can affect one another.
        # Between matched samples, two outward chords can cross at most once.
        for component in nx.connected_components(coupled):
            steps = max(steps_by_segment[edge] for edge in component)
            for edge in component:
                steps_by_segment[edge] = steps
    return steps_by_segment


def offset_parallel_polyline(
    points: Sequence[Point],
    offset: float,
    *,
    ramp_distance: float | None = None,
) -> list[Point]:
    """Offset a polyline smoothly in its normal direction while fixing both endpoints."""
    clean: list[Point] = []
    for pt in points:
        if not clean or math.dist(clean[-1], pt) > 1e-12:
            clean.append((float(pt[0]), float(pt[1])))
    if len(clean) < 2 or abs(offset) <= 1e-12:
        return list(points)

    seg_len: list[float] = []
    tangents: list[Point] = []
    normals: list[Point] = []
    cum_len: list[float] = [0.0]
    for a, b in zip(clean, clean[1:]):
        dx = b[0] - a[0]
        dy = b[1] - a[1]
        length = math.hypot(dx, dy)
        seg_len.append(length)
        cum_len.append(cum_len[-1] + length)
        tx, ty = dx / length, dy / length
        tangents.append((tx, ty))
        normals.append((-ty, tx))

    total_length = cum_len[-1]
    if total_length <= 1e-12:
        return list(points)

    ramp = (
        max(0.5, 4.0 * abs(offset))
        if ramp_distance is None
        else max(1e-9, ramp_distance)
    )
    effective_ramp = min(total_length / 2.0, ramp)

    def envelope(s: float) -> float:
        if effective_ramp <= 1e-12:
            return 0.0
        u = min(s, total_length - s)
        if u <= 0.0:
            return 0.0
        if u < effective_ramp:
            return math.sin(0.5 * math.pi * u / effective_ramp)
        return 1.0

    m = len(seg_len)
    trim_start = [0.0] * m
    trim_end = [0.0] * m
    vertex_cross = [0.0] * (m + 1)
    for j in range(1, m):
        t_prev = tangents[j - 1]
        t_next = tangents[j]
        dot = t_prev[0] * t_next[0] + t_prev[1] * t_next[1]
        cross = t_prev[0] * t_next[1] - t_prev[1] * t_next[0]
        vertex_cross[j] = cross
        phi = math.atan2(abs(cross), dot)
        o_j = offset * envelope(cum_len[j])
        if o_j * cross > 0.0 and phi > 1e-9:
            trim = min(
                abs(o_j) * math.tan(min(phi, math.pi * 0.9) / 2.0),
                0.45 * seg_len[j - 1],
                0.45 * seg_len[j],
            )
            trim_end[j - 1] = trim
            trim_start[j] = trim

    target_step = max(min(0.12, total_length / 24.0), 1e-6)
    raw_out: list[Point] = [clean[0]]

    for j in range(m):
        a = clean[j]
        t_j = tangents[j]
        n_j = normals[j]
        s_lo = trim_start[j]
        s_hi = seg_len[j] - trim_end[j]
        if s_hi > s_lo + 1e-12:
            substeps = max(1, math.ceil((s_hi - s_lo) / target_step))
            start_k = 1 if (j == 0 and s_lo <= 1e-12) else 0
            for k in range(start_k, substeps + 1):
                local_s = s_lo + (s_hi - s_lo) * (k / substeps)
                if j == m - 1 and local_s >= seg_len[j] - 1e-12:
                    continue
                if j < m - 1 and trim_end[j] <= 1e-12 and local_s >= seg_len[j] - 1e-12:
                    continue
                s_global = cum_len[j] + local_s
                o_s = offset * envelope(s_global)
                px = a[0] + local_s * t_j[0] + o_s * n_j[0]
                py = a[1] + local_s * t_j[1] + o_s * n_j[1]
                raw_out.append((px, py))

        if j < m - 1:
            q = clean[j + 1]
            o_v = offset * envelope(cum_len[j + 1])
            if abs(o_v) <= 1e-12:
                raw_out.append(q)
                continue
            n_prev = normals[j]
            n_next = normals[j + 1]
            denom = 1.0 + n_prev[0] * n_next[0] + n_prev[1] * n_next[1]
            is_outer = o_v * vertex_cross[j + 1] < 0.0
            if denom > 1e-6:
                miter = (
                    (n_prev[0] + n_next[0]) / denom,
                    (n_prev[1] + n_next[1]) / denom,
                )
                miter_len = math.hypot(miter[0], miter[1])
                if miter_len > 2.0:
                    if is_outer:
                        raw_out.append((q[0] + o_v * n_prev[0], q[1] + o_v * n_prev[1]))
                        raw_out.append((q[0] + o_v * n_next[0], q[1] + o_v * n_next[1]))
                    else:
                        scale = 2.0 / miter_len
                        raw_out.append(
                            (
                                q[0] + o_v * miter[0] * scale,
                                q[1] + o_v * miter[1] * scale,
                            )
                        )
                else:
                    raw_out.append((q[0] + o_v * miter[0], q[1] + o_v * miter[1]))
            else:
                if is_outer:
                    raw_out.append((q[0] + o_v * n_prev[0], q[1] + o_v * n_prev[1]))
                    raw_out.append((q[0] + o_v * n_next[0], q[1] + o_v * n_next[1]))
                else:
                    raw_out.append((q[0] + o_v * n_prev[0], q[1] + o_v * n_prev[1]))

    raw_out.append(clean[-1])

    deduped: list[Point] = [raw_out[0]]
    for pt in raw_out[1:-1]:
        if math.dist(deduped[-1], pt) > 1e-9 and math.dist(pt, raw_out[-1]) > 1e-9:
            deduped.append(pt)
    deduped.append(raw_out[-1])
    return deduped


class _EdgeEnd(ConnectionStyle.Arc3):
    """Follow the sampled centerline into the arrowhead."""

    def __init__(
        self, axis: Axes, points: Sequence[Point], marker_scale: float, dpi: float
    ) -> None:
        super().__init__()
        self.axis = axis
        self.points = points
        self.marker_scale = marker_scale
        self.dpi = dpi

    def connect(self, posA: tuple[float, float], posB: tuple[float, float]) -> PlotPath:
        distance = (
            2
            * (constants.ARROW_SHRINK + constants.ARROW_SCALE)
            * self.marker_scale
            * self.dpi
            / 72
        )
        transform = self.axis.transData
        for index in range(len(self.points) - 2, 0, -1):
            pt = transform.transform(self.points[index])
            if (
                math.dist(
                    (float(pt[0]), float(pt[1])), (float(posB[0]), float(posB[1]))
                )
                >= distance
            ):
                break
        else:
            index = 0
        ends = transform.transform(self.points[index:])
        return PlotPath(ends, [PlotPath.MOVETO] + [PlotPath.LINETO] * (len(ends) - 1))


def _draw_sampled_edge(
    axis: Axes,
    points: Sequence[Point],
    *,
    reversed_edge: bool,
    marker_scale: float,
    dpi: float,
) -> None:
    if len(points) < 2:
        return
    color = constants.REVERSED_EDGE_COLOR if reversed_edge else constants.EDGE_COLOR
    linestyle = (
        constants.REVERSED_EDGE_LINESTYLE if reversed_edge else constants.EDGE_LINESTYLE
    )
    xs = [pt[0] for pt in points]
    ys = [pt[1] for pt in points]
    line = axis.plot(
        xs,
        ys,
        color=color,
        linestyle=linestyle,
        linewidth=constants.EDGE_WIDTH,
        zorder=1,
    )[0]
    line.get_path().should_simplify = False
    axis.add_patch(
        FancyArrowPatch(
            points[0],
            points[-1],
            # Matplotlib accepts callable connection styles.
            connectionstyle=_EdgeEnd(axis, points, marker_scale, dpi),  # pyright: ignore[reportCallIssue]
            arrowstyle="-|>",
            mutation_scale=constants.ARROW_SCALE * marker_scale,
            color=color,
            linewidth=0,
            shrinkA=0,
            shrinkB=constants.ARROW_SHRINK * marker_scale,
            zorder=2,
        )
    )

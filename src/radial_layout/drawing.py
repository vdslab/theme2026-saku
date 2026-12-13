"""Matplotlib rendering for a concentric radial hierarchy."""

from . import constants

from collections import defaultdict
from collections.abc import Hashable, Mapping, Sequence
from itertools import combinations
import math
from pathlib import Path
from typing import TypeAlias

import matplotlib.pyplot as plt
import networkx as nx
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
):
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
                (0, 0),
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
    for original_edge in original_edges:
        layout_edge = (
            (original_edge[1], original_edge[0])
            if original_edge in reversed_edges
            else original_edge
        )
        sampled = _sample_chain(
            chains[layout_edge], polar_positions, winding, steps_by_segment
        )
        if original_edge in reversed_edges:
            sampled.reverse()
        _draw_sampled_edge(
            axis,
            sampled,
            reversed_edge=original_edge in reversed_edges,
            marker_scale=marker_scale,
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
        labels={node: node for node in nodes},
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


def _sampling_steps(
    polar_positions, winding, *, quality: float = constants.CURVE_SAMPLES_PER_TURN
):
    if not math.isfinite(quality) or quality <= 0:
        raise ValueError("curve quality must be finite and positive")
    steps_by_segment = {}
    bands = defaultdict(list)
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
        bands[inner, outer].append(
            ((u, v), start, end + math.tau * offset, span / steps)
        )
    for segments in bands.values():
        coupled = nx.Graph()
        for (a, a_start, a_end, a_step), (b, b_start, b_end, b_step) in combinations(
            segments, 2
        ):
            lower, upper = sorted((a_start - b_start, a_end - b_end))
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


class _EdgeEnd(ConnectionStyle.Arc3):
    """Follow the sampled centerline into the arrowhead."""

    def __init__(self, axis, points, marker_scale):
        super().__init__()
        self.axis = axis
        self.points = points
        self.marker_scale = marker_scale

    def connect(self, posA, posB):
        distance = (
            2
            * (constants.ARROW_SHRINK + constants.ARROW_SCALE)
            * self.marker_scale
            * self.axis.figure.dpi
            / 72
        )
        transform = self.axis.transData
        for index in range(len(self.points) - 2, 0, -1):
            if math.dist(transform.transform(self.points[index]), posB) >= distance:
                break
        else:
            index = 0
        ends = transform.transform(self.points[index:])
        return PlotPath(ends, [PlotPath.MOVETO] + [PlotPath.LINETO] * (len(ends) - 1))


def _draw_sampled_edge(
    axis, points: Sequence[Point], *, reversed_edge: bool, marker_scale: float
) -> None:
    if len(points) < 2:
        return
    color = constants.REVERSED_EDGE_COLOR if reversed_edge else constants.EDGE_COLOR
    linestyle = (
        constants.REVERSED_EDGE_LINESTYLE if reversed_edge else constants.EDGE_LINESTYLE
    )
    xs, ys = zip(*points)
    (line,) = axis.plot(
        xs,
        ys,
        color=color,
        linestyle=linestyle,
        linewidth=constants.EDGE_WIDTH,
        zorder=1,
    )
    line.get_path().should_simplify = False
    axis.add_patch(
        FancyArrowPatch(
            points[0],
            points[-1],
            # Matplotlib accepts callable connection styles.
            connectionstyle=_EdgeEnd(axis, points, marker_scale),  # pyright: ignore[reportCallIssue]
            arrowstyle="-|>",
            mutation_scale=constants.ARROW_SCALE * marker_scale,
            color=color,
            linewidth=0,
            shrinkA=0,
            shrinkB=constants.ARROW_SHRINK * marker_scale,
            zorder=2,
        )
    )

"""Vector publication-quality graph drawing renderers for Torus, Cylinder, dot, and Radial."""

from __future__ import annotations

from collections.abc import Mapping, Sequence, Set as AbstractSet
import math
from typing import Any, Literal

from matplotlib.axes import Axes
from matplotlib.patches import Circle, FancyArrowPatch, Rectangle

from radial_layout.drawing import offset_parallel_polyline
from torus_layout.domain import vertical_bounds
from torus_layout.drawing.geometry import periodic_edge_segments
from torus_layout.drawing.styles import EDGE_STYLES, EdgeStyle
from torus_layout.models import (
    CoordinateResult,
    CrossingResult,
    Graph,
    Node,
    SubdividedGraph,
)

TileMode = Literal["none", "band", "3x3"]


def _short_label(raw: object, max_len: int = 10) -> str:
    text = str(raw)
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "…"


def _edge_style_for_flags(x_wrap: bool, y_wrap: int) -> EdgeStyle:
    if x_wrap and y_wrap > 0:
        return EDGE_STYLES["horizontal_positive_wrap"]
    if x_wrap and y_wrap < 0:
        return EDGE_STYLES["horizontal_negative_wrap"]
    if x_wrap:
        return EDGE_STYLES["horizontal_wrap"]
    if y_wrap > 0:
        return EDGE_STYLES["positive_wrap"]
    if y_wrap < 0:
        return EDGE_STYLES["negative_wrap"]
    return EDGE_STYLES["normal"]


def _draw_arrow_segment(
    ax: Axes,
    start: tuple[float, float],
    end: tuple[float, float],
    *,
    color: str,
    linestyle: str | tuple[float, tuple[float, ...]],
    linewidth: float,
    alpha: float,
    arrow: bool,
    shrink_a: float = 0.0,
    shrink_b: float = 0.0,
    zorder: float = 2,
) -> None:
    if math.dist(start, end) <= 1e-9:
        return
    patch = FancyArrowPatch(
        start,
        end,
        arrowstyle="-|>" if arrow else "-",
        mutation_scale=7.0 if arrow else 1.0,
        shrinkA=shrink_a,
        shrinkB=shrink_b,
        color=color,
        linestyle=linestyle,
        linewidth=linewidth,
        alpha=alpha,
        capstyle="round",
        joinstyle="round",
        zorder=zorder,
        clip_on=True,
    )
    ax.add_patch(patch)


def draw_torus_axes(
    ax: Axes,
    sub: SubdividedGraph,
    crossing: CrossingResult,
    coords: CoordinateResult,
    *,
    tile_mode: TileMode = "band",
    labels: Mapping[Node, str] | None = None,
    show_labels: bool = True,
    node_radius_pt: float = 6.5,
    edge_width: float = 0.9,
    font_size: float = 5.5,
    band_pad_x: float = 0.65,
    band_pad_y: float = 0.85,
) -> None:
    """Render a Torus or Cylinder layout onto a Matplotlib Axes in pure vector graphics."""
    width = len(sub.layers)
    height = coords.period
    max_layer_n = max((len(nodes) for nodes in sub.layers.values()), default=1)
    ymin, ymax = vertical_bounds(height, max_layer_n)
    x_min, x_max = -0.5, width - 0.5

    orig_set = set(sub.original_nodes)
    pos = coords.positions

    # Auto-cap node radius so crowded, tall, or wide layouts never overlap nodes
    max_dim = max(width, max_layer_n, round(height))
    if len(sub.original_nodes) > 25 or width > 14 or max_layer_n > 5 or height > 8:
        node_radius_pt = min(node_radius_pt, max(2.0, 44.0 / max(1, max_dim)))
        font_size = min(font_size, max(3.4, node_radius_pt * 0.85))
    if tile_mode == "3x3":
        node_radius_pt = min(node_radius_pt, 3.0)

    # Determine tile offsets
    if tile_mode == "3x3":
        shifts = [(ix * width, iy * height) for ix in (-1, 0, 1) for iy in (-1, 0, 1)]
        ax.set_xlim(x_min - width - 0.15, x_max + width + 0.15)
        ax.set_ylim(ymin - height - 0.15, ymax + height + 0.15)
    elif tile_mode == "band":
        shifts = [(ix * width, iy * height) for ix in (-1, 0, 1) for iy in (-1, 0, 1)]
        ax.set_xlim(x_min - band_pad_x, x_max + band_pad_x)
        ax.set_ylim(ymin - band_pad_y, ymax + band_pad_y)
    else:
        shifts = [(0.0, 0.0)]
        ax.set_xlim(x_min - 0.15, x_max + 0.15)
        ax.set_ylim(ymin - 0.25, ymax + 0.25)

    # Shaded surrounding background for band or 3x3
    if tile_mode in ("band", "3x3"):
        xlim = ax.get_xlim()
        ylim = ax.get_ylim()
        ax.add_patch(
            Rectangle(
                (xlim[0], ylim[0]),
                xlim[1] - xlim[0],
                ylim[1] - ylim[0],
                facecolor="#F3F4F6",
                edgecolor="none",
                zorder=0,
            )
        )
        ax.add_patch(
            Rectangle(
                (x_min, ymin),
                width,
                height,
                facecolor="white",
                edgecolor="none",
                zorder=0.5,
            )
        )

    # Precompute segments per edge in fundamental domain
    for sx, sy in shifts:
        is_center = sx == 0.0 and sy == 0.0
        alpha_e = 0.88 if is_center else (0.24 if tile_mode == "3x3" else 0.28)
        alpha_n = 1.0 if is_center else (0.28 if tile_mode == "3x3" else 0.30)

        for u, v in sub.graph.edges:
            hw = int(sub.torus_flags.get((u, v), False))
            vw = crossing.winding_numbers.get((u, v), 0)
            style = _edge_style_for_flags(bool(hw), vw)
            segs = periodic_edge_segments(
                pos[u],
                pos[v],
                x_min=x_min,
                x_max=x_max,
                y_min=ymin,
                y_max=ymax,
                horizontal_winding=hw,
                vertical_winding=vw,
            )
            for idx_s, (a, b) in enumerate(segs):
                p0 = (a[0] + sx, a[1] + sy)
                p1 = (b[0] + sx, b[1] + sy)
                is_last = idx_s == len(segs) - 1
                arrow = is_last and (v in orig_set)
                sa = node_radius_pt * 0.7 if (idx_s == 0 and u in orig_set) else 0.0
                sb = node_radius_pt * 0.85 if arrow else 0.0
                _draw_arrow_segment(
                    ax,
                    p0,
                    p1,
                    color=style["color"] if is_center else "#6B7280",
                    linestyle=style["linestyle"] if is_center else "-",
                    linewidth=edge_width if is_center else edge_width * 0.75,
                    alpha=alpha_e,
                    arrow=arrow,
                    shrink_a=sa,
                    shrink_b=sb,
                    zorder=2 if is_center else 1,
                )

        # Nodes
        xs = [pos[u][0] + sx for u in sub.original_nodes]
        ys = [pos[u][1] + sy for u in sub.original_nodes]
        ax.scatter(
            xs,
            ys,
            s=(node_radius_pt * 2.0) ** 2,
            c="#FFFFFF" if is_center else "#E5E7EB",
            edgecolors="#1F2937" if is_center else "#9CA3AF",
            linewidths=0.75 if is_center else 0.5,
            alpha=alpha_n,
            zorder=4 if is_center else 3,
        )
        if is_center and show_labels:
            for u in sub.original_nodes:
                txt = _short_label(labels[u] if labels and u in labels else u)
                ax.text(
                    pos[u][0],
                    pos[u][1],
                    txt,
                    ha="center",
                    va="center",
                    fontsize=font_size,
                    color="#111827",
                    zorder=5,
                )

    # Fundamental domain boundary lines: left/right (layer direction) vs top/bottom (intra-layer)
    lw_b = 1.0 if tile_mode == "3x3" else 0.85
    ax.plot([x_min, x_min], [ymin, ymax], color="#D55E00", ls="--", lw=lw_b, zorder=6)
    ax.plot([x_max, x_max], [ymin, ymax], color="#D55E00", ls="--", lw=lw_b, zorder=6)
    ax.plot([x_min, x_max], [ymin, ymin], color="#0072B2", ls=":", lw=lw_b, zorder=6)
    ax.plot([x_min, x_max], [ymax, ymax], color="#0072B2", ls=":", lw=lw_b, zorder=6)

    ax.set_aspect("equal", adjustable="box")
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_visible(False)


def draw_dot_axes(
    ax: Axes,
    graph: Graph,
    routes: Sequence[Any],
    *,
    labels: Mapping[Node, str] | None = None,
    show_labels: bool = True,
    highlight_reverse: bool = True,
    node_radius_pt: float = 6.5,
    edge_width: float = 0.9,
    font_size: float = 5.5,
) -> None:
    """Render Graphviz dot routes onto a Matplotlib Axes, highlighting backward edges."""
    node_pos: dict[Node, tuple[float, float]] = {}
    for r in routes:
        u, v = r.edge
        if r.points:
            node_pos[u] = r.points[0]
            node_pos[v] = r.points[-1]
    if not node_pos:
        return

    for r in routes:
        pts = r.points
        if len(pts) < 2:
            continue
        is_rev = pts[-1][0] < pts[0][0] - 1e-6
        color = "#D55E00" if (highlight_reverse and is_rev) else "#333333"
        ls: str | tuple[float, tuple[float, ...]] = (
            (0, (4, 2)) if (highlight_reverse and is_rev) else "-"
        )
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        if len(pts) > 2:
            ax.plot(
                xs[:-1],
                ys[:-1],
                color=color,
                linestyle=ls,
                linewidth=edge_width,
                alpha=0.85,
                zorder=2,
            )
            _draw_arrow_segment(
                ax,
                pts[-2],
                pts[-1],
                color=color,
                linestyle=ls,
                linewidth=edge_width,
                alpha=0.88,
                arrow=True,
                shrink_a=0.0,
                shrink_b=node_radius_pt * 0.85,
                zorder=2,
            )
        else:
            _draw_arrow_segment(
                ax,
                pts[0],
                pts[-1],
                color=color,
                linestyle=ls,
                linewidth=edge_width,
                alpha=0.88,
                arrow=True,
                shrink_a=node_radius_pt * 0.7,
                shrink_b=node_radius_pt * 0.85,
                zorder=2,
            )

    xs_n = [node_pos[u][0] for u in graph.nodes if u in node_pos]
    ys_n = [node_pos[u][1] for u in graph.nodes if u in node_pos]
    ax.scatter(
        xs_n,
        ys_n,
        s=(node_radius_pt * 2.0) ** 2,
        c="#FFFFFF",
        edgecolors="#1F2937",
        linewidths=0.75,
        zorder=4,
    )
    if show_labels:
        for u in graph.nodes:
            if u in node_pos:
                txt = _short_label(labels[u] if labels and u in labels else u)
                ax.text(
                    node_pos[u][0],
                    node_pos[u][1],
                    txt,
                    ha="center",
                    va="center",
                    fontsize=font_size,
                    color="#111827",
                    zorder=5,
                )

    all_x = [p[0] for r in routes for p in r.points]
    all_y = [p[1] for r in routes for p in r.points]
    span_x = max(1.0, max(all_x) - min(all_x))
    span_y = max(1.0, max(all_y) - min(all_y))
    pad_x = max(18.0, span_x * 0.08)
    pad_y = max(24.0, span_y * 0.16, span_x * 0.04)
    ax.set_xlim(min(all_x) - pad_x, max(all_x) + pad_x)
    ax.set_ylim(min(all_y) - pad_y, max(all_y) + pad_y)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_visible(False)


def draw_radial_axes(
    ax: Axes,
    graph: Graph,
    routes: Sequence[Any],
    reversed_edges: AbstractSet[tuple[Any, Any]] | None = None,
    *,
    labels: Mapping[Node, str] | None = None,
    show_labels: bool = True,
    node_radius_pt: float = 6.5,
    edge_width: float = 0.9,
    font_size: float = 5.5,
) -> None:
    """Render Radial drawing routes onto a Matplotlib Axes with concentric layer guides."""
    rev = reversed_edges or set()
    node_pos: dict[Node, tuple[float, float]] = {}
    for r in routes:
        u, v = r.edge
        if r.points:
            node_pos[u] = r.points[0]
            node_pos[v] = r.points[-1]
    if not node_pos:
        return

    # Concentric ring guides
    radii = sorted({round(math.hypot(p[0], p[1]), 4) for p in node_pos.values()})
    for rad in radii:
        if rad > 1e-6:
            ax.add_patch(
                Circle(
                    (0.0, 0.0),
                    rad,
                    fill=False,
                    edgecolor="#E5E7EB",
                    linewidth=0.5,
                    linestyle="-",
                    zorder=0,
                )
            )

    max_r = max((math.hypot(p[0], p[1]) for r in routes for p in r.points), default=1.0)
    route_edges = {r.edge for r in routes}
    base_sep = 0.06 * max(1.0, max_r / 4.0)

    for r in routes:
        pts = r.points
        if len(pts) < 2:
            continue
        is_rev = (
            r.edge in rev
            or (r.edge[1], r.edge[0]) in rev
            and math.hypot(*pts[0]) > math.hypot(*pts[-1]) + 1e-6
        )
        u, v = r.edge
        if (v, u) in route_edges:
            canon_forward = (str(u), str(v)) < (str(v), str(u))
            base_pts = pts if canon_forward else list(reversed(pts))
            total_length = sum(math.dist(a, b) for a, b in zip(base_pts, base_pts[1:]))
            half_sep = min(base_sep, 0.14 * total_length)
            slot = 1.0 if canon_forward else -1.0
            offset_pts = offset_parallel_polyline(
                base_pts,
                slot * half_sep,
                ramp_distance=max(0.3, 4.0 * half_sep),
            )
            pts = offset_pts if canon_forward else list(reversed(offset_pts))
        color = "#D55E00" if is_rev else "#333333"
        ls: str | tuple[float, tuple[float, ...]] = (0, (4, 2)) if is_rev else "-"
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        if len(pts) > 2:
            ax.plot(
                xs[:-1],
                ys[:-1],
                color=color,
                linestyle=ls,
                linewidth=edge_width,
                alpha=0.82,
                zorder=2,
            )
            _draw_arrow_segment(
                ax,
                pts[-2],
                pts[-1],
                color=color,
                linestyle=ls,
                linewidth=edge_width,
                alpha=0.86,
                arrow=True,
                shrink_a=0.0,
                shrink_b=node_radius_pt * 0.85,
                zorder=2,
            )
        else:
            _draw_arrow_segment(
                ax,
                pts[0],
                pts[-1],
                color=color,
                linestyle=ls,
                linewidth=edge_width,
                alpha=0.86,
                arrow=True,
                shrink_a=node_radius_pt * 0.7,
                shrink_b=node_radius_pt * 0.85,
                zorder=2,
            )

    xs_n = [node_pos[u][0] for u in graph.nodes if u in node_pos]
    ys_n = [node_pos[u][1] for u in graph.nodes if u in node_pos]
    ax.scatter(
        xs_n,
        ys_n,
        s=(node_radius_pt * 2.0) ** 2,
        c="#FFFFFF",
        edgecolors="#1F2937",
        linewidths=0.75,
        zorder=4,
    )
    if show_labels:
        for u in graph.nodes:
            if u in node_pos:
                txt = _short_label(labels[u] if labels and u in labels else u)
                ax.text(
                    node_pos[u][0],
                    node_pos[u][1],
                    txt,
                    ha="center",
                    va="center",
                    fontsize=font_size,
                    color="#111827",
                    zorder=5,
                )

    pad = max_r * 0.12 + 0.3
    ax.set_xlim(-max_r - pad, max_r + pad)
    ax.set_ylim(-max_r - pad, max_r + pad)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_visible(False)


def draw_cylindrical_axes(
    ax: Axes,
    result: Any,
    *,
    tile_mode: TileMode = "band",
    labels: Mapping[Node, str] | None = None,
    show_labels: bool = True,
    node_radius_pt: float = 6.5,
    edge_width: float = 0.9,
    font_size: float = 5.5,
    band_pad_x: float = 0.65,
) -> None:
    """Render a Cylindrical (Bachmaier 2008/2011/2012) layout matching draw_torus_axes."""
    sub = result.subdivided
    coords = result.coordinates
    k = max(1, sub.layer_count)
    left_seam = -0.5
    right_seam = k - 0.5
    min_y = coords.min_y
    max_y = coords.max_y
    height = max(1.0, max_y - min_y)
    pad_y = max(0.35, 0.06 * height)
    y_lo = min_y - pad_y
    y_hi = max_y + pad_y
    pos = coords.positions
    node_to_layer = sub.node_to_layer

    max_layer_n = max((len(nodes) for nodes in sub.layers.values()), default=1)
    max_dim = max(k, max_layer_n, round(height))
    if len(sub.original_nodes) > 25 or k > 14 or max_layer_n > 5 or height > 8:
        node_radius_pt = min(node_radius_pt, max(2.0, 44.0 / max(1, max_dim)))
        font_size = min(font_size, max(3.4, node_radius_pt * 0.85))

    if tile_mode in ("band", "3x3"):
        shifts = (-float(k), 0.0, float(k))
        ax.set_xlim(left_seam - band_pad_x, right_seam + band_pad_x)
        ax.set_ylim(y_hi, y_lo)
        xlim = ax.get_xlim()
        ax.add_patch(
            Rectangle(
                (xlim[0], y_lo),
                xlim[1] - xlim[0],
                y_hi - y_lo,
                facecolor="#F3F4F6",
                edgecolor="none",
                zorder=0,
            )
        )
        ax.add_patch(
            Rectangle(
                (left_seam, y_lo),
                float(k),
                y_hi - y_lo,
                facecolor="white",
                edgecolor="none",
                zorder=0.5,
            )
        )
    else:
        shifts = (0.0,)
        ax.set_xlim(left_seam - 0.15, right_seam + 0.15)
        ax.set_ylim(y_hi, y_lo)

    # Vertical layer guides (fundamental domain only, matching Radial/Toroidal)
    for layer in range(k):
        lx = float(layer)
        if ax.get_xlim()[0] <= lx <= ax.get_xlim()[1]:
            ax.plot(
                (lx, lx),
                (y_lo, y_hi),
                color="#E5E7EB",
                linewidth=0.5,
                alpha=1.0,
                zorder=1,
            )

    terminal_segments = {
        (path[-2], path[-1]) for path in sub.edge_paths.values() if len(path) >= 2
    }
    style = EDGE_STYLES["normal"]

    for u, v in sub.edges:
        pu = pos[u]
        pv = pos[v]
        wraps = k > 1 and node_to_layer[u] == k - 1 and node_to_layer[v] == 0
        is_terminal = (u, v) in terminal_segments

        if not wraps:
            for offset_x in shifts:
                is_center = offset_x == 0.0
                a = (pu[0] + offset_x, pu[1])
                b = (pv[0] + offset_x, pv[1])
                if (
                    max(a[0], b[0]) < ax.get_xlim()[0]
                    or min(a[0], b[0]) > ax.get_xlim()[1]
                ):
                    continue
                _draw_arrow_segment(
                    ax,
                    a,
                    b,
                    color=style["color"] if is_center else "#64748B",
                    linestyle=style["linestyle"],
                    linewidth=edge_width,
                    alpha=0.88 if is_center else 0.28,
                    arrow=is_terminal,
                    shrink_a=0.0,
                    shrink_b=node_radius_pt * 0.85 if is_terminal else 0.0,
                    zorder=2 if is_center else 1.5,
                )
        else:
            dx = (pv[0] + k) - pu[0]
            t = (right_seam - pu[0]) / dx
            y_seam = pu[1] + t * (pv[1] - pu[1])
            # Center domain pieces
            _draw_arrow_segment(
                ax,
                pu,
                (right_seam, y_seam),
                color=style["color"],
                linestyle=style["linestyle"],
                linewidth=edge_width,
                alpha=0.88,
                arrow=False,
                zorder=2,
            )
            _draw_arrow_segment(
                ax,
                (left_seam, y_seam),
                pv,
                color=style["color"],
                linestyle=style["linestyle"],
                linewidth=edge_width,
                alpha=0.88,
                arrow=is_terminal,
                shrink_a=0.0,
                shrink_b=node_radius_pt * 0.85 if is_terminal else 0.0,
                zorder=2,
            )
            if tile_mode in ("band", "3x3"):
                _draw_arrow_segment(
                    ax,
                    (pu[0] - k, pu[1]),
                    (left_seam, y_seam),
                    color="#64748B",
                    linestyle=style["linestyle"],
                    linewidth=edge_width,
                    alpha=0.28,
                    arrow=False,
                    zorder=1.5,
                )
                _draw_arrow_segment(
                    ax,
                    (right_seam, y_seam),
                    (pv[0] + k, pv[1]),
                    color="#64748B",
                    linestyle=style["linestyle"],
                    linewidth=edge_width,
                    alpha=0.28,
                    arrow=is_terminal,
                    shrink_a=0.0,
                    shrink_b=node_radius_pt * 0.85 if is_terminal else 0.0,
                    zorder=1.5,
                )

    for offset_x in shifts:
        is_center = offset_x == 0.0
        xs = [pos[u][0] + offset_x for u in sub.original_nodes]
        ys = [pos[u][1] for u in sub.original_nodes]
        ax.scatter(
            xs,
            ys,
            s=(node_radius_pt * 2.0) ** 2,
            c="#FFFFFF" if is_center else "#E2E8F0",
            edgecolors="#1F2937" if is_center else "#94A3B8",
            linewidths=0.75,
            alpha=1.0 if is_center else 0.30,
            zorder=4 if is_center else 3,
        )
        if show_labels and is_center:
            for u in sub.original_nodes:
                txt = _short_label(labels[u] if labels and u in labels else u)
                ax.text(
                    pos[u][0],
                    pos[u][1],
                    txt,
                    ha="center",
                    va="center",
                    fontsize=font_size,
                    color="#111827",
                    zorder=5,
                )

    ax.set_aspect("equal", adjustable="box")
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_visible(False)

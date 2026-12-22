"""循環階層（円筒）レイアウトの左→右 2D 展開図描画。"""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.patches import FancyArrowPatch

from . import constants
from .models import CylindricalCoordinates, Edge, Node, ProperCyclicGraph


def _draw_segment(
    axis: Axes,
    p0: tuple[float, float],
    p1: tuple[float, float],
    *,
    color: str,
    alpha: float,
    with_arrow: bool,
    shrink_b: float = 0.0,
) -> None:
    if with_arrow:
        patch = FancyArrowPatch(
            p0,
            p1,
            arrowstyle="-|>",
            mutation_scale=constants.ARROW_SCALE,
            linewidth=constants.EDGE_WIDTH,
            color=color,
            alpha=alpha,
            shrinkA=0.0,
            shrinkB=shrink_b,
            zorder=2,
        )
        axis.add_patch(patch)
    else:
        axis.plot(
            (p0[0], p1[0]),
            (p0[1], p1[1]),
            color=color,
            linewidth=constants.EDGE_WIDTH,
            linestyle=constants.EDGE_LINESTYLE,
            alpha=alpha,
            solid_capstyle="round",
            zorder=2,
        )


def create_cylindrical_figure(
    graph: ProperCyclicGraph,
    coordinates: CylindricalCoordinates,
    *,
    draw_dummy_nodes: bool = constants.DEFAULT_DRAW_DUMMY_NODES,
    tile_surroundings: bool = constants.DEFAULT_TILE_SURROUNDINGS,
    show_layer_labels: bool = True,
    labels: Mapping[Node, str] | None = None,
    layer_gap: float = constants.LAYER_GAP,
    title: str | None = None,
    figsize: tuple[float, float] | None = None,
) -> Figure:
    """左→右の 2D 展開図（Intermediate Drawing）の Figure を生成する。"""
    k = max(1, graph.layer_count)
    period_x = k * layer_gap
    left_seam = -0.5 * layer_gap
    right_seam = left_seam + period_x
    min_y = coordinates.min_y
    max_y = coordinates.max_y
    span_y = max(1.0, max_y - min_y)

    margin_x = constants.DRAWING_MARGIN_X * layer_gap
    margin_y = constants.DRAWING_MARGIN_Y
    if tile_surroundings:
        tile_pad = 0.35 * period_x
        x_lo = left_seam - tile_pad - 0.15 * layer_gap
        x_hi = right_seam + tile_pad + 0.15 * layer_gap
    else:
        x_lo = left_seam - margin_x
        x_hi = right_seam + margin_x
    y_lo = min_y - margin_y
    y_hi = max_y + margin_y

    if figsize is None:
        width_units = max(2.0, x_hi - x_lo)
        height_units = max(2.0, y_hi - y_lo)
        scale = min(
            constants.FIGURE_MAX_WIDTH / width_units,
            constants.FIGURE_MAX_HEIGHT / height_units,
            1.15,
        )
        scale = max(scale, 0.55)
        figsize = (
            max(4.5, width_units * scale),
            max(3.6, height_units * scale),
        )

    figure, axis = plt.subplots(figsize=figsize)
    axis.set_xlim(x_lo, x_hi)
    # 層内インデックス 0 が上に来るよう y 軸を反転する。
    axis.set_ylim(y_hi, y_lo)
    axis.set_aspect("equal", adjustable="box")
    axis.axis("off")

    # 層ガイド線と左右周期境界線。
    for layer in range(k):
        lx = layer * layer_gap
        axis.plot(
            (lx, lx),
            (min_y - 0.35, max_y + 0.35),
            color=constants.GUIDE_COLOR,
            linewidth=constants.GUIDE_WIDTH,
            linestyle=constants.GUIDE_LINESTYLE,
            zorder=0,
        )
        if show_layer_labels:
            axis.text(
                lx,
                min_y - 0.45,
                f"L{layer}",
                ha="center",
                va="bottom",
                fontsize=8.5,
                color="#57606a",
            )

    for seam_x in (left_seam, right_seam):
        axis.plot(
            (seam_x, seam_x),
            (min_y - 0.38, max_y + 0.38),
            color=constants.SEAM_COLOR,
            linewidth=constants.SEAM_WIDTH,
            linestyle=constants.SEAM_LINESTYLE,
            zorder=1,
        )

    # 矢印の終端をノード半径ぶん手前に止める。
    node_radius_pt = math.sqrt(constants.NODE_SIZE) * 0.5 + constants.NODE_EDGE_WIDTH
    pos = coordinates.positions
    terminal_segments: set[Edge] = {
        (path[-2], path[-1]) for path in graph.edge_paths.values() if len(path) >= 2
    }

    offsets = (-period_x, 0.0, period_x) if tile_surroundings else (0.0,)

    for u, v in graph.edges:
        pu = pos[u]
        pv = pos[v]
        lu = graph.node_to_layer[u]
        lv = graph.node_to_layer[v]
        wraps = k > 1 and lu == k - 1 and lv == 0
        is_terminal = (u, v) in terminal_segments

        for offset_x in offsets:
            alpha = 1.0 if offset_x == 0.0 else constants.SURROUNDING_ALPHA
            color = constants.EDGE_COLOR if offset_x == 0.0 else "#7a828c"
            if not wraps:
                a = (pu[0] + offset_x, pu[1])
                b = (pv[0] + offset_x, pv[1])
                if offset_x != 0.0 and (
                    max(a[0], b[0]) < x_lo or min(a[0], b[0]) > x_hi
                ):
                    continue
                _draw_segment(
                    axis,
                    a,
                    b,
                    color=color,
                    alpha=alpha,
                    with_arrow=is_terminal,
                    shrink_b=node_radius_pt if is_terminal else 0.0,
                )
            elif offset_x == 0.0:
                # 右端 seam から出て、同じ傾きのまま左端 seam から入る 2 線分に分割。
                dx = (pv[0] + period_x) - pu[0]
                t = (right_seam - pu[0]) / dx
                y_seam = pu[1] + t * (pv[1] - pu[1])
                _draw_segment(
                    axis,
                    pu,
                    (right_seam, y_seam),
                    color=color,
                    alpha=1.0,
                    with_arrow=False,
                )
                _draw_segment(
                    axis,
                    (left_seam, y_seam),
                    pv,
                    color=color,
                    alpha=1.0,
                    with_arrow=is_terminal,
                    shrink_b=node_radius_pt if is_terminal else 0.0,
                )
            else:
                # 周辺タイルは切れ目なしで連続描画する。
                a = (pu[0] + offset_x, pu[1])
                b = (pv[0] + period_x + offset_x, pv[1])
                if max(a[0], b[0]) < x_lo or min(a[0], b[0]) > x_hi:
                    continue
                _draw_segment(
                    axis,
                    a,
                    b,
                    color=color,
                    alpha=alpha,
                    with_arrow=is_terminal,
                    shrink_b=node_radius_pt if is_terminal else 0.0,
                )

    # 周辺タイルのノード（薄い表示）。
    if tile_surroundings:
        for offset_x in (-period_x, period_x):
            xs: list[float] = []
            ys: list[float] = []
            for v in graph.original_nodes:
                vx = pos[v][0] + offset_x
                if x_lo <= vx <= x_hi:
                    xs.append(vx)
                    ys.append(pos[v][1])
            if xs:
                axis.scatter(
                    xs,
                    ys,
                    s=constants.NODE_SIZE,
                    c="#eceff2",
                    edgecolors="#adb5bd",
                    linewidths=constants.NODE_EDGE_WIDTH,
                    alpha=constants.SURROUNDING_ALPHA,
                    zorder=3,
                )

    # 元頂点。
    ox = [pos[v][0] for v in graph.original_nodes]
    oy = [pos[v][1] for v in graph.original_nodes]
    axis.scatter(
        ox,
        oy,
        s=constants.NODE_SIZE,
        c=constants.NODE_COLOR,
        edgecolors=constants.NODE_EDGE_COLOR,
        linewidths=constants.NODE_EDGE_WIDTH,
        zorder=4,
    )
    for v in graph.original_nodes:
        text = str(v) if labels is None else labels.get(v, str(v))
        axis.text(
            pos[v][0],
            pos[v][1],
            text,
            ha="center",
            va="center",
            fontsize=constants.FONT_SIZE if span_y < 30 else 8.0,
            color="#1f2328",
            zorder=5,
        )

    if draw_dummy_nodes and graph.dummy_nodes:
        dx_list = [pos[d][0] for d in graph.dummy_nodes]
        dy_list = [pos[d][1] for d in graph.dummy_nodes]
        axis.scatter(
            dx_list,
            dy_list,
            s=constants.DUMMY_NODE_SIZE,
            marker="s",
            c="#ffffff",
            edgecolors="#6e7781",
            linewidths=0.8,
            zorder=4,
        )

    if title:
        axis.set_title(title, fontsize=11.0, pad=10.0)

    figure.tight_layout()
    return figure


def draw_cylindrical_graph(
    graph: ProperCyclicGraph,
    coordinates: CylindricalCoordinates,
    *,
    save_path: str | Path | None = None,
    show: bool = constants.DEFAULT_SHOW_DRAWING,
    draw_dummy_nodes: bool = constants.DEFAULT_DRAW_DUMMY_NODES,
    tile_surroundings: bool = constants.DEFAULT_TILE_SURROUNDINGS,
    show_layer_labels: bool = True,
    labels: Mapping[Node, str] | None = None,
    title: str | None = None,
) -> None:
    """左→右の 2D 展開図を描画し、必要に応じて保存・表示する。"""
    figure = create_cylindrical_figure(
        graph,
        coordinates,
        draw_dummy_nodes=draw_dummy_nodes,
        tile_surroundings=tile_surroundings,
        show_layer_labels=show_layer_labels,
        labels=labels,
        title=title,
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

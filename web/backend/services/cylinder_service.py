"""循環階層パイプラインの円筒展開図を Web 描画用に変換する。"""

from itertools import pairwise
from time import perf_counter

from cylindrical_layout.constants import DRAWING_MARGIN_Y, LAYER_GAP
from cylindrical_layout.models import DummyNode, Node
from cylindrical_layout.pipeline import run_pipeline
from layout_common.metrics import Route, completed_metrics
from torus_layout.drawing.geometry import periodic_edge_segments

from ..schemas import (
    CylinderLayoutRequest,
    CylinderLayoutResponse,
    Point2D,
    TorusBounds,
    TorusEdgeItem,
    TorusMetrics,
    TorusNodeItem,
    TorusSegmentItem,
)


def compute_cylinder_layout(request: CylinderLayoutRequest) -> CylinderLayoutResponse:
    started = perf_counter()
    result = run_pipeline(request.nodes, request.edges)
    elapsed = perf_counter() - started
    graph = result.subdivided
    coordinates = result.coordinates
    # ネイティブの描画と同様に層内インデックス 0 を上に置く。
    positions = {node: (x, -y) for node, (x, y) in coordinates.positions.items()}
    width = graph.layer_count * LAYER_GAP
    x_min = -0.5 * LAYER_GAP
    y_min = -coordinates.max_y - DRAWING_MARGIN_Y
    y_max = -coordinates.min_y + DRAWING_MARGIN_Y
    bounds = TorusBounds(
        x_min=x_min,
        x_max=x_min + width,
        y_min=y_min,
        y_max=y_max,
        width=width,
        height=y_max - y_min,
        layer_count=graph.layer_count,
    )

    dummy_prefix = "dummy:"
    while any(
        isinstance(node, str) and node.startswith(dummy_prefix)
        for node in request.nodes
    ):
        dummy_prefix += ":"
    ids = {
        node: f"{dummy_prefix}{index}" if isinstance(node, DummyNode) else node
        for index, node in enumerate(graph.nodes)
    }

    nodes = [
        TorusNodeItem(
            id=ids[node],
            label="" if node in graph.dummy_nodes else str(node),
            x=positions[node][0],
            y=positions[node][1],
            layer=graph.node_to_layer[node],
            is_dummy=node in graph.dummy_nodes,
        )
        for node in graph.nodes
    ]
    routes: list[Route] = []
    edges: list[TorusEdgeItem] = []
    for index, edge in enumerate(result.original_edges):
        chain: tuple[Node, ...] = graph.edge_paths[edge]
        points = [positions[chain[0]]]
        pieces = []
        segments = []
        wraps = 0
        for step, (u, v) in enumerate(pairwise(chain), start=1):
            horizontal = int(graph.node_to_layer[v] <= graph.node_to_layer[u])
            wraps += horizontal
            x, y = positions[v]
            points.append((x + wraps * width, y))
            clipped = periodic_edge_segments(
                positions[u],
                positions[v],
                x_min=bounds.x_min,
                x_max=bounds.x_max,
                y_min=bounds.y_min,
                y_max=bounds.y_max,
                horizontal_winding=horizontal,
                vertical_winding=0,
            )
            pieces.extend(clipped)
            for piece_index, (a, b) in enumerate(clipped, start=1):
                segments.append(
                    TorusSegmentItem(
                        source_pos=Point2D(x=a[0], y=a[1]),
                        target_pos=Point2D(x=b[0], y=b[1]),
                        style="horizontal_wrap" if horizontal else "normal",
                        horizontal_wrap=horizontal,
                        vertical_winding=0,
                        has_arrow=step == len(chain) - 1
                        and piece_index == len(clipped),
                    )
                )
        routes.append(
            Route(edge, points, pieces, points, x_wraps=wraps, x_segments=wraps)
        )
        edges.append(
            TorusEdgeItem(
                id=f"c{index}",
                source=ids[edge[0]],
                target=ids[edge[1]],
                chain=[ids[node] for node in chain],
                segments=segments,
            )
        )

    metrics = completed_metrics(routes, (x_min, y_min, width, bounds.height))
    return CylinderLayoutResponse(
        bounds=bounds,
        nodes=nodes,
        edges=edges,
        layer_method=result.leveling.method,
        metrics=TorusMetrics(
            crossings=metrics["geometric_crossings"],
            bends=metrics["bends"],
            reverse_direction_edges=0,
            horizontal_wraps=metrics["x_seam_events"],
            vertical_wraps=0,
            layer_count=graph.layer_count,
            dummy_nodes=len(graph.dummy_nodes),
            total_edge_length=metrics["total_edge_length"],
            layout_seconds=elapsed,
        ),
    )

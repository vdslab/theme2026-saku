"""提案手法（CP-SAT 平坦トーラス杉山フレームワーク）の Web API サービス。"""

from time import perf_counter

from layout_common.metrics import completed_metrics, torus_routes
from torus_layout.domain import vertical_bounds
from torus_layout.drawing.geometry import periodic_edge_segments
from torus_layout.models import (
    Edge,
    Graph,
    Node,
    PipelineConfig,
    SolverOptions,
    SubdividedGraph,
)
from torus_layout.pipeline import run_pipeline

from ..schemas import (
    DEFAULT_WORKERS,
    Point2D,
    SolverStatusStr,
    TorusBounds,
    TorusEdgeItem,
    TorusEdgeStyle,
    TorusLayoutRequest,
    TorusLayoutResponse,
    TorusMetrics,
    TorusNodeItem,
    TorusSegmentItem,
    TorusSolverInfo,
)


def _edge_style(horizontal_wrap: int, vertical_winding: int) -> TorusEdgeStyle:
    if horizontal_wrap and vertical_winding > 0:
        return "horizontal_positive_wrap"
    if horizontal_wrap and vertical_winding < 0:
        return "horizontal_negative_wrap"
    if horizontal_wrap:
        return "horizontal_wrap"
    if vertical_winding > 0:
        return "positive_wrap"
    if vertical_winding < 0:
        return "negative_wrap"
    return "normal"


def _trace_chains(graph: Graph, subdivided: SubdividedGraph) -> dict[Edge, list[Node]]:
    children = iter(subdivided.graph.edges)
    originals = set(graph.nodes)
    paths: dict[Edge, list[Node]] = {}
    for source, target in graph.edges:
        chain: list[Node] = [source]
        while True:
            segment = next(children, None)
            if segment is None or segment[0] != chain[-1]:
                raise ValueError("broken edge chain in subdivision")
            node = segment[1]
            chain.append(node)
            if node in originals:
                if node != target:
                    raise ValueError("incorrect original endpoint in subdivision")
                break
        paths[source, target] = chain
    return paths


def _combine_status(
    search_status: SolverStatusStr | None,
    balance_status: SolverStatusStr | None,
) -> SolverStatusStr:
    if search_status == "OPTIMAL" and balance_status == "OPTIMAL":
        return "OPTIMAL"
    if search_status in ("OPTIMAL", "FEASIBLE") and balance_status in (
        "OPTIMAL",
        "FEASIBLE",
    ):
        return "FEASIBLE"
    if search_status == "INFEASIBLE" or balance_status == "INFEASIBLE":
        return "INFEASIBLE"
    return "UNKNOWN"


def compute_torus_layout(request: TorusLayoutRequest) -> TorusLayoutResponse:
    """CP-SAT バックエンドで平坦トーラスレイアウトを計算し、描画用座標と指標を返す。"""
    started = perf_counter()
    graph = Graph(tuple(request.nodes), tuple(request.edges))
    config = PipelineConfig(
        solver="cpsat",
        balance_method="diff",
        sifting_method="paper-54",
        seam_method="joint",
        coordinate_method="brandes_koepf_blocks_unsplit",
        solver_options=SolverOptions(
            max_time_in_seconds=request.time_limit_seconds,
            num_search_workers=DEFAULT_WORKERS,
        ),
    )
    result = run_pipeline(graph, config)
    total_seconds = perf_counter() - started
    if result is None:
        raise RuntimeError(
            "Failed to find a valid torus layer assignment within budget"
        )

    subdivided = result.subdivided
    layers = subdivided.layers
    sorted_layers = sorted(layers.keys())
    num_layers = len(sorted_layers)
    max_layer_size = max((len(nodes) for nodes in layers.values()), default=1)
    period = float(result.coordinates.period)
    x_min, x_max = -0.5, num_layers - 0.5
    y_min, y_max = vertical_bounds(period, max_layer_size)

    node_to_layer = {
        node: layer for layer, layer_nodes in layers.items() for node in layer_nodes
    }
    dummy_set = subdivided.dummy_nodes
    positions = result.coordinates.positions

    node_items: list[TorusNodeItem] = []
    for node in subdivided.graph.nodes:
        if node not in positions:
            continue
        px, py = positions[node]
        is_dummy = node in dummy_set
        node_items.append(
            TorusNodeItem(
                id=node,
                label="" if is_dummy else str(node),
                x=float(px),
                y=float(py),
                layer=int(node_to_layer[node]),
                is_dummy=is_dummy,
            )
        )

    chains = _trace_chains(graph, subdivided)
    routes, route_bounds = torus_routes(
        chains, subdivided, result.crossing, result.coordinates
    )
    metrics_dict = completed_metrics(routes, route_bounds)
    reverse_edges = sum(
        1
        for route in routes
        if any(b[0] < a[0] for a, b in zip(route.points, route.points[1:]))
    )

    edge_items: list[TorusEdgeItem] = []
    for edge_index, (source, target) in enumerate(graph.edges):
        chain = chains[source, target]
        segments: list[TorusSegmentItem] = []
        for u, v in zip(chain, chain[1:]):
            horizontal = int(subdivided.torus_flags.get((u, v), False))
            vertical = int(result.crossing.winding_numbers.get((u, v), 0))
            style = _edge_style(horizontal, vertical)
            pieces = periodic_edge_segments(
                positions[u],
                positions[v],
                x_min=x_min,
                x_max=x_max,
                y_min=y_min,
                y_max=y_max,
                horizontal_winding=horizontal,
                vertical_winding=vertical,
            )
            for piece_index, (p_start, p_end) in enumerate(pieces):
                segments.append(
                    TorusSegmentItem(
                        source_pos=Point2D(x=float(p_start[0]), y=float(p_start[1])),
                        target_pos=Point2D(x=float(p_end[0]), y=float(p_end[1])),
                        style=style,
                        horizontal_wrap=horizontal,
                        vertical_winding=vertical,
                        has_arrow=(v not in dummy_set)
                        and (piece_index == len(pieces) - 1),
                    )
                )
        edge_items.append(
            TorusEdgeItem(
                id=f"e{edge_index}",
                source=source,
                target=target,
                chain=list(chain),
                segments=segments,
            )
        )

    combined_status = _combine_status(
        result.search.normalized_status,
        result.assignment.normalized_status,
    )
    return TorusLayoutResponse(
        bounds=TorusBounds(
            x_min=x_min,
            x_max=x_max,
            y_min=y_min,
            y_max=y_max,
            width=float(num_layers),
            height=period,
            layer_count=num_layers,
        ),
        nodes=node_items,
        edges=edge_items,
        solver=TorusSolverInfo(
            status=combined_status,
            search_status=result.search.normalized_status,
            balance_status=result.assignment.normalized_status,
            search_seconds=float(result.search.runtime),
            balance_seconds=float(result.balance_time),
            total_seconds=total_seconds,
            layer_count=result.search.layer_count,
            torus_count=result.search.torus_count,
        ),
        metrics=TorusMetrics(
            crossings=int(metrics_dict["geometric_crossings"]),
            bends=int(metrics_dict["bends"]),
            reverse_direction_edges=int(reverse_edges),
            horizontal_wraps=int(metrics_dict["x_seam_events"]),
            vertical_wraps=int(metrics_dict["y_seam_events"]),
            layer_count=num_layers,
            dummy_nodes=len(dummy_set),
            total_edge_length=float(metrics_dict["total_edge_length"]),
            layout_seconds=total_seconds,
        ),
        seam_method_used=result.seam_method_used,
    )

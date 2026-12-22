"""比較手法（Bachmaier 2007 放射型 Sugiyama レイアウト）の Web API サービス。"""

from collections import Counter
from time import perf_counter

from layout_common.cycle_removal import remove_cycles
from layout_common.hierarchy import insert_dummy_nodes
from layout_common.metrics import (
    completed_metrics,
    planar_route,
    radial_drawing_metrics,
)
from radial_layout import coordinate_assignment as radial_coordinates
from radial_layout import crossing_reduction as radial_crossing
from radial_layout.curves import sample_chain, sampling_steps
from radial_layout.layer_assignment import assign_layers as assign_radial_layers

from ..schemas import (
    Point2D,
    RadialBounds,
    RadialEdgeItem,
    RadialLayoutRequest,
    RadialLayoutResponse,
    RadialMetrics,
    RadialNodeItem,
)


def compute_radial_layout(request: RadialLayoutRequest) -> RadialLayoutResponse:
    """放射型 Sugiyama レイアウトを計算し、同心円座標・らせん点列・指標を返す。"""
    started = perf_counter()
    nodes_tuple = tuple(request.nodes)
    edges_tuple = tuple(request.edges)

    acyclic = remove_cycles(nodes_tuple, edges_tuple)
    layout_edges = tuple(dict.fromkeys(acyclic.edges))
    ranks = assign_radial_layers(acyclic.nodes, layout_edges)
    proper = insert_dummy_nodes(acyclic.nodes, layout_edges, ranks)
    embedding = radial_crossing.reduce_crossings(proper.layers, proper.edges)
    positions = radial_coordinates.assign_coordinates(embedding)
    elapsed = perf_counter() - started

    steps = sampling_steps(positions.polar, positions.winding)
    centerlines = {
        edge: planar_route(
            edge,
            sample_chain(chain, positions.polar, positions.winding, steps),
        )
        for edge, chain in proper.chains.items()
    }

    multiplicities: Counter[tuple[int | str, int | str]] = Counter()
    routes = []
    edge_items: list[RadialEdgeItem] = []
    for index, edge in enumerate(edges_tuple):
        is_reversed = edge in acyclic.reversed_edges
        layout_edge = (edge[1], edge[0]) if is_reversed else edge
        multiplicities[layout_edge] += 1
        points = centerlines[layout_edge].points
        oriented_points = list(reversed(points)) if is_reversed else list(points)
        routes.append(planar_route(edge, oriented_points))
        edge_items.append(
            RadialEdgeItem(
                id=f"r{index}",
                source=edge[0],
                target=edge[1],
                points=[
                    Point2D(x=float(px), y=float(py)) for px, py in oriented_points
                ],
                is_reversed=is_reversed,
            )
        )

    base_metrics = completed_metrics(routes, bends=False, geometry=False)
    drawing_metrics = radial_drawing_metrics(
        centerlines, multiplicities, proper.chains, positions
    )

    dummy_set = set(proper.dummy_nodes)
    node_layers = {
        node: layer for layer, members in proper.layers.items() for node in members
    }
    node_items: list[RadialNodeItem] = []
    all_xs: list[float] = []
    all_ys: list[float] = []
    for node, (px, py) in positions.cartesian.items():
        r, theta = positions.polar[node]
        is_dummy = node in dummy_set
        all_xs.append(float(px))
        all_ys.append(float(py))
        node_items.append(
            RadialNodeItem(
                id=node if isinstance(node, (int, str)) else str(node),
                label="" if is_dummy else str(node),
                x=float(px),
                y=float(py),
                radius=float(r),
                angle=float(theta),
                layer=int(node_layers[node]),
                is_dummy=is_dummy,
            )
        )
    for item in edge_items:
        for pt in item.points:
            all_xs.append(pt.x)
            all_ys.append(pt.y)

    max_radius = max((float(v) for v in positions.radii.values()), default=1.0)
    x_min = min(all_xs, default=-1.0)
    x_max = max(all_xs, default=1.0)
    y_min = min(all_ys, default=-1.0)
    y_max = max(all_ys, default=1.0)

    return RadialLayoutResponse(
        bounds=RadialBounds(
            x_min=x_min,
            x_max=x_max,
            y_min=y_min,
            y_max=y_max,
            max_radius=max_radius,
        ),
        radii={int(k): float(v) for k, v in positions.radii.items()},
        nodes=node_items,
        edges=edge_items,
        metrics=RadialMetrics(
            crossings=int(drawing_metrics["geometric_crossings"]),
            combinatorial_crossings=embedding.crossings,
            bends=int(drawing_metrics["bends"]),
            reverse_direction_edges=len(acyclic.reversed_edges),
            layer_count=len(proper.layers),
            dummy_nodes=len(proper.dummy_nodes),
            total_edge_length=float(base_metrics["total_edge_length"]),
            layout_seconds=elapsed,
        ),
    )

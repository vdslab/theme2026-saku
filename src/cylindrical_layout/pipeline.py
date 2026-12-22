"""Bachmaier ら（2008 / 2011 / 2012）の循環階層（円筒）描画パイプライン。"""

from __future__ import annotations

from collections.abc import Sequence
from time import perf_counter

from . import constants
from .coordinate_assignment import assign_coordinates
from .crossing_reduction import reduce_crossings
from .layer_assignment import assign_layers, normalize_simple_digraph
from .models import (
    CrossingMethod,
    CylindricalPipelineResult,
    Edge,
    LayerMethod,
    Node,
)
from .subdivision import insert_dummy_nodes


def run_pipeline(
    nodes: Sequence[Node],
    edges: Sequence[Edge],
    *,
    layer_count: int | None = None,
    capacity: int | None = None,
    layer_method: LayerMethod = constants.DEFAULT_LAYER_METHOD,
    max_starts: int = constants.DEFAULT_MAX_STARTS,
    max_iterations: int = constants.DEFAULT_SE_MAX_ITERATIONS,
    crossing_method: CrossingMethod = constants.DEFAULT_CROSSING_METHOD,
    rounds: int = constants.DEFAULT_ROUNDS,
    seed: int = 0,
    layer_gap: float = constants.LAYER_GAP,
    min_node_gap: float = constants.MIN_NODE_GAP,
) -> CylindricalPipelineResult:
    """循環階層割当 → ダミー挿入 → 交差削減 → Cyclic BK 座標割当を順に実行する。"""
    clean_nodes, clean_edges = normalize_simple_digraph(nodes, edges)

    t0 = perf_counter()
    leveling = assign_layers(
        clean_nodes,
        clean_edges,
        layer_count=layer_count,
        capacity=capacity,
        method=layer_method,
        max_starts=max_starts,
        max_iterations=max_iterations,
        seed=seed,
    )
    leveling_time = perf_counter() - t0

    t0 = perf_counter()
    subdivided = insert_dummy_nodes(clean_nodes, clean_edges, leveling)
    subdivision_time = perf_counter() - t0

    t0 = perf_counter()
    ordering = reduce_crossings(
        subdivided,
        method=crossing_method,
        rounds=rounds,
    )
    crossing_time = perf_counter() - t0

    t0 = perf_counter()
    coordinates = assign_coordinates(
        subdivided,
        ordering.order,
        layer_gap=layer_gap,
        min_node_gap=min_node_gap,
    )
    coordinate_time = perf_counter() - t0

    return CylindricalPipelineResult(
        original_nodes=clean_nodes,
        original_edges=clean_edges,
        leveling=leveling,
        subdivided=subdivided,
        ordering=ordering,
        coordinates=coordinates,
        leveling_time=leveling_time,
        subdivision_time=subdivision_time,
        crossing_time=crossing_time,
        coordinate_time=coordinate_time,
    )

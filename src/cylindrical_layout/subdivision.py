"""長辺へダミー頂点を挿入し、proper cyclic k-level graph を構成する。"""

from __future__ import annotations

import itertools
from collections.abc import Sequence

from .layer_assignment import cyclic_span, normalize_simple_digraph
from .models import (
    CyclicLevelingResult,
    DummyNode,
    Edge,
    Layers,
    Node,
    ProperCyclicGraph,
)


def insert_dummy_nodes(
    nodes: Sequence[Node],
    edges: Sequence[Edge],
    leveling: CyclicLevelingResult,
) -> ProperCyclicGraph:
    """循環スパン s_e > 1 の各辺に s_e - 1 個のダミー頂点を挿入する。

    同一層辺 l(u) == l(v) は原論文（Bachmaier et al., 2008/2012）に忠実に
    スパン k として扱い、他の全 k-1 層にダミー頂点を挿入する。
    """
    clean_nodes, clean_edges = normalize_simple_digraph(nodes, edges)
    k = leveling.layer_count
    node_to_layer: dict[Node, int] = dict(leveling.node_to_layer)
    layers: Layers = {layer: [] for layer in range(k)}
    for v in clean_nodes:
        layers[node_to_layer[v]].append(v)

    all_nodes: list[Node] = list(clean_nodes)
    dummy_nodes: set[Node] = set()
    segments: list[Edge] = []
    edge_paths: dict[Edge, tuple[Node, ...]] = {}
    wrap_edges: set[Edge] = set()

    for u, v in clean_edges:
        edge = (u, v)
        ul = node_to_layer[u]
        vl = node_to_layer[v]
        if ul >= vl:
            wrap_edges.add(edge)
        span = cyclic_span(ul, vl, k)
        if span == 1:
            segments.append((u, v))
            edge_paths[edge] = (u, v)
            continue

        assert not isinstance(u, DummyNode) and not isinstance(v, DummyNode)
        path: list[Node] = [u]
        for step in range(1, span):
            d_layer = (ul + step) % k
            dummy = DummyNode(edge=(u, v), index=step, layer=d_layer)
            all_nodes.append(dummy)
            dummy_nodes.add(dummy)
            node_to_layer[dummy] = d_layer
            layers[d_layer].append(dummy)
            path.append(dummy)
        path.append(v)
        edge_paths[edge] = tuple(path)
        for a, b in itertools.pairwise(path):
            segments.append((a, b))

    return ProperCyclicGraph(
        nodes=tuple(all_nodes),
        original_nodes=clean_nodes,
        dummy_nodes=frozenset(dummy_nodes),
        edges=tuple(segments),
        layers=layers,
        node_to_layer=node_to_layer,
        layer_count=k,
        edge_paths=edge_paths,
        wrap_edges=frozenset(wrap_edges),
    )

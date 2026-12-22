"""工程間で受け渡すデータ型。入力順と辺の向きを保持する。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

type Node = int | str | DummyNode
type Edge = tuple[Node, Node]
type Layers = dict[int, list[Node]]
type LayerMethod = Literal[
    "bfs",
    "mst-min",
    "mst-min-avg",
    "mst-max",
    "mst-max-avg",
    "se-rnd",
    "se-mst",
]
type CrossingMethod = Literal["global-sifting", "barycenter"]


@dataclass(frozen=True, order=True)
class DummyNode:
    """長辺を隣接層間セグメントへ分割するダミー頂点。"""

    edge: tuple[int | str, int | str]
    index: int
    layer: int

    def __str__(self) -> str:
        return f"d({self.edge[0]}->{self.edge[1]}#{self.index})"


@dataclass(frozen=True)
class CyclicLevelingResult:
    """循環階層割当（Bachmaier et al., 2008）の出力。"""

    node_to_layer: dict[Node, int]
    layer_count: int
    capacity: int
    total_span: int
    method: str

    @property
    def layers(self) -> Layers:
        grouped: Layers = {layer: [] for layer in range(self.layer_count)}
        for node, layer in self.node_to_layer.items():
            grouped[layer].append(node)
        return grouped


@dataclass(frozen=True)
class ProperCyclicGraph:
    """ダミー挿入済みの ordered-ready な循環 k 層グラフ。"""

    nodes: tuple[Node, ...]
    original_nodes: tuple[Node, ...]
    dummy_nodes: frozenset[Node]
    edges: tuple[Edge, ...]
    layers: Layers
    node_to_layer: dict[Node, int]
    layer_count: int
    edge_paths: dict[Edge, tuple[Node, ...]]
    wrap_edges: frozenset[Edge]


@dataclass(frozen=True)
class CyclicOrderingResult:
    """交差削減（Bachmaier et al., 2011）の出力。"""

    order: Layers
    crossings: int


@dataclass(frozen=True)
class CylindricalCoordinates:
    """循環座標割当（Bachmaier et al., 2012）の出力（左→右の2D展開図）。"""

    positions: dict[Node, tuple[float, float]]
    layer_count: int
    min_y: float
    max_y: float
    duplicated_first_layer_y: dict[Node, float] = field(default_factory=dict)
    complex_scc_count: int = 0
    skewed_runs: int = 0


@dataclass(frozen=True)
class CylindricalPipelineResult:
    """循環階層描画パイプラインの全工程出力。"""

    original_nodes: tuple[Node, ...]
    original_edges: tuple[Edge, ...]
    leveling: CyclicLevelingResult
    subdivided: ProperCyclicGraph
    ordering: CyclicOrderingResult
    coordinates: CylindricalCoordinates
    leveling_time: float
    subdivision_time: float
    crossing_time: float
    coordinate_time: float

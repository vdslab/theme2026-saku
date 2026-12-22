"""FastAPI リクエスト・レスポンスの Pydantic スキーマと入力検証。"""

from typing import Literal

from pydantic import BaseModel, Field, model_validator

MAX_NODES = 50
MAX_EDGES = 200
MAX_TIME_LIMIT_SECONDS = 5.0
DEFAULT_TIME_LIMIT_SECONDS = 5.0
DEFAULT_WORKERS = 2

type NodeId = int | str
type EdgePair = tuple[NodeId, NodeId]
type GraphType = Literal["watts_strogatz", "cyclic", "mixed", "dag", "random"]
type SolverStatusStr = Literal["OPTIMAL", "FEASIBLE", "INFEASIBLE", "UNKNOWN"]
type TorusEdgeStyle = Literal[
    "normal",
    "horizontal_wrap",
    "positive_wrap",
    "negative_wrap",
    "horizontal_positive_wrap",
    "horizontal_negative_wrap",
]


class GraphPayload(BaseModel):
    """レイアウト計算の共通グラフ入力。"""

    nodes: list[NodeId] = Field(..., min_length=1, max_length=MAX_NODES)
    edges: list[EdgePair] = Field(default_factory=list, max_length=MAX_EDGES)

    @model_validator(mode="after")
    def validate_graph(self) -> "GraphPayload":
        if len(set(self.nodes)) != len(self.nodes):
            raise ValueError("nodes must not contain duplicates")
        node_set = set(self.nodes)
        for u, v in self.edges:
            if u not in node_set or v not in node_set:
                raise ValueError(f"edge ({u!r}, {v!r}) references unknown node")
            if u == v:
                raise ValueError(f"self-loop edge ({u!r}, {v!r}) is not supported")
        return self


class TorusLayoutRequest(GraphPayload):
    """提案手法（平坦トーラス）レイアウトの計算リクエスト。"""

    time_limit_seconds: float = Field(
        default=DEFAULT_TIME_LIMIT_SECONDS,
        gt=0.0,
        le=MAX_TIME_LIMIT_SECONDS,
    )


class CylinderLayoutRequest(GraphPayload):
    """単純有向グラフの循環階層描画リクエスト。"""

    @model_validator(mode="after")
    def validate_simple_edges(self) -> "CylinderLayoutRequest":
        if len(set(self.edges)) != len(self.edges):
            raise ValueError("cylinder layout requires unique directed edges")
        return self


class RadialLayoutRequest(GraphPayload):
    """比較手法（放射型 Sugiyama）レイアウトの計算リクエスト。"""


class GenerateGraphRequest(BaseModel):
    """ランダムグラフ生成リクエスト。"""

    graph_type: GraphType = "watts_strogatz"
    n: int = Field(default=16, ge=0, le=MAX_NODES)
    seed: int | None = None
    edge_prob: float = Field(default=0.2, ge=0.0, le=1.0)
    num_cycles: int = Field(default=2, ge=1, le=20)
    cycle_prob: float = Field(default=0.3, ge=0.0, le=1.0)
    k: int = Field(default=4, ge=2, le=MAX_NODES - 1)
    p: float = Field(default=0.1, ge=0.0, le=1.0)


class GenerateGraphResponse(BaseModel):
    """生成されたグラフと確定シード。"""

    nodes: list[NodeId]
    edges: list[EdgePair]
    seed: int
    graph_type: GraphType
    params: dict[str, int | float]


class GraphPreset(BaseModel):
    """代表サンプルグラフのメタデータと本体。"""

    id: str
    title_en: str
    title_ja: str
    description_en: str
    description_ja: str
    nodes: list[NodeId]
    edges: list[EdgePair]


class PresetsResponse(BaseModel):
    """代表サンプルグラフ一覧。"""

    presets: list[GraphPreset]


class Point2D(BaseModel):
    x: float
    y: float


class TorusNodeItem(BaseModel):
    id: NodeId
    label: str
    x: float
    y: float
    layer: int
    is_dummy: bool


class TorusSegmentItem(BaseModel):
    source_pos: Point2D
    target_pos: Point2D
    style: TorusEdgeStyle
    horizontal_wrap: int
    vertical_winding: int
    has_arrow: bool


class TorusEdgeItem(BaseModel):
    id: str
    source: NodeId
    target: NodeId
    chain: list[NodeId]
    segments: list[TorusSegmentItem]


class TorusBounds(BaseModel):
    x_min: float
    x_max: float
    y_min: float
    y_max: float
    width: float
    height: float
    layer_count: int


class TorusSolverInfo(BaseModel):
    status: SolverStatusStr
    search_status: SolverStatusStr | None
    balance_status: SolverStatusStr | None
    search_seconds: float
    balance_seconds: float
    total_seconds: float
    layer_count: int | None
    torus_count: int | None


class TorusMetrics(BaseModel):
    crossings: int
    bends: int
    reverse_direction_edges: int
    horizontal_wraps: int
    vertical_wraps: int
    layer_count: int
    dummy_nodes: int
    total_edge_length: float
    layout_seconds: float


class PeriodicLayoutResponse(BaseModel):
    bounds: TorusBounds
    nodes: list[TorusNodeItem]
    edges: list[TorusEdgeItem]
    metrics: TorusMetrics


class TorusLayoutResponse(PeriodicLayoutResponse):
    solver: TorusSolverInfo
    seam_method_used: str | None


class CylinderLayoutResponse(PeriodicLayoutResponse):
    layer_method: str


class RadialNodeItem(BaseModel):
    id: NodeId
    label: str
    x: float
    y: float
    radius: float
    angle: float
    layer: int
    is_dummy: bool


class RadialEdgeItem(BaseModel):
    id: str
    source: NodeId
    target: NodeId
    points: list[Point2D]
    is_reversed: bool


class RadialBounds(BaseModel):
    x_min: float
    x_max: float
    y_min: float
    y_max: float
    max_radius: float


class RadialMetrics(BaseModel):
    crossings: int
    combinatorial_crossings: int
    bends: int
    reverse_direction_edges: int
    layer_count: int
    dummy_nodes: int
    total_edge_length: float
    layout_seconds: float


class RadialLayoutResponse(BaseModel):
    bounds: RadialBounds
    radii: dict[int, float]
    nodes: list[RadialNodeItem]
    edges: list[RadialEdgeItem]
    metrics: RadialMetrics


class HealthResponse(BaseModel):
    status: str
    max_nodes: int
    max_edges: int
    max_time_limit_seconds: float
    default_workers: int

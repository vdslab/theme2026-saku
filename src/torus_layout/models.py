"""工程間で受け渡すデータ。入力順と辺の重複を保持する。"""

from dataclasses import dataclass, field
from typing import Literal

from . import constants

type Node = int | str
type Edge = tuple[Node, Node]
type Layers = dict[int, list[Node]]
type Flags = dict[Edge, bool]
type Weights = dict[Edge, float]
type Winding = dict[Edge, int]
type Positions = dict[Node, tuple[float, float]]
type BalanceMethod = Literal["diff", "diff_square", "qp", "barycenter"]
type SolverBackend = Literal["gurobi", "cpsat"]
type SolverStatus = Literal["OPTIMAL", "FEASIBLE", "INFEASIBLE", "UNKNOWN"]
type SiftingMethod = Literal[
    "radial", "shortest", "parting", "global", "paper-54", "paper-54-no-ywrap"
]
type SeamMethod = Literal["joint", "legacy"]


@dataclass(frozen=True)
class SolverOptions:
    """ソルバー実行の共通制御オプション。"""

    max_time_in_seconds: float | None = None
    num_search_workers: int | None = None


@dataclass(frozen=True)
class Graph:
    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]


@dataclass(frozen=True)
class LayerAssignmentResult:
    node_to_layer: dict[Node, int]
    torus_flags: Flags
    runtime: float
    solver_status: int | None = field(default=None, compare=False)
    solver_time: float | None = field(default=None, compare=False)
    normalized_status: SolverStatus | None = field(default=None, compare=False)

    @property
    def layers(self) -> Layers:
        result: Layers = {}
        for node, layer in self.node_to_layer.items():
            result.setdefault(layer, []).append(node)
        return result


@dataclass(frozen=True)
class LayerSearchResult:
    layer_count: int | None
    torus_count: int | None
    runtime: float
    solver_time: float = 0.0
    solver_status: int | None = None
    initial_assignment: LayerAssignmentResult | None = field(
        default=None, compare=False, repr=False
    )
    normalized_status: SolverStatus | None = field(default=None, compare=False)
    fixed_zero_edges: frozenset[Edge] | None = field(
        default=None, compare=False, repr=False
    )
    scc_torus_counts: tuple[tuple[tuple[Edge, ...], int], ...] | None = field(
        default=None, compare=False, repr=False
    )


@dataclass(frozen=True)
class SubdividedGraph:
    graph: Graph
    layers: Layers
    torus_flags: Flags
    weights: Weights
    original_nodes: tuple[Node, ...]
    segment_counts: tuple[int, ...] = field(default=(), compare=False, repr=False)

    @property
    def dummy_nodes(self) -> set[Node]:
        return set(self.graph.nodes) - set(self.original_nodes)


@dataclass(frozen=True)
class CrossingResult:
    order: Layers
    winding_numbers: Winding


@dataclass(frozen=True)
class CoordinateResult:
    positions: Positions
    period: float


@dataclass(frozen=True)
class PipelineResult:
    original_graph: Graph
    search: LayerSearchResult
    assignment: LayerAssignmentResult
    subdivided: SubdividedGraph
    crossing: CrossingResult
    coordinates: CoordinateResult
    crossing_time: float
    coordinate_time: float
    balance_time: float = 0.0
    seam_method_used: SeamMethod | None = None
    subdivision_time: float = 0.0


@dataclass(frozen=True)
class PipelineConfig:
    balance_method: BalanceMethod = constants.DEFAULT_BALANCE_METHOD
    rounds: int = constants.DEFAULT_ROUNDS
    coordinate_method: str = constants.DEFAULT_COORDINATE_METHOD
    coordinate_bend_weight: float = constants.DEFAULT_BEND_WEIGHT
    optimize_seams: bool = constants.DEFAULT_OPTIMIZE_SEAMS
    unwind_levels: bool = constants.DEFAULT_UNWIND_LEVELS
    sifting_method: SiftingMethod = constants.DEFAULT_SIFTING_METHOD
    algo2: bool = constants.DEFAULT_ALGO2
    seam_method: SeamMethod = constants.DEFAULT_SEAM_METHOD
    solver: SolverBackend = constants.DEFAULT_LAYER_SOLVER
    solver_options: SolverOptions | None = None

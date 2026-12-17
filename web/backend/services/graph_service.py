"""既存 generator パッケージと代表プリセットを提供するサービス。"""

from generator import generate_graph

from ..schemas import (
    EdgePair,
    GenerateGraphRequest,
    GenerateGraphResponse,
    GraphPreset,
    NodeId,
)


def create_generated_graph(request: GenerateGraphRequest) -> GenerateGraphResponse:
    """既存 generator で弱連結/DAG/閉路/WS グラフを生成する。"""
    params: dict[str, int | float] = {}
    if request.graph_type == "watts_strogatz":
        if request.n < 3:
            raise ValueError("watts_strogatz requires n >= 3")
        k = request.k
        if k % 2 != 0:
            raise ValueError("watts_strogatz requires even k")
        if k >= request.n:
            raise ValueError("watts_strogatz requires k < n")
        params = {"k": k, "p": request.p}
    elif request.graph_type == "cyclic":
        if request.n < 3:
            raise ValueError("cyclic requires n >= 3")
        params = {"num_cycles": request.num_cycles, "edge_prob": request.edge_prob}
    elif request.graph_type == "mixed":
        params = {"edge_prob": request.edge_prob, "cycle_prob": request.cycle_prob}
    else:
        params = {"edge_prob": request.edge_prob}

    vertices, edges, used_seed = generate_graph(
        request.graph_type,
        n=request.n,
        seed=request.seed,
        **params,
    )
    nodes: list[NodeId] = list(vertices)
    edge_pairs: list[EdgePair] = [(u, v) for u, v in edges]
    return GenerateGraphResponse(
        nodes=nodes,
        edges=edge_pairs,
        seed=used_seed,
        graph_type=request.graph_type,
        params=params,
    )


def _preset_from_generator(
    preset_id: str,
    title_en: str,
    title_ja: str,
    description_en: str,
    description_ja: str,
    graph_type: str,
    n: int,
    seed: int,
    **kwargs: int | float,
) -> GraphPreset:
    vertices, edges, _ = generate_graph(graph_type, n=n, seed=seed, **kwargs)
    return GraphPreset(
        id=preset_id,
        title_en=title_en,
        title_ja=title_ja,
        description_en=description_en,
        description_ja=description_ja,
        nodes=list(vertices),
        edges=[(u, v) for u, v in edges],
    )


def list_presets() -> list[GraphPreset]:
    """論文・Webデモ向けの代表サンプルグラフ一覧を返す。"""
    return [
        GraphPreset(
            id="double_cycle_demo",
            title_en="Double Feedback Cycle (N=6)",
            title_ja="二重フィードバック閉路 (N=6)",
            description_en="Minimal example showing forward flow with torus wrap-around.",
            description_ja="全辺を左から右に保ったままトーラス境界で折り返す最小例。",
            nodes=[0, 1, 2, 3, 4, 5],
            edges=[
                (0, 1),
                (1, 2),
                (2, 3),
                (3, 0),
                (2, 4),
                (4, 5),
                (5, 1),
            ],
        ),
        _preset_from_generator(
            "ws_12_coherent",
            "Watts–Strogatz Small-World (N=12)",
            "Watts–Strogatz スモールワールド (N=12)",
            "Ring-based directed graph (k=4, p=0.1, seed=42) with natural cyclic wraps.",
            "円環ベースの有向グラフ (k=4, p=0.1, seed=42)。周期折返しと相性が良い。",
            "watts_strogatz",
            n=12,
            seed=42,
            k=4,
            p=0.1,
        ),
        _preset_from_generator(
            "ws_16_paper",
            "Watts–Strogatz Medium (N=16)",
            "Watts–Strogatz 中規模 (N=16)",
            "Paper benchmark instance (k=4, p=0.2, seed=7).",
            "論文ベンチマーク代表例 (k=4, p=0.2, seed=7)。",
            "watts_strogatz",
            n=16,
            seed=7,
            k=4,
            p=0.2,
        ),
        _preset_from_generator(
            "cyclic_12",
            "Multi-Cycle Network (N=12)",
            "多重閉路ネットワーク (N=12)",
            "Two embedded cycles with extra cross-links (num_cycles=2, p=0.15, seed=11).",
            "2つの閉路と追加辺を持つグラフ (num_cycles=2, p=0.15, seed=11)。",
            "cyclic",
            n=12,
            seed=11,
            num_cycles=2,
            edge_prob=0.15,
        ),
        _preset_from_generator(
            "mixed_14",
            "Mixed DAG & Cycle (N=14)",
            "DAG・閉路混在グラフ (N=14)",
            "Mixed acyclic and cyclic components (edge_prob=0.2, cycle_prob=0.3, seed=19).",
            "非巡回部分と閉路部分が混在するグラフ (edge_prob=0.2, cycle_prob=0.3, seed=19)。",
            "mixed",
            n=14,
            seed=19,
            edge_prob=0.2,
            cycle_prob=0.3,
        ),
        _preset_from_generator(
            "dag_12",
            "Pure DAG (N=12)",
            "純粋なDAG (N=12)",
            "Acyclic baseline where torus wrap-around count is 0 (edge_prob=0.25, seed=5).",
            "折返し辺が0本になる有向非巡回グラフの基準例 (edge_prob=0.25, seed=5)。",
            "dag",
            n=12,
            seed=5,
            edge_prob=0.25,
        ),
    ]

"""Tests for Bachmaier et al. (2012) Cyclic Brandes–Köpf coordinate assignment."""

import itertools
import math

from cylindrical_layout.coordinate_assignment import (
    _build_cyclic_block_graph,
    _compute_sccs,
    _make_run_graph,
    _normalize_blocks,
    assign_coordinates,
)
from cylindrical_layout.models import (
    CyclicLevelingResult,
    Layers,
    Node,
    ProperCyclicGraph,
)
from cylindrical_layout.pipeline import run_pipeline
from cylindrical_layout.subdivision import insert_dummy_nodes


def _build_g2_cyclic_ring(
    *, reverse_wind: bool = False
) -> tuple[ProperCyclicGraph, Layers]:
    """Bachmaier et al. (2012) Fig. 4–6 の G_2（循環依存 ring を持つ 4 層平面グラフ）を構成する。

    4 つの長辺（各スパン 4、ダミー 3 個）が円環状にずれて並び、
    垂直に整列しようとすると x(d1) < x(d2) < ... < x(d1) の循環依存が発生する。
    """
    nodes = list(range(8))
    # 各辺がスパン 4（同一層発着）なので、3 つの内部ダミー（2 本の内部線分）を持つ。
    # 層 0: 0,1  層 1: 2,3  層 2: 4,5  層 3: 6,7
    node_to_layer: dict[Node, int] = {0: 0, 1: 0, 2: 1, 3: 1, 4: 2, 5: 2, 6: 3, 7: 3}
    edges = [(0, 1), (2, 3), (4, 5), (6, 7)]
    leveling = CyclicLevelingResult(
        node_to_layer=node_to_layer,
        layer_count=4,
        capacity=2,
        total_span=16,
        method="manual",
    )
    sub = insert_dummy_nodes(nodes, edges, leveling)

    def d(edge, idx):
        return sub.edge_paths[edge][idx]

    # 循環依存が生まれる平面層内順序。
    order: Layers = {
        0: [0, d((6, 7), 1), d((4, 5), 2), d((2, 3), 3), 1],
        1: [2, d((0, 1), 1), d((6, 7), 2), d((4, 5), 3), 3],
        2: [4, d((2, 3), 1), d((0, 1), 2), d((6, 7), 3), 5],
        3: [6, d((4, 5), 1), d((2, 3), 2), d((0, 1), 3), 7],
    }
    if reverse_wind:
        order = {layer: list(reversed(vs)) for layer, vs in order.items()}
    return sub, order


def _assert_spacing_invariant(order: Layers, coords, min_gap: float = 1.0) -> None:
    for layer, vs in order.items():
        for a, b in itertools.pairwise(vs):
            gap = coords.positions[b][1] - coords.positions[a][1]
            assert gap >= min_gap - 1e-9, f"layer {layer}: {a}->{b} gap={gap}"


def test_g2_complex_scc_skewing_wind_plus_one() -> None:
    sub, order = _build_g2_cyclic_ring(reverse_wind=False)
    coords = assign_coordinates(sub, order)
    _assert_spacing_invariant(order, coords)
    assert coords.complex_scc_count >= 1
    assert coords.skewed_runs >= 1

    # 同一長辺の内部ダミー列は一直線（一定の傾き）上に並ぶこと。
    for path in sub.edge_paths.values():
        dummies = path[1:-1]
        if len(dummies) >= 3:
            ys = [coords.positions[d][1] for d in dummies]
            slopes = [ys[i + 1] - ys[i] for i in range(len(ys) - 1)]
            for s in slopes[1:]:
                assert math.isclose(s, slopes[0], abs_tol=1e-7)


def test_g2_complex_scc_skewing_wind_minus_one() -> None:
    sub, order = _build_g2_cyclic_ring(reverse_wind=True)
    coords = assign_coordinates(sub, order)
    _assert_spacing_invariant(order, coords)
    assert coords.complex_scc_count >= 1
    assert coords.skewed_runs >= 1


def test_normalize_opens_closed_block() -> None:
    # 3 層の単純サイクルは閉じたブロックを作る -> normalize で高さ <= k-1 に開かれる。
    nodes = [0, 1, 2]
    edges = [(0, 1), (1, 2), (2, 0)]
    leveling = CyclicLevelingResult(
        node_to_layer={0: 0, 1: 1, 2: 2},
        layer_count=3,
        capacity=1,
        total_span=3,
        method="manual",
    )
    sub = insert_dummy_nodes(nodes, edges, leveling)
    rg = _make_run_graph(sub, sub.layers, flip_horizontal=False, flip_vertical=False)
    up, down, _, right = _build_cyclic_block_graph(rg)
    _normalize_blocks(rg, up, down)

    # 正規化後は閉路がなく、全ブロックの高さ <= k - 1 (= 2)。
    for v in rg.nodes:
        if up[v] is None:
            height = 0
            cur = down[v]
            while cur is not None:
                height += 1
                assert height <= rg.layer_count - 1
                cur = down[cur]
    sccs, _ = _compute_sccs(rg.nodes, up, down, right)
    # 3 頂点のサイクルが 1 本切れて 1 つの open block（同一 SCC）になる。
    assert len(sccs) == 1


def test_pipeline_invariants_on_cyclic_graphs() -> None:
    # 複数の閉路・相互辺・長辺を含むグラフで全工程の完走と間隔不変条件を確認。
    nodes = list(range(16))
    edges = (
        [(i, (i + 1) % 16) for i in range(16)]
        + [(i, (i + 5) % 16) for i in range(0, 16, 2)]
        + [(1, 0), (5, 4), (9, 8)]
    )
    res = run_pipeline(nodes, edges, seed=0)
    _assert_spacing_invariant(res.ordering.order, res.coordinates)
    assert len(res.coordinates.positions) == len(res.subdivided.nodes)
    # すべての元頂点が 0..k-1 の x 座標に配置されている。
    for v in res.original_nodes:
        x, _ = res.coordinates.positions[v]
        assert x == float(res.leveling.node_to_layer[v])

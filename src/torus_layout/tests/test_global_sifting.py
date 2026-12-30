from collections import defaultdict
from collections.abc import Callable
from dataclasses import replace
from itertools import combinations, product
from random import Random

import pytest

from generator import generate_graph
from torus_layout.crossing import count_crossings, reduce_crossings
from torus_layout.crossing.global_sifting import _strip_score, sift_blocks
from torus_layout.crossing.initialization import initial_orders
from torus_layout.crossing.lib.crossings import (
    count_all_crossings,
    crossings_between_edges,
    pair_crossings,
    pair_positions,
)
from torus_layout.crossing.lib.embedding import edges_by_directed_strip
from torus_layout.crossing.paper_sifting import Paper54Stats, sift_blocks_paper_54
from torus_layout.models import (
    Edge,
    Flags,
    Graph,
    LayerAssignmentResult,
    Layers,
    Node,
    SubdividedGraph,
    Winding,
)
from torus_layout.reporting import boundary_metrics
from torus_layout.subdivision import build_dummy_blocks, insert_dummy_nodes


@pytest.mark.parametrize("method", ("global", "paper-54"))
def test_global_sifting_preserves_block_order_across_the_horizontal_cut(method):
    ranks: dict[Node, int] = {"p": 3, "q": 3, "r": 2, "s": 2, "a": 0, "b": 1, "c": 4}
    edges = (("p", "s"), ("q", "r"), ("a", "b"), ("q", "c"))
    flags: Flags = {edge: ranks[edge[0]] > ranks[edge[1]] for edge in edges}
    graph = insert_dummy_nodes(
        Graph(tuple(ranks), edges), LayerAssignmentResult(ranks, flags, 0)
    )

    before = reduce_crossings(
        graph, 0, sifting_method=method, unwind=False, optimize_seams=False
    )
    after = reduce_crossings(
        graph, 5, sifting_method=method, unwind=False, optimize_seams=False
    )
    assert count_crossings(graph, after) <= count_crossings(graph, before)

    dummy = graph.dummy_nodes
    internal = [edge for edge in graph.graph.edges if set(edge) <= dummy]
    strips = edges_by_directed_strip(after.order, sorted(graph.layers), internal)
    assert len(strips[4, 0]) == 2
    for pair, strip in strips.items():
        source, target = pair_positions(after.order, *pair)
        for first, second in combinations(strip, 2):
            assert (
                crossings_between_edges(
                    first, second, source, target, after.winding_numbers
                )
                == 0
            )


def test_global_rotation_is_opt_in():
    nodes, edges, _ = generate_graph("watts_strogatz", 25, seed=2388070675, k=4, p=0.1)
    ranks: dict[Node, int] = dict(
        enumerate(
            (
                18,
                19,
                20,
                21,
                0,
                1,
                2,
                3,
                4,
                5,
                5,
                6,
                6,
                7,
                8,
                9,
                10,
                11,
                12,
                12,
                13,
                14,
                15,
                16,
                17,
            )
        )
    )
    flags: Flags = {(u, v): ranks[u] > ranks[v] for u, v in edges}
    graph = insert_dummy_nodes(
        Graph(tuple(nodes), tuple(edges)), LayerAssignmentResult(ranks, flags, 0)
    )

    result = reduce_crossings(graph, sifting_method="global", unwind=False)
    metrics = boundary_metrics(graph, result.winding_numbers)

    assert count_crossings(graph, result) == 2
    assert metrics["x_seam_events"] == 2
    assert metrics["y_seam_edges"] == metrics["y_seam_events"] == 5
    rotated = reduce_crossings(graph, sifting_method="global", unwind=False, algo2=True)
    assert count_crossings(graph, rotated) == 2
    assert boundary_metrics(graph, rotated.winding_numbers)["y_seam_events"] == 12


def test_experimental_block_schedule_keeps_round_budget_at_a_fixed_point():
    ranks: dict[Node, int] = {0: 0, 1: 0, 2: 1, 3: 1}
    edges = ((0, 2), (1, 3))
    graph = insert_dummy_nodes(
        Graph(tuple(ranks), edges),
        LayerAssignmentResult(ranks, dict.fromkeys(edges, False), 0),
    )
    forward, alternating, early = [], [], []
    result = sift_blocks(
        graph,
        graph.layers,
        [0, 1],
        5,
        early_exit=False,
        on_round_start=lambda visits, *_: forward.append(visits),
    )
    assert (
        sift_blocks(
            graph,
            graph.layers,
            [0, 1],
            5,
            early_exit=False,
            alternate_visits=True,
            on_round_start=lambda visits, *_: alternating.append(visits),
        )
        == result
    )
    assert (
        sift_blocks(
            graph,
            graph.layers,
            [0, 1],
            5,
            on_round_start=lambda visits, *_: early.append(visits),
        )
        == result
    )
    assert len(early) == 1
    assert len(early[0]) == 4
    assert forward == early * 5
    assert alternating == [early[0], early[0][::-1], early[0], early[0][::-1], early[0]]


@pytest.mark.parametrize("outgoing", [False, True])
def test_parting_matches_winding_enumeration_for_either_endpoint(outgoing):
    order: Layers = {0: [0, 1, 2], 1: [3, 4, 5]}
    edges: list[Edge] = [(0, 3), (1, 3), (2, 3), (0, 4), (1, 4), (2, 5)]
    variable = edges[:3]
    if outgoing:
        order = {0: order[1], 1: order[0]}
        edges = [(v, u) for u, v in edges]
        variable = edges[:3]
    winding: Winding = dict(zip(edges, (0, 0, 0, 0, 1, -1)))
    score, offsets = _strip_score(
        order, winding, (0, 1), edges, set(variable), outgoing=outgoing
    )
    expected = min(
        pair_crossings(order, winding | dict(zip(variable, offsets)), 0, 1, edges)
        for offsets in product((-1, 0, 1), repeat=len(variable))
    )
    assert score == expected
    assert score == pair_crossings(order, winding | offsets, 0, 1, edges)


@pytest.mark.parametrize("seed", range(12))
def test_sparse_candidates_preserve_first_minimizer_and_windings(seed):
    rng = Random(seed)
    layer_count = 2 + seed % 4
    nodes = tuple(range(layer_count * 3))
    ranks: dict[Node, int] = {node: node // 3 for node in nodes}
    edges = tuple(
        (source, target)
        for source in nodes
        for target in nodes
        if ranks[source] != ranks[target] and rng.random() < 0.21
    )
    flags: Flags = {(u, v): ranks[u] > ranks[v] for u, v in edges}
    subgraph = insert_dummy_nodes(
        Graph(nodes, edges), LayerAssignmentResult(ranks, flags, 0)
    )
    layers = sorted(subgraph.layers)
    start = initial_orders(subgraph.layers, layers, list(subgraph.graph.edges))[0]
    baseline = sift_blocks(subgraph, start, layers, rounds=3)
    sparse = sift_blocks(subgraph, start, layers, rounds=3, sparse_candidates=True)
    assert sparse == baseline
    assert (
        sift_blocks(
            subgraph,
            start,
            layers,
            rounds=3,
            sparse_candidates=True,
            local_winding=True,
        )
        == baseline
    )
    assert (
        sift_blocks(
            subgraph,
            start,
            layers,
            rounds=3,
            sparse_candidates=True,
            integer_scoring=True,
            cache_strip_scores=True,
            incremental_orders=True,
            incremental_scores=True,
        )
        == baseline
    )
    stopped = sift_blocks(subgraph, start, layers, rounds=3, should_stop=lambda: True)
    assert stopped == sift_blocks(subgraph, start, layers, rounds=0)


def _scan_parting_reference(
    graph: SubdividedGraph,
    start: Layers,
    layers: list[int],
    rounds: int,
    *,
    optimize_work: bool,
    allow_y_wrap: bool,
    early_exit: bool,
    should_stop: Callable[[], bool],
    on_round_end: Callable[[int, Layers, Winding, int], None],
) -> tuple[Layers, Winding, Paper54Stats]:
    """Score every candidate position from scratch and scan the strip for each parting test."""
    blocks = build_dummy_blocks(graph)
    node_block = {node: i for i, nodes in enumerate(blocks) for node in nodes}
    sequence = list(
        dict.fromkeys(node_block[node] for row in start.values() for node in row)
    )
    edges = list(graph.graph.edges)
    winding: Winding = dict.fromkeys(edges, 0)
    strips = edges_by_directed_strip(start, layers, edges)
    strip_pairs = [
        (e, f) for strip in strips.values() for e, f in combinations(strip, 2) if e != f
    ]
    dummy = graph.dummy_nodes
    outer_set = {edge for edge in edges if not set(edge) <= dummy}
    block_layers: list[set[int]] = [set() for _ in blocks]
    for layer, row in start.items():
        for node in row:
            block_layers[node_block[node]].add(layer)
    incident_blocks = {node_block[node] for edge in edges for node in edge}
    stats = Paper54Stats()

    def embedding() -> tuple[Layers, dict[Node, int]]:
        rank = {block: i for i, block in enumerate(sequence)}
        order = {
            layer: sorted(start[layer], key=lambda n: rank[node_block[n]])
            for layer in layers
        }
        return order, {n: i for row in order.values() for i, n in enumerate(row)}

    def score(pos: dict[Node, int]) -> int:
        return sum(
            crossings_between_edges(e, f, pos, pos, winding) for e, f in strip_pairs
        )

    def edge_score(edge: Edge, strip: list[Edge], pos: dict[Node, int]) -> int:
        return sum(
            crossings_between_edges(edge, other, pos, pos, winding)
            for other in strip
            if edge != other
        )

    order, pos = embedding()
    # Preserve the legacy starting score, including its L=2 bundled-strip convention.
    total = count_all_crossings(order, winding, layers, edges)
    for index in range(rounds):
        improved = False
        for block in tuple(sequence):
            if should_stop():
                return order, winding, stats
            if block not in incident_blocks:
                continue
            orig_idx = sequence.index(block)
            orig_w = winding.copy()
            best_idx, best_w, best_score = orig_idx, orig_w, score(pos)
            start_score = best_score
            scans: list[tuple[int, tuple[int, int], list[Edge]]] = []
            if allow_y_wrap:
                for endpoint, change in ((1, -1), (0, 1)):
                    by_strip: dict[tuple[int, int], list[Edge]] = defaultdict(list)
                    for pair, strip in strips.items():
                        for edge in strip:
                            if (
                                edge in outer_set
                                and node_block[edge[endpoint]] == block
                            ):
                                by_strip[pair].append(edge)
                    for pair, incident in by_strip.items():
                        incident.sort(key=lambda e: pos[e[1 - endpoint]])
                        scans.append((change, pair, incident))
                        winding.update(dict.fromkeys(incident, -change))
                visits = list(range(orig_idx, len(sequence))) + list(range(orig_idx))
            else:
                stats.swap_steps += orig_idx
                visits = list(range(len(sequence)))
                sequence.insert(0, sequence.pop(orig_idx))

            pointers = [0] * len(scans)
            for step, idx in enumerate(visits):
                if should_stop():
                    sequence.insert(orig_idx, sequence.pop(visits[max(0, step - 1)]))
                    return embedding()[0], orig_w, stats
                shared: set[int] | None = None
                if step:
                    if allow_y_wrap and idx == 0:
                        stats.wrap_steps += 1
                        for change, _, incident in scans:
                            for edge in incident:
                                winding[edge] = min(1, max(-1, winding[edge] - change))
                    else:
                        stats.swap_steps += 1
                        other = sequence[idx]
                        shared = block_layers[block] & block_layers[other]
                    sequence.insert(idx, sequence.pop(visits[step - 1]))
                _, pos = embedding()
                for scan, (change, pair, incident) in enumerate(scans):
                    if optimize_work and shared is not None and shared.isdisjoint(pair):
                        continue
                    while pointers[scan] < 3 * len(incident):
                        edge = incident[pointers[scan] % len(incident)]
                        old_w = winding[edge]
                        if change * old_w >= 1:
                            break
                        before = edge_score(edge, strips[pair], pos)
                        winding[edge] = old_w + change
                        stats.parting_tests += 1
                        if edge_score(edge, strips[pair], pos) > before:
                            winding[edge] = old_w
                            break
                        pointers[scan] += 1
                        stats.parting_advances += 1
                current = score(pos)
                if current < best_score:
                    best_idx, best_w, best_score = idx, winding.copy(), current

            sequence.insert(best_idx, sequence.pop(visits[-1]))
            winding = best_w
            order, pos = embedding()
            total += best_score - start_score
            improved |= best_score < start_score
        stats.rounds_completed += 1
        stats.round_crossings.append(total)
        on_round_end(index, order, winding, total)
        if early_exit and not improved:
            break
    return order, winding, stats


@pytest.mark.parametrize(
    "kind, layer_count",
    [
        ("reciprocal", 2),
        ("random", 3),
        ("ring", 5),
        ("watts_strogatz", 10),
    ],
)
@pytest.mark.parametrize(
    "optimize_work, allow_y_wrap", tuple(product((False, True), repeat=2))
)
@pytest.mark.parametrize(
    "early_exit, stop_at", [(True, None), (False, None), (False, 7)]
)
def test_incremental_parting_matches_full_scan(
    kind: str,
    layer_count: int,
    optimize_work: bool,
    allow_y_wrap: bool,
    early_exit: bool,
    stop_at: int | None,
) -> None:
    rng = Random(421)
    nodes = tuple(range(layer_count * 2))
    ranks: dict[Node, int] = {node: node % layer_count for node in nodes}
    candidates = [(u, v) for u in nodes for v in nodes if ranks[u] != ranks[v]]
    if kind == "reciprocal":
        edges = tuple(candidates)
    elif kind == "random":
        edges = tuple(rng.sample(candidates, 12))
    elif kind == "ring":
        edges = tuple((node, (node + 2) % len(nodes)) for node in nodes)
    else:
        _, ws_edges, _ = generate_graph(kind, len(nodes), seed=421, k=4, p=0.2)
        edges = tuple((u, v) for u, v in ws_edges if ranks[u] != ranks[v])
    flags: Flags = {(u, v): ranks[u] > ranks[v] for u, v in edges}
    graph = insert_dummy_nodes(
        Graph(nodes, edges), LayerAssignmentResult(ranks, flags, 0)
    )
    layers = sorted(graph.layers)
    start = initial_orders(graph.layers, layers, list(graph.graph.edges))[0]

    def callbacks():
        checks = []
        calls = 0

        def should_stop():
            nonlocal calls
            calls += 1
            return calls == stop_at

        def on_round_end(index, order, winding, crossings):
            checks.append(
                (
                    index,
                    {layer: row.copy() for layer, row in order.items()},
                    winding.copy(),
                    crossings,
                )
            )

        return checks, should_stop, on_round_end

    actual_checks, stop, on_round_end = callbacks()
    actual_order, actual_winding, actual_stats = sift_blocks_paper_54(
        graph,
        start,
        layers,
        2,
        optimize_work=optimize_work,
        allow_y_wrap=allow_y_wrap,
        early_exit=early_exit,
        should_stop=stop,
        on_round_end=on_round_end,
    )
    expected_checks, stop, on_round_end = callbacks()
    expected_order, expected_winding, expected_stats = _scan_parting_reference(
        graph,
        start,
        layers,
        2,
        optimize_work=optimize_work,
        allow_y_wrap=allow_y_wrap,
        early_exit=early_exit,
        should_stop=stop,
        on_round_end=on_round_end,
    )
    assert (actual_order, actual_winding) == (expected_order, expected_winding)
    assert replace(actual_stats, edge_pair_evals=0) == expected_stats
    assert actual_checks == expected_checks


@pytest.mark.parametrize("optimize_work", [False, True])
def test_paper_54_parallel_parting_tracks_exact_crossings(optimize_work: bool) -> None:
    start: Layers = {0: [0, 1], 1: [2, 3], 2: [4, 5]}
    edges: list[Edge] = [(1, 2), (0, 2), (0, 3), (0, 3), (0, 2), (1, 3)]
    nodes = tuple(node for row in start.values() for node in row)
    graph = SubdividedGraph(Graph(nodes, tuple(edges)), start, {}, {}, nodes)
    layers = list(start)

    order, winding, stats = sift_blocks_paper_54(
        graph, start, layers, 1, optimize_work=optimize_work
    )

    assert stats.round_crossings[-1] == count_all_crossings(
        order, winding, layers, edges
    )


def test_paper_54_frontier_cache_reduces_dense_strip_pair_evals() -> None:
    start: Layers = {
        layer: list(range(16 * layer, 16 * (layer + 1))) for layer in range(3)
    }
    layers = list(start)
    nodes = tuple(node for row in start.values() for node in row)
    edges = tuple(
        (u, v)
        for layer in layers
        for u in start[layer]
        for v in start[(layer + 1) % len(layers)]
    )
    graph = SubdividedGraph(Graph(nodes, edges), start, {}, {}, nodes)

    _, _, stats = sift_blocks_paper_54(graph, start, layers, 1, optimize_work=True)

    # The uncached scan of this fixture performs 4,427,250 pair evaluations.
    assert stats.round_crossings == [26_919]
    assert stats.edge_pair_evals < 4_427_250


def test_paper_54_no_ywrap_preserves_zero_winding_and_exact_scores():
    ranks: dict[Node, int] = {"p": 3, "q": 3, "r": 2, "s": 2, "a": 0, "b": 1, "c": 4}
    original_edges = (("p", "s"), ("q", "r"), ("a", "b"), ("q", "c"))
    flags: Flags = {edge: ranks[edge[0]] > ranks[edge[1]] for edge in original_edges}
    graph = insert_dummy_nodes(
        Graph(tuple(ranks), original_edges), LayerAssignmentResult(ranks, flags, 0)
    )
    layers = sorted(graph.layers)
    edges = list(graph.graph.edges)
    start = initial_orders(graph.layers, layers, edges)[0]
    checks = []

    def check_round(_index, order, winding, crossings):
        assert winding == dict.fromkeys(edges, 0)
        assert crossings == count_all_crossings(order, winding, layers, edges)
        checks.append(crossings)

    order, winding, stats = sift_blocks_paper_54(
        graph,
        start,
        layers,
        5,
        optimize_work=True,
        allow_y_wrap=False,
        early_exit=False,
        on_round_end=check_round,
    )
    assert stats.round_crossings == checks
    assert len(checks) == 5
    assert stats.round_crossings[-1] == count_all_crossings(
        order, winding, layers, edges
    )
    assert stats.parting_tests == stats.parting_advances == stats.wrap_steps == 0
    assert stats.swap_steps > 0

    result = reduce_crossings(graph, 5, sifting_method="paper-54-no-ywrap")
    assert result.order == order
    assert result.winding_numbers == winding == dict.fromkeys(edges, 0)
    assert count_crossings(graph, result) == stats.round_crossings[-1]

    wrap_default = sift_blocks_paper_54(graph, start, layers, 5, optimize_work=True)
    wrap_explicit = sift_blocks_paper_54(
        graph, start, layers, 5, optimize_work=True, allow_y_wrap=True
    )
    assert wrap_default == wrap_explicit
    wrap_order, wrap_winding, wrap_stats = wrap_default
    assert wrap_order == {
        0: ["a", 1, 4],
        1: [2, 5, "b"],
        2: ["s", "r"],
        3: ["p", "q"],
        4: [0, 3, "c"],
    }
    assert list(wrap_winding.values()) == [0, 0, 0, 0, 0, 0, 0, 0, -1, 0]
    assert wrap_stats.round_crossings == [0, 0]
    wrapped = reduce_crossings(
        graph, 5, sifting_method="paper-54", unwind=False, optimize_seams=False
    )
    assert (wrapped.order, wrapped.winding_numbers) == (wrap_order, wrap_winding)

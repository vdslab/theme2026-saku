"""Independent exhaustive oracle and edge-case regression tests for joint seam optimization."""

from __future__ import annotations

import itertools
import math
from collections import Counter, defaultdict, deque
from random import Random

from torus_layout.crossing.joint_seam import (
    JointSeamStats,
    _extend_reachability,
    optimize_joint_seam_with_stats,
)
from torus_layout.models import (
    CrossingResult,
    Edge,
    Graph,
    Layers,
    Node,
    SubdividedGraph,
    Winding,
)
from torus_layout.subdivision import build_dummy_blocks


def _independent_is_dag(order: Layers, block_of: dict[Node, int]) -> bool:
    adj: dict[int, set[int]] = defaultdict(set)
    nodes: set[int] = set()
    for layer in order.values():
        for a, b in itertools.pairwise(block_of[node] for node in layer):
            if a == b:
                return False
            nodes.add(a)
            nodes.add(b)
            adj[a].add(b)
    indeg = {u: 0 for u in nodes}
    for vs in adj.values():
        for v in vs:
            indeg[v] += 1
    queue = deque([u for u, deg in indeg.items() if deg == 0])
    seen = 0
    while queue:
        u = queue.popleft()
        seen += 1
        for v in adj.get(u, ()):
            indeg[v] -= 1
            if indeg[v] == 0:
                queue.append(v)
    return seen == len(nodes)


def test_extend_reachability_matches_dag_prefixes() -> None:
    block_of: dict[Node, int] = {i: i for i in range(71)}
    batches = [
        (),
        ((0, 1), (1, 70), (0, 1)),
        ((70, 69), (0, 69)),
        ((69, 0),),  # Closes a cycle through multiple earlier layers.
        ((2, 2),),
        ((3, 4), (4, 3)),  # Closes a cycle within the same batch.
        ((2, 0), (69, 3)),
    ]
    reach = (0,) * len(block_of)
    accepted: Layers = {}
    for batch in batches:
        order: Layers = accepted | {
            len(accepted) + i: [a, b] for i, (a, b) in enumerate(batch)
        }
        extended = _extend_reachability(reach, batch)
        assert (extended is not None) == _independent_is_dag(order, block_of)
        if extended is not None:
            reach = extended
            accepted = order
    assert reach[2] == sum(1 << i for i in (0, 1, 3, 69, 70))
    assert reach[3] == 0
    assert _extend_reachability((), ()) == ()


def _exhaustive_oracle(
    sub: SubdividedGraph,
    crossing: CrossingResult,
    *,
    require_dag: bool,
) -> int | float:
    """Brute-force minimum nonzero-segment cost independent of joint_seam internals."""
    layers = sorted(crossing.order)
    sizes = [max(1, len(crossing.order[layer])) for layer in layers]
    block_of = {
        node: bi for bi, nodes in enumerate(build_dummy_blocks(sub)) for node in nodes
    }
    loc = {
        u: (i, rank)
        for i, layer in enumerate(layers)
        for rank, u in enumerate(crossing.order[layer])
    }
    num_layers = len(layers)
    dummy = sub.dummy_nodes
    best: int | float = math.inf

    for cuts in itertools.product(*(range(sz) for sz in sizes)):
        if require_dag:
            rotated = {
                layer: crossing.order[layer][gap:] + crossing.order[layer][:gap]
                for layer, gap in zip(layers, cuts)
            }
            if not _independent_is_dag(rotated, block_of):
                continue

        strips: list[list[tuple[int, bool]]] = [[] for _ in range(num_layers)]
        for edge in sub.graph.edges:
            u, v = edge
            i, p = loc[u]
            j, q = loc[v]
            w = crossing.winding_numbers.get(edge, 0)
            is_inner = u in dummy and v in dummy
            if num_layers == 2 and i != j:
                if i == 0:
                    z = w + int(p < cuts[0]) - int(q < cuts[1])
                else:
                    z = -w + int(q < cuts[0]) - int(p < cuts[1])
                strips[0].append((z, is_inner))
            elif j == (i + 1) % num_layers:
                z = w + int(p < cuts[i]) - int(q < cuts[j])
                strips[i].append((z, is_inner))
            elif i == (j + 1) % num_layers:
                z = -w + int(q < cuts[j]) - int(p < cuts[i])
                strips[j].append((z, is_inner))
            else:
                raise ValueError("Oracle requires cyclic adjacent-layer segments")

        total = 0
        feasible = True
        for strip in strips:
            if not strip:
                continue
            inner_vals = {z for z, inner in strip if inner}
            if len(inner_vals) > 1:
                feasible = False
                break
            if len(inner_vals) == 1:
                mu = next(iter(inner_vals))
                total += sum(1 for z, _ in strip if z != mu)
            else:
                counts = Counter(z for z, _ in strip)
                total += len(strip) - max(counts.values())
        if feasible and total < best:
            best = total
    return best


def _build_fixture(
    num_layers: int,
    layer_sizes: list[int],
    seed: int,
    *,
    num_chains: int = 1,
    extra_edges: int = 4,
) -> tuple[SubdividedGraph, CrossingResult]:
    """Build a deterministic proper cyclic k-level SubdividedGraph without calling Gurobi."""
    rng = Random(seed)
    layers: Layers = {}
    order: Layers = {}
    next_id = 0
    for i in range(num_layers):
        nodes: list[Node] = list(range(next_id, next_id + layer_sizes[i]))
        next_id += layer_sizes[i]
        layers[i] = nodes
        order[i] = list(nodes)

    all_nodes = tuple(range(next_id))
    dummy_nodes: set[Node] = set()
    edges: list[Edge] = []
    winding: Winding = {}

    # Plant multi-layer dummy chains with shared block order and zero inner winding
    span = num_layers - 1
    for c in range(min(num_chains, min(layer_sizes))):
        start_layer = rng.randrange(num_layers)
        chain_nodes = []
        for offset in range(span + 1):
            li = (start_layer + offset) % num_layers
            node = layers[li][c]
            chain_nodes.append(node)
            if 0 < offset < span:
                dummy_nodes.add(node)
        for u, v in itertools.pairwise(chain_nodes):
            e = (u, v)
            edges.append(e)
            winding[e] = 0

    existing = set(edges)
    for _ in range(extra_edges):
        for _attempt in range(20):
            i = rng.randrange(num_layers)
            j = (i + 1) % num_layers
            u = rng.choice(layers[i])
            v = rng.choice(layers[j])
            if (u, v) not in existing and (v, u) not in existing:
                if u in dummy_nodes or v in dummy_nodes:
                    continue
                existing.add((u, v))
                edges.append((u, v))
                winding[(u, v)] = rng.choice([-1, 0, 1])
                break

    original_nodes = tuple(n for n in all_nodes if n not in dummy_nodes)
    torus_flags = {
        (u, v): (
            next(li for li, ns in layers.items() if u in ns) == num_layers - 1
            and next(li for li, ns in layers.items() if v in ns) == 0
        )
        for u, v in edges
    }
    sub = SubdividedGraph(
        graph=Graph(all_nodes, tuple(edges)),
        layers=layers,
        original_nodes=original_nodes,
        torus_flags=torus_flags,
        weights={e: 1 for e in edges},
    )
    return sub, CrossingResult(order=order, winding_numbers=winding)


def test_exhaustive_oracle_24_cases_across_3_to_5_layers() -> None:
    """Verify exact relaxed and acyclic optima on 24 independent cases (L=3, 4, 5 x 8)."""
    configs = {
        3: [3, 3, 3],
        4: [3, 3, 3, 2],
        5: [2, 3, 2, 3, 2],
    }
    checked = 0
    for num_layers, sizes in configs.items():
        for trial in range(8):
            seed = 1000 * num_layers + trial
            sub, crossing = _build_fixture(
                num_layers,
                sizes,
                seed,
                num_chains=2 if num_layers >= 4 else 1,
                extra_edges=6 + trial % 4,
            )
            oracle_rel = _exhaustive_oracle(sub, crossing, require_dag=False)
            oracle_dag = _exhaustive_oracle(sub, crossing, require_dag=True)
            result, stats = optimize_joint_seam_with_stats(sub, crossing)
            assert result is not None
            assert stats.exact_optimal
            assert stats.expansions == 0
            assert stats.relaxed_cost == oracle_rel, (
                f"Relaxed mismatch L={num_layers} trial={trial}"
            )
            assert stats.final_cost == oracle_dag, (
                f"DAG mismatch L={num_layers} trial={trial}"
            )
            checked += 1
    assert checked == 24


def test_astar_matches_oracle_when_relaxed_optimum_is_cyclic() -> None:
    """Construct small cases where relaxed optimal cuts induce block cycles so A* activates."""
    for seed, expansions in ((5007, 8), (5061, 16)):
        sub, crossing = _build_fixture(5, [3] * 5, seed, num_chains=3, extra_edges=8)
        # Vary both original-to-original edges and chain ends, keeping inner windings zero.
        rng = Random(seed + 77)
        dummy = sub.dummy_nodes
        winding = {
            (u, v): w if u in dummy and v in dummy else rng.choice([-1, 0, 1])
            for (u, v), w in crossing.winding_numbers.items()
        }
        embedding = CrossingResult(crossing.order, winding)
        block_of = {
            node: bi
            for bi, nodes in enumerate(build_dummy_blocks(sub))
            for node in nodes
        }
        relaxed, _ = optimize_joint_seam_with_stats(
            sub, embedding, require_acyclic_blocks=False
        )
        assert relaxed is not None, seed
        assert not _independent_is_dag(relaxed.order, block_of), seed

        result, stats = optimize_joint_seam_with_stats(sub, embedding)
        assert result is not None, seed
        assert _independent_is_dag(result.order, block_of), seed
        assert stats == JointSeamStats(
            used_astar=True,
            expansions=expansions,
            relaxed_cost=2,
            final_cost=3,
            uniform_upper_bound=5,
        ), seed
        assert stats.relaxed_cost < stats.final_cost, seed
        assert stats.relaxed_cost == _exhaustive_oracle(
            sub, embedding, require_dag=False
        ), seed
        assert stats.final_cost == _exhaustive_oracle(
            sub, embedding, require_dag=True
        ), seed
        limited, limited_stats = optimize_joint_seam_with_stats(
            sub, embedding, max_expansions=2
        )
        assert limited is not None and _independent_is_dag(limited.order, block_of)
        assert limited_stats == JointSeamStats(
            used_astar=True,
            exact_optimal=False,
            expansions=2,
            relaxed_cost=2,
            final_cost=5,
            uniform_upper_bound=5,
            hit_expansion_limit=True,
        ), seed


def test_two_layer_bundled_pair_convention_regression() -> None:
    """Document and lock the intentional L=2 bundled-pair seam convention (mu_{1,0} = -mu_{0,1})."""
    nodes = (0, 1, 2, 3)
    edges = ((0, 2), (0, 3), (1, 2), (2, 0), (3, 0))
    layers: Layers = {0: [0, 1], 1: [2, 3]}
    sub = SubdividedGraph(
        graph=Graph(nodes, edges),
        layers=layers,
        original_nodes=nodes,
        torus_flags={
            (0, 2): False,
            (0, 3): False,
            (1, 2): False,
            (2, 0): True,
            (3, 0): True,
        },
        weights={e: 1 for e in edges},
    )
    crossing = CrossingResult(
        order={0: [0, 1], 1: [2, 3]},
        winding_numbers={
            (0, 2): 0,
            (0, 3): -1,
            (1, 2): 0,
            (2, 0): -1,
            (3, 0): -1,
        },
    )
    result, stats = optimize_joint_seam_with_stats(sub, crossing)
    assert result is not None
    assert stats.final_cost == 2
    assert stats.final_cost == _exhaustive_oracle(sub, crossing, require_dag=True)

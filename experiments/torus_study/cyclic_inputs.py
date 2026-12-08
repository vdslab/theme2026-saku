"""Matched cyclic inputs with explicit or witnessed directed cycles."""

from itertools import permutations
from random import Random

import networkx as nx

from torus_layout.models import Graph

from .inputs import Case

FAMILIES = ("random", "scc_chain", "planted_cycle", "ws_ring", "ws_random")
REWIRING = (0.0, 0.05, 0.15, 0.35, 0.7)
COHORTS = {
    "smoke": ((12,), (2,), range(1)),
    "explore": ((20, 50, 100), (2, 4), range(10)),
    "confirm": ((20, 50), (2, 4), range(100, 105)),
    "scale": ((200, 350, 500), (2, 4), range(200, 202)),
    "oracle": ((12,), (2,), range(300, 301)),
}


def directed(nodes, edges):
    graph = nx.DiGraph()
    graph.add_nodes_from(nodes)
    graph.add_edges_from(edges)
    return graph


def has_cycle(nodes, edges):
    return not nx.is_directed_acyclic_graph(directed(nodes, edges))


def cycle_arcs(nodes):
    return list(zip(nodes, nodes[1:] + nodes[:1], strict=True))


def ws_pair(nodes, density, seed):
    n = len(nodes)
    p = REWIRING[seed % len(REWIRING)]
    skeleton_rng = Random(seed)
    for skeleton_attempt in range(1, 1001):
        base = nx.connected_watts_strogatz_graph(n, density * 2, p, seed=skeleton_rng)
        skeleton = sorted((min(u, v), max(u, v)) for u, v in base.edges)
        ring = [(u, v) if v - u <= n - (v - u) else (v, u) for u, v in skeleton]
        if has_cycle(nodes, ring):
            break
    else:
        raise ValueError("could not generate a cyclic ring-oriented WS skeleton")
    orient = Random(seed + 100_003)
    for direction_attempt in range(1, 1001):
        random_edges = [(u, v) if orient.randrange(2) else (v, u) for u, v in skeleton]
        if has_cycle(nodes, random_edges):
            break
    else:
        raise ValueError("could not generate a cyclic random orientation")
    metadata = {
        "rewiring": p,
        "neighbors": density * 2,
        "skeleton_attempts": skeleton_attempt,
        "orientation_attempts": direction_attempt,
    }
    return ring, random_edges, metadata


def non_ws(family, nodes, count, seed):
    rng = Random(seed)
    n = len(nodes)
    known = []
    blocks = dict.fromkeys(nodes, 0)
    if family == "scc_chain":
        block_count = (2, 6)[seed % 2]
        groups = [
            nodes[i * n // block_count : (i + 1) * n // block_count]
            for i in range(block_count)
        ]
        blocks = {node: i for i, group in enumerate(groups) for node in group}
        edges = [edge for group in groups for edge in cycle_arcs(group)]
        edges.extend(
            (rng.choice(left), rng.choice(right))
            for left, right in zip(groups, groups[1:])
        )
        known = max(groups, key=len)
    elif family == "planted_cycle":
        known = nodes[: round(n * (0.60, 0.85, 1.0)[seed % 3])]
        edges = cycle_arcs(known)
        for v in nodes[len(known) :]:
            u = rng.randrange(v)
            edges.append((u, v) if rng.randrange(2) else (v, u))
    else:
        edges = []
        for v in nodes[1:]:
            u = rng.randrange(v)
            edges.append((u, v) if rng.randrange(2) else (v, u))
    present = set(edges)
    candidates = [
        (u, v)
        for u, v in permutations(nodes, 2)
        if (u, v) not in present and blocks[u] <= blocks[v]
    ]
    for attempt in range(1, 1001):
        sample = edges + rng.sample(candidates, count - len(edges))
        if known or has_cycle(nodes, sample):
            return sample, known, {"generation_attempts": attempt}
    raise ValueError("could not generate a cyclic random graph")


def witnessed_cycle(graph, seed, known):
    """Retain the longest DFS back-edge witness across seeded vertex/adjacency orders."""
    rng = Random(seed + 23_011)
    children = {u: sorted(graph.successors(u)) for u in graph}
    best = list(known)
    for _ in range(24):
        if len(best) == len(graph):
            break
        starts = sorted(graph)
        rng.shuffle(starts)
        visited = set()
        for start in starts:
            if start in visited:
                continue
            path, stack, index = (
                [start],
                [iter(rng.sample(children[start], len(children[start])))],
                {start: 0},
            )
            visited.add(start)
            while stack:
                v = next(stack[-1], None)
                if v is None:
                    del index[path.pop()]
                    stack.pop()
                elif v in index:
                    if len(path) - index[v] > len(best):
                        best = path[index[v] :]
                elif v not in visited:
                    visited.add(v)
                    index[v] = len(path)
                    path.append(v)
                    stack.append(iter(rng.sample(children[v], len(children[v]))))
    assert len(best) >= 2 and len(best) == len(set(best))
    assert all(graph.has_edge(u, v) for u, v in cycle_arcs(best))
    return best


def manifest(cohort, family, n, density, seed, edges, known, metadata):
    nodes = list(range(n))
    rng = Random(seed + 1_387)
    labels = rng.sample(nodes, n)
    edges = [(labels[u], labels[v]) for u, v in edges]
    rng.shuffle(edges)
    graph = directed(nodes, edges)
    assert (
        nx.is_weakly_connected(graph) and len(set(edges)) == len(edges) == density * n
    )
    known = [labels[u] for u in known]
    witness = witnessed_cycle(graph, seed, known)
    scc_sizes = sorted(map(len, nx.strongly_connected_components(graph)), reverse=True)
    name = f"{cohort}-{family}-{n}-{density}-{seed}"
    case = Case(name, family, seed, Graph(tuple(nodes), tuple(edges)))
    facts = case.manifest()
    return {
        **facts,
        **metadata,
        "cohort": cohort,
        "edges_per_node": density,
        "scc_sizes": scc_sizes,
        "witness_cycle": witness,
        "witness_length": len(witness),
        "planted_length": len(known),
        "clustering": nx.average_clustering(graph.to_undirected()),
        "ablation": cohort == "smoke"
        or (cohort == "explore" and n <= 50 and density == 2 and seed in (0, 7)),
    }


def build_cases(cohorts):
    for cohort in cohorts:
        sizes, densities, seeds = COHORTS[cohort]
        for n in sizes:
            for seed in seeds:
                for density in densities:
                    nodes = list(range(n))
                    ring, oriented, ws = ws_pair(nodes, density, seed)
                    for family in FAMILIES:
                        if family.startswith("ws_"):
                            edges, known, metadata = (
                                (ring if family == "ws_ring" else oriented),
                                [],
                                ws,
                            )
                        else:
                            edges, known, metadata = non_ws(
                                family, nodes, density * n, seed
                            )
                        yield manifest(
                            cohort, family, n, density, seed, edges, known, metadata
                        )

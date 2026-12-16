"""Large-scale graph suitability experiment (n <= 300) for the default torus layout."""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Mapping
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import ExitStack, contextmanager
import csv
from dataclasses import asdict
from datetime import UTC, datetime
import json
import math
from pathlib import Path
import platform
from random import Random
import signal
from statistics import median, pstdev
import sys
import time
from time import perf_counter
from typing import Any
from unittest.mock import patch
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "src"
for _p in (str(SRC_DIR), str(ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from gurobipy import GRB, GurobiError, gurobi
import networkx as nx

from generator.cyclic import generate_cyclic_graph
from generator.mixed import generate_mixed_graph
from torus_layout import pipeline
from torus_layout.layering import minimize_wraps
from torus_layout.layering.balance import diff as diff_balance
from torus_layout.layering.lib import solver as solver_lib
from torus_layout.models import Graph, PipelineConfig, PipelineResult
from torus_study.framework import completed_metrics, graphviz, radial_baseline
from torus_study.geometry import torus_routes, turns
from torus_study.stages import assignment_metrics, subdivision_metrics

DEFAULT_CONFIG = PipelineConfig()

FAMILIES: tuple[str, ...] = (
    "long_cycle_sparse",
    "long_cycle_chords",
    "parallel_cycles",
    "scc_chain_equal",
    "scc_chain_mixed",
    "cyclic_multi",
    "mixed_cycle_dag",
    "torus_grid",
    "ws_ring",
    "ws_random",
    "feedback_layered",
    "general_random",
    "dag",
)


class CaseTimeout(Exception):
    pass


@contextmanager
def time_limit(seconds: float):
    def _handle(*_):
        raise CaseTimeout()

    previous = signal.signal(signal.SIGALRM, _handle)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def _clean_edges(edges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    seen: set[tuple[int, int]] = set()
    out: list[tuple[int, int]] = []
    for u, v in edges:
        if u == v or (u, v) in seen:
            continue
        seen.add((u, v))
        out.append((u, v))
    return out


def _has_directed_cycle(nodes: list[int], edges: list[tuple[int, int]]) -> bool:
    g = nx.DiGraph()
    g.add_nodes_from(nodes)
    g.add_edges_from(edges)
    return not nx.is_directed_acyclic_graph(g)


def _ensure_weakly_connected(
    nodes: list[int], edges: list[tuple[int, int]], rng: Random
) -> list[tuple[int, int]]:
    g = nx.Graph()
    g.add_nodes_from(nodes)
    g.add_edges_from(edges)
    comps = [sorted(c) for c in nx.connected_components(g)]
    if len(comps) <= 1:
        return edges
    present = set(edges)
    for c1, c2 in zip(comps, comps[1:]):
        u = rng.choice(c1)
        v = rng.choice(c2)
        pair = (u, v) if rng.randrange(2) else (v, u)
        if pair not in present:
            edges.append(pair)
            present.add(pair)
    return edges


def _shuffle_graph(
    nodes: list[int],
    edges: list[tuple[int, int]],
    planted_cycles: list[list[int]],
    rng: Random,
) -> tuple[Graph, list[list[int]]]:
    labels = nodes.copy()
    rng.shuffle(labels)
    relabeled_edges = [(labels[u], labels[v]) for u, v in _clean_edges(edges)]
    rng.shuffle(relabeled_edges)
    relabeled_cycles = [[labels[u] for u in cyc] for cyc in planted_cycles]
    return Graph(tuple(sorted(nodes)), tuple(relabeled_edges)), relabeled_cycles


def _sample_extra_edges(
    nodes: list[int],
    present: set[tuple[int, int]],
    target_total: int,
    rng: Random,
    *,
    filter_fn=None,
) -> list[tuple[int, int]]:
    needed = max(0, target_total - len(present))
    if needed == 0:
        return []
    n = len(nodes)
    if n <= 120 and filter_fn is None:
        candidates = [
            (u, v) for u in nodes for v in nodes if u != v and (u, v) not in present
        ]
        return rng.sample(candidates, min(needed, len(candidates)))
    added: list[tuple[int, int]] = []
    attempts = 0
    max_attempts = max(1000, needed * 40)
    while len(added) < needed and attempts < max_attempts:
        attempts += 1
        u = rng.randrange(n)
        v = rng.randrange(n)
        if u == v or (u, v) in present:
            continue
        if filter_fn is not None and not filter_fn(u, v):
            continue
        present.add((u, v))
        added.append((u, v))
    return added


# ---------------------------------------------------------------------------
# 13 controlled families + Tier C causal sweeps
# ---------------------------------------------------------------------------


def _gen_long_cycle_sparse(
    n: int, variant: str, seed: int
) -> tuple[list[tuple[int, int]], list[list[int]]]:
    rng = Random(seed)
    cyc_len = max(3, round(0.75 * n))
    cyc = list(range(cyc_len))
    edges = [(cyc[i], cyc[(i + 1) % cyc_len]) for i in range(cyc_len)]
    for v in range(cyc_len, n):
        u = rng.randrange(v)
        edges.append((u, v) if rng.randrange(2) else (v, u))
    ratio = 1.3 if variant == "low" else 1.8
    present = set(edges)
    edges.extend(_sample_extra_edges(list(range(n)), present, round(n * ratio), rng))
    return edges, [cyc]


def _gen_long_cycle_chords(
    n: int, variant: str, seed: int
) -> tuple[list[tuple[int, int]], list[list[int]]]:
    rng = Random(seed)
    cyc = list(range(n))
    edges = [(i, (i + 1) % n) for i in range(n)]
    present = set(edges)
    fb_count = 2 if variant == "low" else max(4, n // 10)
    # Place local backward chords (forming small backward loops) and forward chords.
    step_span = max(3, n // (fb_count + 1))
    for k in range(fb_count):
        base = (k * step_span + rng.randrange(max(1, step_span // 2))) % n
        back_len = rng.randint(2, min(5, max(2, n // 4)))
        u = (base + back_len) % n
        v = base
        if u != v and (u, v) not in present:
            edges.append((u, v))
            present.add((u, v))
    fwd_count = max(2, round(n * (0.25 if variant == "low" else 0.55)))
    attempts = 0
    added = 0
    while added < fwd_count and attempts < fwd_count * 20:
        attempts += 1
        u = rng.randrange(n)
        jump = rng.randint(2, max(3, min(8, n // 3)))
        v = (u + jump) % n
        if u != v and (u, v) not in present:
            edges.append((u, v))
            present.add((u, v))
            added += 1
    return edges, [cyc]


def _gen_parallel_cycles(
    n: int, variant: str, seed: int
) -> tuple[list[tuple[int, int]], list[list[int]]]:
    rng = Random(seed)
    k = 3 if variant == "low" else 5
    k = min(k, max(2, n // 4))
    hub_in, hub_out = 0, 1
    rest = list(range(2, n))
    branches = [rest[i * len(rest) // k : (i + 1) * len(rest) // k] for i in range(k)]
    branches = [b for b in branches if len(b) >= 2]
    edges: list[tuple[int, int]] = []
    cycles: list[list[int]] = []
    for b in branches:
        cyc = [hub_in, *b, hub_out]
        if len(cyc) >= 3:
            cycles.append(cyc)
        edges.append((hub_in, b[0]))
        for a, c in zip(b, b[1:]):
            edges.append((a, c))
        edges.append((b[-1], hub_out))
        # Close loop inside the branch to make each parallel branch a directed cycle.
        edges.append((b[-1], b[0]))
        if len(b) >= 3:
            cycles.append(list(b))
    edges.append((hub_out, hub_in))
    present = set(edges)
    target = round(n * (1.5 if variant == "low" else 2.1))
    edges.extend(_sample_extra_edges(list(range(n)), present, target, rng))
    return _clean_edges(edges), cycles


def _gen_scc_chain_lengths(
    block_lengths: list[int], extra_ratio: float, seed: int
) -> tuple[list[tuple[int, int]], list[list[int]]]:
    rng = Random(seed)
    n = sum(block_lengths)
    nodes = list(range(n))
    blocks: list[list[int]] = []
    offset = 0
    for bl in block_lengths:
        blocks.append(nodes[offset : offset + bl])
        offset += bl
    block_idx = {u: idx for idx, b in enumerate(blocks) for u in b}
    edges: list[tuple[int, int]] = []
    for b in blocks:
        for i, u in enumerate(b):
            edges.append((u, b[(i + 1) % len(b)]))
    for b1, b2 in zip(blocks, blocks[1:]):
        edges.append((b1[-1], b2[0]))
        if len(b1) >= 3 and len(b2) >= 3:
            edges.append((rng.choice(b1), rng.choice(b2)))
    present = set(_clean_edges(edges))
    edges = list(present)
    target = round(n * extra_ratio)
    edges.extend(
        _sample_extra_edges(
            nodes,
            present,
            target,
            rng,
            filter_fn=lambda u, v: block_idx[u] <= block_idx[v],
        )
    )
    return edges, blocks


def _gen_scc_chain_equal(
    n: int, variant: str, seed: int
) -> tuple[list[tuple[int, int]], list[list[int]]]:
    block_size = 5 if n < 40 else (8 if n < 120 else 12)
    k = max(2, n // block_size)
    base, rem = divmod(n, k)
    lengths = [base + (1 if i < rem else 0) for i in range(k)]
    ratio = 1.5 if variant == "low" else 2.2
    return _gen_scc_chain_lengths(lengths, ratio, seed)


def _gen_scc_chain_mixed(
    n: int, variant: str, seed: int
) -> tuple[list[tuple[int, int]], list[list[int]]]:
    rng = Random(seed)
    ratios = [1, 2, 3] if n < 40 else [3, 5, 7, 11]
    total_r = sum(ratios)
    lengths = [max(3, round(n * r / total_r)) for r in ratios]
    diff = n - sum(lengths)
    lengths[-1] = max(3, lengths[-1] + diff)
    while sum(lengths) > n:
        idx = max(range(len(lengths)), key=lambda i: lengths[i])
        if lengths[idx] > 3:
            lengths[idx] -= 1
        else:
            break
    while sum(lengths) < n:
        lengths[rng.randrange(len(lengths))] += 1
    ratio = 1.5 if variant == "low" else 2.2
    return _gen_scc_chain_lengths(lengths, ratio, seed)


def _gen_cyclic_multi(
    n: int, variant: str, seed: int
) -> tuple[list[tuple[int, int]], list[list[int]]]:
    num_cycles = 3 if variant == "low" else 5
    target_ratio = 1.5 if variant == "low" else 2.2
    edge_prob = max(0.001, min(0.25, (target_ratio - 1.1) / max(1, n - 1)))
    _, edges = generate_cyclic_graph(
        n, num_cycles=num_cycles, edge_prob=edge_prob, seed=seed
    )
    cleaned = _clean_edges(list(edges))
    return cleaned, []


def _gen_mixed_cycle_dag(
    n: int, variant: str, seed: int
) -> tuple[list[tuple[int, int]], list[list[int]]]:
    cycle_prob = 0.5 if variant == "low" else 0.8
    edge_prob = max(0.01, min(0.3, 1.5 / max(1, n)))
    for attempt in range(20):
        _, edges = generate_mixed_graph(
            n, edge_prob=edge_prob, cycle_prob=cycle_prob, seed=seed * 31 + attempt
        )
        cleaned = _clean_edges(list(edges))
        cleaned = _ensure_weakly_connected(
            list(range(n)), cleaned, Random(seed + attempt)
        )
        if _has_directed_cycle(list(range(n)), cleaned):
            return cleaned, []
    return _gen_long_cycle_sparse(n, variant, seed)


def _gen_torus_grid(
    n: int, variant: str, seed: int
) -> tuple[list[tuple[int, int]], list[list[int]]]:
    rng = Random(seed)
    rows = max(3, round(math.sqrt(n)))
    cols = max(3, n // rows)
    while rows * cols > n and cols > 3:
        cols -= 1
    while rows * cols > n and rows > 3:
        rows -= 1
    grid_n = rows * cols
    edges: list[tuple[int, int]] = []
    cycles: list[list[int]] = []
    for r in range(rows):
        row_cyc = [r * cols + c for c in range(cols)]
        cycles.append(row_cyc)
        for c in range(cols):
            u = r * cols + c
            v_right = r * cols + ((c + 1) % cols)
            v_down = ((r + 1) % rows) * cols + c
            edges.append((u, v_right))
            edges.append((u, v_down))
    if variant == "mid":
        # Perturb 10% of edges (keep cycle intact via row cycles or rewire some)
        keep: list[tuple[int, int]] = []
        for e in edges:
            if rng.random() < 0.10:
                continue
            keep.append(e)
        edges = _ensure_weakly_connected(list(range(grid_n)), keep, rng)
        present = set(edges)
        edges.extend(_sample_extra_edges(list(range(grid_n)), present, grid_n * 2, rng))
    for v in range(grid_n, n):
        u = rng.randrange(v)
        edges.append((u, v) if rng.randrange(2) else (v, u))
    if not _has_directed_cycle(list(range(n)), edges):
        edges.append((1, 0))
    return _clean_edges(edges), cycles[:3]


def _make_ws_skeleton(
    n: int, k: int, seed: int, rewiring: float = 0.10
) -> list[tuple[int, int]]:
    attempt = 0
    while True:
        rng = Random(seed * 100 + attempt)
        base = nx.connected_watts_strogatz_graph(n, k, rewiring, seed=rng)
        ring_edges = [
            (u, v) if (v - u) % n <= (u - v) % n else (v, u)
            for u, v in sorted(base.edges)
        ]
        if _has_directed_cycle(list(range(n)), ring_edges):
            return sorted(base.edges)
        attempt += 1


def _orient_ws_random(
    n: int, undirected_edges: list[tuple[int, int]], seed: int
) -> list[tuple[int, int]]:
    nodes = list(range(n))
    attempt = 0
    while True:
        rng = Random(seed * 1000 + 17 + attempt)
        edges = [(u, v) if rng.randrange(2) else (v, u) for u, v in undirected_edges]
        if _has_directed_cycle(nodes, edges):
            return edges
        attempt += 1


def _gen_feedback_layered(
    n: int, variant: str, seed: int
) -> tuple[list[tuple[int, int]], list[list[int]]]:
    rng = Random(seed)
    num_layers = 5 if variant == "low" else 8
    num_layers = min(num_layers, max(3, n // 2))
    nodes = list(range(n))
    layers = [
        nodes[i * n // num_layers : (i + 1) * n // num_layers]
        for i in range(num_layers)
    ]
    layers = [l for l in layers if l]
    node_layer = {u: idx for idx, l in enumerate(layers) for u in l}
    edges: list[tuple[int, int]] = []
    for l1, l2 in zip(layers, layers[1:]):
        for u in l1:
            edges.append((u, rng.choice(l2)))
        for v in l2:
            edges.append((rng.choice(l1), v))
    edges = _clean_edges(edges)
    present = set(edges)
    target_total = round(n * (1.8 if variant == "low" else 2.4))
    fb_ratio = 0.12 if variant == "low" else 0.25
    num_fb = max(1, round(target_total * fb_ratio))
    fb_added = _sample_extra_edges(
        nodes,
        present,
        len(present) + num_fb,
        rng,
        filter_fn=lambda u, v: node_layer[u] > node_layer[v],
    )
    edges.extend(fb_added)
    fwd_added = _sample_extra_edges(
        nodes,
        present,
        target_total,
        rng,
        filter_fn=lambda u, v: node_layer[u] < node_layer[v],
    )
    edges.extend(fwd_added)
    if not _has_directed_cycle(nodes, edges):
        edges.append((layers[-1][0], layers[0][0]))
    return _clean_edges(edges), []


def _gen_general_random(
    n: int, variant: str, seed: int
) -> tuple[list[tuple[int, int]], list[list[int]]]:
    nodes = list(range(n))
    m = round(n * (1.5 if variant == "low" else 2.5))
    attempt = 0
    while True:
        rng = Random(seed * 100 + attempt)
        edges = [(rng.randrange(v), v) for v in nodes[1:]]
        edges = [(u, v) if rng.randrange(2) else (v, u) for u, v in edges]
        present = set(edges)
        edges.extend(_sample_extra_edges(nodes, present, m, rng))
        if _has_directed_cycle(nodes, edges):
            return edges, []
        attempt += 1


def _gen_dag(
    n: int, variant: str, seed: int
) -> tuple[list[tuple[int, int]], list[list[int]]]:
    rng = Random(seed)
    nodes = list(range(n))
    m = round(n * (1.5 if variant == "low" else 2.5))
    edges = [(rng.randrange(v), v) for v in nodes[1:]]
    present = set(edges)
    edges.extend(
        _sample_extra_edges(nodes, present, m, rng, filter_fn=lambda u, v: u < v)
    )
    return edges, []


def _gen_sweep_fold_feedback(
    n: int, fb_count: int, seed: int
) -> tuple[list[tuple[int, int]], list[list[int]]]:
    rng = Random(seed)
    cyc = list(range(n))
    edges = [(i, (i + 1) % n) for i in range(n)]
    present = set(edges)
    # Add `fb_count` non-overlapping backward jumps of length 3..6 to force multiple wraps.
    if fb_count > 0:
        stride = max(4, n // fb_count)
        for k in range(fb_count):
            start = (k * stride + rng.randrange(max(1, stride // 2))) % n
            jump = rng.randint(2, min(6, max(2, stride - 1)))
            u = (start + jump) % n
            v = start
            if u != v and (u, v) not in present:
                edges.append((u, v))
                present.add((u, v))
    return edges, [cyc]


def _gen_sweep_period_mismatch(
    lengths: list[int], topology: str, seed: int
) -> tuple[list[tuple[int, int]], list[list[int]]]:
    rng = Random(seed)
    if topology == "chain":
        return _gen_scc_chain_lengths(lengths, 1.35, seed)
    # parallel topology: hub_in=0 -> each cycle -> hub_out=1 -> hub_in
    n_total = 2 + sum(lengths)
    hub_in, hub_out = 0, 1
    edges: list[tuple[int, int]] = [(hub_out, hub_in)]
    cycles: list[list[int]] = []
    offset = 2
    for bl in lengths:
        b = list(range(offset, offset + bl))
        offset += bl
        cycles.append(b)
        edges.append((hub_in, b[0]))
        for i, u in enumerate(b):
            edges.append((u, b[(i + 1) % bl]))
        edges.append((b[-1], hub_out))
    present = set(_clean_edges(edges))
    edges = list(present)
    edges.extend(
        _sample_extra_edges(list(range(n_total)), present, round(n_total * 1.35), rng)
    )
    return edges, cycles


def _case_record(
    case_id: str,
    tier: str,
    family: str,
    variant: str,
    n: int,
    seed: int,
    skeleton_id: str,
    raw_edges: list[tuple[int, int]],
    planted_cycles: list[list[int]],
    extra_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    nodes = list(range(n))
    graph, relabeled_cycles = _shuffle_graph(
        nodes, raw_edges, planted_cycles, Random(seed * 31 + abs(hash(case_id)) % 997)
    )
    feats = compute_input_features(graph, relabeled_cycles)
    rec: dict[str, Any] = {
        "case_id": case_id,
        "tier": tier,
        "family": family,
        "variant": variant,
        "n": len(graph.nodes),
        "m": len(graph.edges),
        "seed": seed,
        "skeleton_id": skeleton_id,
        "nodes": list(graph.nodes),
        "edges": [list(e) for e in graph.edges],
        "planted_cycles": relabeled_cycles,
        "features": feats,
    }
    if extra_meta:
        rec["meta"] = extra_meta
    return rec


def compute_input_features(
    graph: Graph, planted_cycles: list[list[int]]
) -> dict[str, Any]:
    g = nx.DiGraph()
    g.add_nodes_from(graph.nodes)
    g.add_edges_from(graph.edges)
    n = g.number_of_nodes()
    m = g.number_of_edges()
    sccs = list(nx.strongly_connected_components(g))
    scc_sizes = [len(c) for c in sccs]
    nontrivial = [s for s in scc_sizes if s > 1]
    condensation = nx.condensation(g, sccs)
    cond_depth = (
        nx.dag_longest_path_length(condensation) + 1 if len(condensation) else 0
    )
    reciprocal_pairs = sum(1 for u, v in g.edges() if u < v and g.has_edge(v, u))
    undirected = g.to_undirected()
    weak_comps = nx.number_weakly_connected_components(g)
    cycle_rank = m - n + weak_comps
    return {
        "n": n,
        "m": m,
        "edge_ratio": m / n if n else 0.0,
        "density": nx.density(g),
        "scc_count": len(sccs),
        "nontrivial_scc_count": len(nontrivial),
        "largest_scc_size": max(scc_sizes, default=0),
        "largest_scc_fraction": max(scc_sizes, default=0) / n if n else 0.0,
        "cyclic_node_fraction": sum(nontrivial) / n if n else 0.0,
        "condensation_dag_depth": cond_depth,
        "reciprocal_pairs": reciprocal_pairs,
        "reciprocal_edge_fraction": (2 * reciprocal_pairs) / m if m else 0.0,
        "cycle_rank": cycle_rank,
        "undirected_clustering": nx.average_clustering(undirected),
        "max_total_degree": max((d for _, d in g.degree()), default=0),
        "has_cycle": not nx.is_directed_acyclic_graph(g),
        "planted_cycle_count": len(planted_cycles),
        "planted_cycle_max_len": max((len(c) for c in planted_cycles), default=0),
        "planted_cycle_lengths": [len(c) for c in planted_cycles],
    }


def _load_graphml_digraph(path: Path) -> Graph | None:
    raw = path.read_bytes()
    legacy = ET.fromstring(raw)
    contents = legacy.find("graph")
    if contents is not None:
        g = nx.MultiDiGraph()
        g.add_nodes_from(item.attrib["id"] for item in contents.findall("node"))
        g.add_edges_from(
            (e.attrib["source"], e.attrib["target"]) for e in contents.findall("edge")
        )
    else:
        g = nx.read_graphml(path)
    if not g.is_directed() or g.number_of_nodes() == 0:
        return None
    dg = nx.DiGraph(g)
    dg.remove_edges_from(list(nx.selfloop_edges(dg)))
    comps = list(nx.weakly_connected_components(dg))
    if not comps:
        return None
    comp = min(comps, key=lambda c: (-len(c), sorted(map(str, c))))
    sub = dg.subgraph(comp)
    if sub.number_of_nodes() < 4 or sub.number_of_nodes() > 300:
        return None
    ids = {node: idx for idx, node in enumerate(sorted(sub, key=str))}
    edges = sorted((ids[u], ids[v]) for u, v in sub.edges())
    return Graph(tuple(range(len(ids))), tuple(edges))


def _generate_tier_d_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    att_dir = ROOT / "output/torus_experiment_20261120/benchmark_sources/raw/att"
    if att_dir.exists():
        for path in sorted(att_dir.glob("*.graphml"))[:10]:
            graph = _load_graphml_digraph(path)
            if graph is None:
                continue
            feats = compute_input_features(graph, [])
            cases.append(
                {
                    "case_id": f"real-att-{path.stem}",
                    "tier": "D",
                    "family": "real_att",
                    "variant": "real",
                    "n": len(graph.nodes),
                    "m": len(graph.edges),
                    "seed": 0,
                    "skeleton_id": f"real-att-{path.stem}",
                    "nodes": list(graph.nodes),
                    "edges": [list(e) for e in graph.edges],
                    "planted_cycles": [],
                    "features": feats,
                }
            )
    tfl_path = ROOT / "tmp/tfl_input.jsonl"
    if tfl_path.exists():
        obj = json.loads(tfl_path.read_text().splitlines()[0])
        raw_nodes = obj["graph"]["nodes"]
        id_map = {u: i for i, u in enumerate(raw_nodes)}
        edges = [(id_map[u], id_map[v]) for u, v in obj["graph"]["edges"]]
        witness = [[id_map[u] for u in obj.get("witness_cycle", [])[:-1]]]
        graph = Graph(tuple(range(len(raw_nodes))), tuple(_clean_edges(edges)))
        feats = compute_input_features(graph, witness if len(witness[0]) >= 3 else [])
        cases.append(
            {
                "case_id": "real-tfl-circle",
                "tier": "D",
                "family": "real_tfl",
                "variant": "real",
                "n": len(graph.nodes),
                "m": len(graph.edges),
                "seed": 0,
                "skeleton_id": "real-tfl-circle",
                "nodes": list(graph.nodes),
                "edges": [list(e) for e in graph.edges],
                "planted_cycles": witness if len(witness[0]) >= 3 else [],
                "features": feats,
            }
        )
    return cases


def generate_cases(tiers: set[str], smoke: bool = False) -> list[dict[str, Any]]:
    if smoke:
        smoke_specs = [
            ("A", "long_cycle_chords", "low", 24, 1001),
            ("A", "long_cycle_chords", "mid", 24, 1001),
            ("A", "parallel_cycles", "low", 24, 1001),
            ("A", "scc_chain_equal", "low", 25, 1001),
            ("A", "scc_chain_mixed", "low", 25, 1001),
            ("A", "torus_grid", "low", 25, 1001),
            ("A", "ws_ring", "low", 24, 1001),
            ("A", "ws_random", "low", 24, 1001),
            ("A", "general_random", "low", 24, 1001),
            ("A", "dag", "low", 24, 1001),
            ("C", "sweep_fold_feedback", "fb3", 40, 2001),
            ("C", "sweep_chain_count", "k4", 48, 2001),
            ("C", "sweep_period_mismatch", "coprime-chain", 48, 2001),
            ("B", "ws_ring", "low", 300, 3001),
            ("B", "scc_chain_equal", "low", 300, 3001),
        ]
        cases: list[dict[str, Any]] = []
        ws_cache: dict[tuple[int, str, int], list[tuple[int, int]]] = {}
        for tier, family, variant, n, seed in smoke_specs:
            if family in ("ws_ring", "ws_random"):
                k = 4 if variant == "low" else 6
                key = (n, variant, seed)
                if key not in ws_cache:
                    ws_cache[key] = _make_ws_skeleton(n, k, seed)
                skel = ws_cache[key]
                if family == "ws_ring":
                    edges = [
                        (u, v) if (v - u) % n <= (u - v) % n else (v, u)
                        for u, v in skel
                    ]
                    cyc = [list(range(n))] if k >= 2 else []
                else:
                    edges = _orient_ws_random(n, skel, seed)
                    cyc = []
                cases.append(
                    _case_record(
                        f"{tier}-{family}-{variant}-n{n}-s{seed}",
                        tier,
                        family,
                        variant,
                        n,
                        seed,
                        f"ws-{n}-{variant}-{seed}",
                        edges,
                        cyc,
                    )
                )
            elif family == "sweep_fold_feedback":
                edges, cyc = _gen_sweep_fold_feedback(n, 3, seed)
                cases.append(
                    _case_record(
                        f"{tier}-{family}-{variant}-n{n}-s{seed}",
                        tier,
                        family,
                        variant,
                        n,
                        seed,
                        f"fb-{n}-s{seed}",
                        edges,
                        cyc,
                        {"fb_count": 3},
                    )
                )
            elif family == "sweep_chain_count":
                edges, cyc = _gen_scc_chain_lengths([12, 12, 12, 12], 1.35, seed)
                cases.append(
                    _case_record(
                        f"{tier}-{family}-{variant}-n{n}-s{seed}",
                        tier,
                        family,
                        variant,
                        n,
                        seed,
                        f"chain4-s{seed}",
                        edges,
                        cyc,
                        {"chain_k": 4},
                    )
                )
            elif family == "sweep_period_mismatch":
                edges, cyc = _gen_sweep_period_mismatch([7, 11, 13, 17], "chain", seed)
                cases.append(
                    _case_record(
                        f"{tier}-{family}-{variant}-n{len(edges) * 0 + 48}-s{seed}",
                        tier,
                        family,
                        variant,
                        48,
                        seed,
                        f"pm-coprime-chain-s{seed}",
                        edges,
                        cyc,
                        {"pattern": "coprime", "topology": "chain"},
                    )
                )
            else:
                edges, cyc = _build_family_graph(family, n, variant, seed)
                cases.append(
                    _case_record(
                        f"{tier}-{family}-{variant}-n{n}-s{seed}",
                        tier,
                        family,
                        variant,
                        n,
                        seed,
                        f"{family}-{n}-{variant}-{seed}",
                        edges,
                        cyc,
                    )
                )
        return cases

    cases = []
    ws_cache = {}

    def add_family_case(tier: str, family: str, variant: str, n: int, seed: int):
        if family in ("ws_ring", "ws_random"):
            k = 4 if variant == "low" else 6
            key = (n, variant, seed)
            if key not in ws_cache:
                ws_cache[key] = _make_ws_skeleton(n, k, seed)
            skel = ws_cache[key]
            skel_id = f"ws-{n}-{variant}-{seed}"
            if family == "ws_ring":
                edges = [
                    (u, v) if (v - u) % n <= (u - v) % n else (v, u) for u, v in skel
                ]
                cyc = [list(range(n))]
            else:
                edges = _orient_ws_random(n, skel, seed)
                cyc = []
        else:
            edges, cyc = _build_family_graph(family, n, variant, seed)
            skel_id = f"{family}-{n}-{variant}-{seed}"
        cases.append(
            _case_record(
                f"{tier}-{family}-{variant}-n{n}-s{seed}",
                tier,
                family,
                variant,
                n,
                seed,
                skel_id,
                edges,
                cyc,
            )
        )

    if "A" in tiers:
        for n in (16, 30, 50, 80, 120):
            for variant in ("low", "mid"):
                for seed in (1001, 1002, 1003, 1004):
                    for family in FAMILIES:
                        add_family_case("A", family, variant, n, seed)

    if "B" in tiers:
        rep_mid = {
            "ws_ring",
            "ws_random",
            "scc_chain_equal",
            "long_cycle_chords",
            "parallel_cycles",
            "general_random",
        }
        for n in (180, 240, 300):
            for seed in (3001, 3002):
                for family in FAMILIES:
                    add_family_case("B", family, "low", n, seed)
            for family in FAMILIES:
                if family in rep_mid:
                    add_family_case("B", family, "mid", n, 3001)

    if "C" in tiers:
        for fb in (0, 1, 2, 3, 5, 8, 12):
            for seed in (2001, 2002, 2003, 2004):
                edges, cyc = _gen_sweep_fold_feedback(60, fb, seed)
                cases.append(
                    _case_record(
                        f"C-sweep_fold_feedback-fb{fb}-n60-s{seed}",
                        "C",
                        "sweep_fold_feedback",
                        f"fb{fb}",
                        60,
                        seed,
                        f"fb60-s{seed}",
                        edges,
                        cyc,
                        {"fb_count": fb},
                    )
                )
        for k in (1, 2, 3, 4, 6, 8, 12, 16, 25):
            for seed in (2101, 2102, 2103):
                lengths = [12] * k
                edges, cyc = _gen_scc_chain_lengths(lengths, 1.35, seed)
                n_val = 12 * k
                cases.append(
                    _case_record(
                        f"C-sweep_chain_count-k{k}-n{n_val}-s{seed}",
                        "C",
                        "sweep_chain_count",
                        f"k{k}",
                        n_val,
                        seed,
                        f"chain-k{k}-s{seed}",
                        edges,
                        cyc,
                        {"chain_k": k},
                    )
                )
        pm_specs = [
            ("equal", [12, 12, 12, 12]),
            ("multiple", [6, 12, 18, 12]),
            ("coprime", [7, 11, 13, 17]),
            ("asymmetric", [4, 4, 4, 36]),
        ]
        for label, lengths in pm_specs:
            for topo in ("chain", "parallel"):
                for seed in (2201, 2202, 2203, 2204):
                    edges, cyc = _gen_sweep_period_mismatch(lengths, topo, seed)
                    n_val = sum(lengths) + (2 if topo == "parallel" else 0)
                    cases.append(
                        _case_record(
                            f"C-sweep_period_mismatch-{label}_{topo}-n{n_val}-s{seed}",
                            "C",
                            "sweep_period_mismatch",
                            f"{label}_{topo}",
                            n_val,
                            seed,
                            f"pm-{label}-{topo}-s{seed}",
                            edges,
                            cyc,
                            {"pattern": label, "topology": topo, "lengths": lengths},
                        )
                    )

    if "D" in tiers:
        cases.extend(_generate_tier_d_cases())

    return cases


def _build_family_graph(
    family: str, n: int, variant: str, seed: int
) -> tuple[list[tuple[int, int]], list[list[int]]]:
    dispatch = {
        "long_cycle_sparse": _gen_long_cycle_sparse,
        "long_cycle_chords": _gen_long_cycle_chords,
        "parallel_cycles": _gen_parallel_cycles,
        "scc_chain_equal": _gen_scc_chain_equal,
        "scc_chain_mixed": _gen_scc_chain_mixed,
        "cyclic_multi": _gen_cyclic_multi,
        "mixed_cycle_dag": _gen_mixed_cycle_dag,
        "torus_grid": _gen_torus_grid,
        "feedback_layered": _gen_feedback_layered,
        "general_random": _gen_general_random,
        "dag": _gen_dag,
    }
    return dispatch[family](n, variant, seed)


# ---------------------------------------------------------------------------
# Measurement helpers
# ---------------------------------------------------------------------------


def _percentile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    pos = q * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _route_distribution_metrics(
    routes: list[Any],
    layer_pitch: float,
    diagonal: float,
    *,
    compute_bends: bool = True,
) -> dict[str, Any]:
    lengths = [
        sum(math.dist(a, b) for a, b in zip(r.points, r.points[1:])) for r in routes
    ]
    sorted_len = sorted(lengths)
    m = len(lengths)
    mean_len = sum(lengths) / m if m else 0.0
    med_len = median(sorted_len) if m else 0.0
    p95_len = _percentile(sorted_len, 0.95)
    max_len = max(sorted_len, default=0.0)
    sd_len = pstdev(lengths) if m > 1 else 0.0
    pitch = layer_pitch if layer_pitch > 0 else 1.0
    diag = diagonal if diagonal > 0 else 1.0
    out: dict[str, Any] = {
        "layer_pitch": pitch,
        "mean_length_in_layer_pitch": mean_len / pitch,
        "median_length_in_layer_pitch": med_len / pitch,
        "p95_length_in_layer_pitch": p95_len / pitch,
        "max_length_in_layer_pitch": max_len / pitch,
        "mean_length_per_frame_diagonal": mean_len / diag,
        "median_length_per_frame_diagonal": med_len / diag,
        "edge_length_cv": sd_len / mean_len if mean_len > 0 else 0.0,
        "edge_length_max_over_median": max_len / med_len if med_len > 0 else 0.0,
        "edge_length_p95_over_p50": p95_len / med_len if med_len > 0 else 0.0,
    }
    if compute_bends:
        bend_counts = [turns(r.corners) for r in routes]
        total_bends = sum(bend_counts)
        out["bends_per_edge"] = total_bends / m if m else 0.0
        out["straight_edge_fraction"] = (
            sum(1 for b in bend_counts if b == 0) / m if m else 0.0
        )
    return out


def _dot_rank_metrics(graph: Graph, dot_exe: str, timeout: float) -> dict[str, Any]:
    # Extract node x-coordinates from dot JSON to get exact used_layers and layer pitch.
    import subprocess

    ids = {node: f"n{idx}" for idx, node in enumerate(graph.nodes)}
    source = "digraph {\n"
    source += "".join(f"{ids[u]};\n" for u in graph.nodes)
    source += "".join(f"{ids[u]} -> {ids[v]};\n" for u, v in graph.edges) + "}\n"
    proc = subprocess.run(
        [dot_exe, "-Kdot", "-Gsplines=polyline", "-Grankdir=LR", "-Tjson"],
        input=source,
        encoding="utf-8",
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=timeout,
        check=True,
    )
    parsed = json.loads(proc.stdout)
    xs = [
        round(float(obj["pos"].split(",")[0]), 1)
        for obj in parsed.get("objects", [])
        if "pos" in obj
    ]
    counts = Counter(xs)
    unique_xs = sorted(counts)
    diffs = [b - a for a, b in zip(unique_xs, unique_xs[1:]) if b > a]
    return {
        "used_layers": len(unique_xs),
        "max_layer_width": max(counts.values(), default=0),
        "dot_layer_pitch": median(diffs) if diffs else 1.0,
    }


def _planted_cycle_wrap_stats(
    planted_cycles: list[list[int]], flags: Mapping[Any, bool]
) -> dict[str, Any]:
    if not planted_cycles:
        return {
            "planted_cycle_wraps_list": [],
            "max_planted_cycle_wraps": 0,
            "min_planted_cycle_wraps": 0,
            "folded_cycle_count": 0,
        }
    wraps_list: list[int] = []
    for cyc in planted_cycles:
        w = sum(
            1
            for i in range(len(cyc))
            if flags.get((cyc[i], cyc[(i + 1) % len(cyc)]), False)
        )
        wraps_list.append(w)
    return {
        "planted_cycle_wraps_list": wraps_list,
        "max_planted_cycle_wraps": max(wraps_list),
        "min_planted_cycle_wraps": min(wraps_list),
        "folded_cycle_count": sum(1 for w in wraps_list if w >= 2),
    }


@contextmanager
def _trace_solver(
    solve_seconds: float, trace: list[dict[str, Any]], *, local_license: bool
):
    def tracked_optimize(model):
        model.Params.TimeLimit = solve_seconds
        model.Params.Threads = 1
        model.Params.Seed = 0
        model.Params.MIPGap = 0
        try:
            model.optimize()
        except GurobiError as error:
            trace.append({"model": model.ModelName, "error": str(error)})
            raise
        entry: dict[str, Any] = {
            "model": model.ModelName,
            "status": int(model.Status),
            "sol_count": int(model.SolCount),
            "runtime": float(model.Runtime),
        }
        if model.SolCount > 0:
            entry["objective"] = float(model.ObjVal)
        try:
            entry["bound"] = float(model.ObjBound)
        except GurobiError:
            pass
        trace.append(entry)

    with ExitStack() as stack:
        if local_license:
            stack.enter_context(solver_lib.use_local_license(True))
        stack.enter_context(patch.object(minimize_wraps, "optimize", tracked_optimize))
        stack.enter_context(patch.object(diff_balance, "optimize", tracked_optimize))
        yield


def _check_optimality(
    trace: list[dict[str, Any]], layer_count: int | None, torus_count: int | None
) -> tuple[bool, bool, bool]:
    search_calls = [e for e in trace if e.get("model") == "Torus_Minimize_Torus_Edges"]
    balance_calls = [e for e in trace if e.get("model") == "Torus_Balance_Diff"]
    if not search_calls or layer_count is None or torus_count is None:
        return False, False, False
    # Search optimality requires optimal/infeasible proof on all search steps (at least upper bound & optimal layer).
    search_opt = all(
        e.get("status") in (GRB.OPTIMAL, GRB.INFEASIBLE) for e in search_calls
    )
    balance_opt = bool(balance_calls) and all(
        e.get("status") == GRB.OPTIMAL for e in balance_calls
    )
    return search_opt, balance_opt, search_opt and balance_opt


def _run_torus_single(
    case: dict[str, Any], solve_seconds: float, *, local_license: bool
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    graph = Graph(tuple(case["nodes"]), tuple(tuple(e) for e in case["edges"]))
    trace: list[dict[str, Any]] = []
    with _trace_solver(solve_seconds, trace, local_license=local_license):
        t0 = perf_counter()
        result = pipeline.run_pipeline(graph, DEFAULT_CONFIG)
        total_seconds = perf_counter() - t0

    if result is None:
        return {
            "status": "no_solution",
            "layout_seconds": total_seconds,
            "search_optimal": False,
            "balance_optimal": False,
            "solver_optimal": False,
        }, trace

    assign_m = assignment_metrics(
        graph, result.assignment, result.search.layer_count, result.search.torus_count
    )
    paths, sub_m = subdivision_metrics(graph, result.subdivided)
    if assign_m["assignment_violations"] or sub_m["unit_span_violations"]:
        return {
            "status": "invalid_layout",
            "layout_seconds": total_seconds,
            **assign_m,
            **sub_m,
        }, trace

    routes, bounds = torus_routes(
        paths, result.subdivided, result.crossing, result.coordinates
    )
    comp_m = completed_metrics(routes, bounds)
    diagonal = math.hypot(bounds[2], bounds[3])
    dist_m = _route_distribution_metrics(routes, 1.0, diagonal, compute_bends=True)
    rev = sum(any(b[0] < a[0] for a, b in zip(r.points, r.points[1:])) for r in routes)
    search_opt, bal_opt, solver_opt = _check_optimality(
        trace, result.search.layer_count, result.search.torus_count
    )
    wrap_m = _planted_cycle_wrap_stats(
        case.get("planted_cycles", []), result.assignment.torus_flags
    )
    m = len(graph.edges)
    layer_counts = Counter(result.assignment.node_to_layer.values())
    row = {
        "status": "ok",
        "solver_optimal": solver_opt,
        "search_optimal": search_opt,
        "balance_optimal": bal_opt,
        "seam_method_used": result.seam_method_used,
        "layout_seconds": total_seconds,
        "search_seconds": result.search.runtime,
        "balance_seconds": result.balance_time,
        "subdivision_seconds": result.subdivision_time,
        "crossing_seconds": result.crossing_time,
        "coordinate_seconds": result.coordinate_time,
        "model_layers": result.search.layer_count,
        "used_layers": assign_m["occupied_layers"],
        "max_layer_width": max(layer_counts.values(), default=0),
        "rank_wrap_edges": assign_m["rank_wrap_edges"],
        "mfas_fraction": assign_m["rank_wrap_edges"] / m if m else 0.0,
        "dummy_nodes": sub_m["dummy_nodes"],
        "proper_edges": sub_m["proper_edges"],
        "reverse_direction_edges": rev,
        "reverse_direction_fraction": rev / m if m else 0.0,
        "geometric_crossings": comp_m["geometric_crossings"],
        "crossings_per_edge": comp_m["geometric_crossings"] / m if m else 0.0,
        "crossing_edge_pairs": comp_m["crossing_edge_pairs"],
        "overlapping_edge_pairs": comp_m["overlapping_edge_pairs"],
        "bends": comp_m["bends"],
        "x_seam_edges": comp_m["x_seam_edges"],
        "x_seam_fraction": comp_m["x_seam_edges"] / m if m else 0.0,
        "y_seam_edges": comp_m["y_seam_edges"],
        "y_seam_fraction": comp_m["y_seam_edges"] / m if m else 0.0,
        "either_seam_fraction": comp_m["either_seam_edges"] / m if m else 0.0,
        "y_seam_events": comp_m["y_seam_events"],
        "fundamental_area": comp_m.get("fundamental_area", 0.0),
        "frame_aspect": comp_m.get("frame_aspect"),
        "assignment_violations": assign_m["assignment_violations"],
        "unit_span_violations": sub_m["unit_span_violations"],
        **dist_m,
        **wrap_m,
    }
    return row, trace


def _run_dot_single(
    case: dict[str, Any], dot_exe: str, timeout: float
) -> dict[str, Any]:
    graph = Graph(tuple(case["nodes"]), tuple(tuple(e) for e in case["edges"]))
    m = len(graph.edges)
    metrics, layout = graphviz(graph, dot_exe, timeout=timeout, engine="dot")
    routes, _ = layout
    rank_m = _dot_rank_metrics(graph, dot_exe, timeout)
    diagonal = math.hypot(
        metrics["centerline_bbox_width"], metrics["centerline_bbox_height"]
    )
    dist_m = _route_distribution_metrics(
        routes, rank_m["dot_layer_pitch"], diagonal, compute_bends=True
    )
    rev = metrics.get("reverse_direction_edges", 0)
    return {
        "status": "ok",
        "layout_seconds": metrics["layout_seconds"],
        "used_layers": rank_m["used_layers"],
        "max_layer_width": rank_m["max_layer_width"],
        "reverse_direction_edges": rev,
        "reverse_direction_fraction": rev / m if m else 0.0,
        "same_rank_edges": metrics.get("same_rank_edges", 0),
        "geometric_crossings": metrics["geometric_crossings"],
        "crossings_per_edge": metrics["geometric_crossings"] / m if m else 0.0,
        "crossing_edge_pairs": metrics["crossing_edge_pairs"],
        "overlapping_edge_pairs": metrics["overlapping_edge_pairs"],
        "bends": metrics["bends"],
        "frame_aspect": metrics.get("frame_aspect"),
        **dist_m,
    }


def _run_radial_single(case: dict[str, Any]) -> dict[str, Any]:
    graph = Graph(tuple(case["nodes"]), tuple(tuple(e) for e in case["edges"]))
    m = len(graph.edges)
    metrics, layout = radial_baseline(graph)
    routes, _ = layout
    diagonal = math.hypot(
        metrics["centerline_bbox_width"], metrics["centerline_bbox_height"]
    )
    dist_m = _route_distribution_metrics(routes, 1.0, diagonal, compute_bends=False)
    rev = metrics["reverse_direction_edges"]
    return {
        "status": "ok",
        "layout_seconds": metrics["layout_seconds"],
        "used_layers": metrics["layers"],
        "dummy_nodes": metrics["dummy_nodes"],
        "reverse_direction_edges": rev,
        "reverse_direction_fraction": rev / m if m else 0.0,
        "geometric_crossings": metrics["geometric_crossings"],
        "crossings_per_edge": metrics["geometric_crossings"] / m if m else 0.0,
        "crossing_edge_pairs": metrics["crossing_edge_pairs"],
        "overlapping_edge_pairs": metrics["overlapping_edge_pairs"],
        "bends": metrics["bends"],
        "bends_per_edge": metrics["bends"] / m if m else 0.0,
        "straight_edge_fraction": None,
        "frame_aspect": metrics.get("frame_aspect"),
        **dist_m,
    }


def evaluate_case(
    case: dict[str, Any],
    *,
    dot_exe: str,
    solve_seconds: float,
    large_solve_seconds: float,
    case_seconds: float,
    radial_max_n: int,
    local_license: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    n = case["n"]
    s_limit = large_solve_seconds if n >= 180 else solve_seconds
    c_limit = max(case_seconds, 120.0) if n >= 180 else case_seconds
    rows: list[dict[str, Any]] = []
    solver_records: list[dict[str, Any]] = []

    base_info = {
        "case_id": case["case_id"],
        "tier": case["tier"],
        "family": case["family"],
        "variant": case["variant"],
        "n": n,
        "m": case["m"],
        "seed": case["seed"],
        "skeleton_id": case["skeleton_id"],
    }

    # 1. torus
    try:
        with time_limit(c_limit):
            t_row, trace = _run_torus_single(case, s_limit, local_license=local_license)
            rows.append({**base_info, "method": "torus", **t_row})
            for idx, entry in enumerate(trace):
                solver_records.append(
                    {"case_id": case["case_id"], "call_index": idx, **entry}
                )
    except CaseTimeout:
        rows.append(
            {
                **base_info,
                "method": "torus",
                "status": "timeout",
                "layout_seconds": c_limit,
                "solver_optimal": False,
            }
        )
    except Exception as error:
        rows.append(
            {
                **base_info,
                "method": "torus",
                "status": "error",
                "error": str(error),
                "solver_optimal": False,
            }
        )

    # 2. dot
    try:
        d_row = _run_dot_single(case, dot_exe, timeout=30.0)
        rows.append({**base_info, "method": "dot", **d_row})
    except Exception as error:
        rows.append(
            {
                **base_info,
                "method": "dot",
                "status": "error",
                "error": str(error),
            }
        )

    # 3. radial
    if n <= radial_max_n:
        try:
            with time_limit(30.0):
                r_row = _run_radial_single(case)
                rows.append({**base_info, "method": "radial", **r_row})
        except CaseTimeout:
            rows.append(
                {
                    **base_info,
                    "method": "radial",
                    "status": "timeout",
                    "layout_seconds": 30.0,
                }
            )
        except Exception as error:
            rows.append(
                {
                    **base_info,
                    "method": "radial",
                    "status": "error",
                    "error": str(error),
                }
            )
    else:
        rows.append({**base_info, "method": "radial", "status": "skipped_large_n"})

    return rows, solver_records


def _worker_evaluate(payload: tuple[dict[str, Any], dict[str, Any]]):
    case, opts = payload
    return evaluate_case(case, **opts)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tiers", default="A,B,C,D")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--solve-seconds", type=float, default=5.0)
    parser.add_argument("--large-solve-seconds", type=float, default=8.0)
    parser.add_argument("--case-seconds", type=float, default=60.0)
    parser.add_argument("--radial-max-n", type=int, default=120)
    parser.add_argument("--dot", default="dot")
    parser.add_argument("--local-license", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    out_dir: Path = args.output
    out_dir.mkdir(parents=True, exist_ok=True)
    tiers = {t.strip().upper() for t in args.tiers.split(",") if t.strip()}
    cases = generate_cases(tiers, smoke=args.smoke)

    done_ids: set[str] = set()
    rows_path = out_dir / "rows.jsonl"
    solver_path = out_dir / "solver.jsonl"
    inputs_path = out_dir / "inputs.jsonl"
    log_path = out_dir / "run.log"

    if args.resume and rows_path.exists():
        counts = Counter()
        for line in rows_path.read_text().splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            counts[r["case_id"]] += 1
        done_ids = {cid for cid, c in counts.items() if c >= 3}

    if not args.resume or not inputs_path.exists():
        with inputs_path.open("w", encoding="utf-8") as f:
            for c in cases:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")

    settings = {
        "created_at": datetime.now(UTC).isoformat(),
        "python": platform.python_version(),
        "gurobi": ".".join(map(str, gurobi.version())),
        "platform": platform.platform(),
        "pipeline_config": asdict(DEFAULT_CONFIG),
        "tiers": sorted(tiers),
        "smoke": args.smoke,
        "jobs": args.jobs,
        "solve_seconds": args.solve_seconds,
        "large_solve_seconds": args.large_solve_seconds,
        "case_seconds": args.case_seconds,
        "radial_max_n": args.radial_max_n,
        "local_license": args.local_license,
        "total_cases": len(cases),
    }
    (out_dir / "settings.json").write_text(
        json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    pending = [c for c in cases if c["case_id"] not in done_ids]
    opts = {
        "dot_exe": args.dot,
        "solve_seconds": args.solve_seconds,
        "large_solve_seconds": args.large_solve_seconds,
        "case_seconds": args.case_seconds,
        "radial_max_n": args.radial_max_n,
        "local_license": args.local_license,
    }

    started_all = perf_counter()
    mode = "a" if args.resume else "w"
    completed = 0
    with (
        rows_path.open(mode, encoding="utf-8") as rf,
        solver_path.open(mode, encoding="utf-8") as sf,
        log_path.open(mode, encoding="utf-8") as lf,
    ):
        lf.write(
            f"[{datetime.now(UTC).isoformat()}] start total={len(cases)} pending={len(pending)} jobs={args.jobs}\n"
        )
        lf.flush()
        if args.jobs <= 1:
            for c in pending:
                r_list, s_list = evaluate_case(c, **opts)
                for r in r_list:
                    rf.write(json.dumps(r, ensure_ascii=False) + "\n")
                for s in s_list:
                    sf.write(json.dumps(s, ensure_ascii=False) + "\n")
                completed += 1
                if completed % 10 == 0 or completed == len(pending):
                    msg = f"progress {completed}/{len(pending)} elapsed={perf_counter() - started_all:.1f}s"
                    print(msg, flush=True)
                    lf.write(msg + "\n")
                rf.flush()
                sf.flush()
                lf.flush()
        else:
            with ProcessPoolExecutor(max_workers=args.jobs) as ex:
                futures = {
                    ex.submit(_worker_evaluate, (c, opts)): c["case_id"]
                    for c in pending
                }
                for fut in as_completed(futures):
                    cid = futures[fut]
                    try:
                        r_list, s_list = fut.result()
                    except Exception as exc:
                        lf.write(f"worker_error {cid}: {exc}\n")
                        lf.flush()
                        continue
                    for r in r_list:
                        rf.write(json.dumps(r, ensure_ascii=False) + "\n")
                    for s in s_list:
                        sf.write(json.dumps(s, ensure_ascii=False) + "\n")
                    completed += 1
                    if completed % 10 == 0 or completed == len(pending):
                        msg = f"progress {completed}/{len(pending)} elapsed={perf_counter() - started_all:.1f}s"
                        print(msg, flush=True)
                        lf.write(msg + "\n")
                    rf.flush()
                    sf.flush()
                    lf.flush()
        lf.write(
            f"[{datetime.now(UTC).isoformat()}] finished elapsed={perf_counter() - started_all:.1f}s\n"
        )


if __name__ == "__main__":
    main()

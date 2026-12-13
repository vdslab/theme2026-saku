"""Generate non-DAG graphs, render dot/radial/torus layouts, and build a comparison HTML gallery."""

from __future__ import annotations

import argparse
import html
import itertools
import json
import math
import os
import shutil
import subprocess
import sys
import webbrowser
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from random import Random
from time import perf_counter
from typing import Any

os.environ.setdefault("MPLBACKEND", "Agg")
os.environ.setdefault("MPLCONFIGDIR", "/tmp/torus-layout-mpl")

ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "src"
for path in (SRC_DIR, ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import matplotlib.pyplot as plt
import networkx as nx
from matplotlib.font_manager import findfont
from PIL import Image, ImageDraw, ImageFont

from experiments.torus_study.framework import completed_metrics, radial_drawing_metrics
from experiments.torus_study.geometry import planar_route, torus_routes
from experiments.torus_study.stages import subdivision_metrics
from generator import generate_graph
from generator.lib.randomness import resolve_seed
from generator.random_oriented_watts_strogatz import (
    generate_watts_strogatz_digraph,
)
from layout_common.cycle_removal import remove_cycles
from layout_common.hierarchy import insert_dummy_nodes
from radial_layout.coordinate_assignment import assign_coordinates
from radial_layout.crossing_reduction import reduce_crossings
from radial_layout.drawing import (
    _sample_chain,
    _sampling_steps,
    create_radial_figure,
)
from radial_layout.layer_assignment import assign_layers
from torus_layout.crossing import count_crossings
from torus_layout.drawing import DrawingOptions, draw_layout
from torus_layout.layering.lib.solver import use_local_license
from torus_layout.models import Edge, Graph
from torus_layout.pipeline import run_pipeline

PATTERNS: tuple[str, ...] = (
    "random",
    "cyclic",
    "mixed",
    "watts_strogatz",
    "ws_random",
    "scc_chain",
    "planted_cycle",
    "feedback_layered",
)

METHODS: tuple[str, ...] = ("dot", "radial", "torus")
DEFAULT_SAVED_PATH = ROOT / "output" / "comparison_gallery" / "saved.json"

# Shared physical style constants so dot and torus match visually.
NODE_DIAMETER_IN = 0.42
RANK_SEP_IN = 0.63
NODE_SEP_IN = 0.25
LAYER_STEP_IN = NODE_DIAMETER_IN + RANK_SEP_IN
NODE_STEP_IN = NODE_DIAMETER_IN + NODE_SEP_IN
NODE_FONT_SIZE_PT = 10.0
NODE_FILL_COLOR = "#e8f1fa"
NODE_BORDER_COLOR = "#2b5c8f"
NODE_BORDER_WIDTH_PT = 1.0
NODE_TEXT_COLOR = "#111111"
EDGE_COLOR = "#333333"
EDGE_WIDTH_PT = 1.0
TORUS_NODE_AREA_PT2 = math.pi * (NODE_DIAMETER_IN * 72.0 / 2.0) ** 2


@dataclass(frozen=True)
class GraphCase:
    case_id: str
    index: int
    pattern: str
    seed: int
    graph: Graph
    params: dict[str, Any]
    stats: dict[str, Any]


def _clean_edges(
    edges: list[tuple[int, int]] | tuple[tuple[int, int], ...],
) -> tuple[Edge, ...]:
    seen: set[tuple[int, int]] = set()
    cleaned: list[Edge] = []
    for u, v in edges:
        if u == v or (u, v) in seen:
            continue
        seen.add((u, v))
        cleaned.append((u, v))
    return tuple(cleaned)


def _relabel_deterministically(
    n: int, edges: list[tuple[int, int]], rng: Random
) -> tuple[tuple[int, ...], tuple[Edge, ...]]:
    labels = list(range(n))
    rng.shuffle(labels)
    relabeled = [(labels[u], labels[v]) for u, v in edges]
    rng.shuffle(relabeled)
    return tuple(range(n)), _clean_edges(relabeled)


def _generate_scc_chain(
    n: int, seed: int, *, max_edge_ratio: float = 3.0
) -> tuple[tuple[int, ...], tuple[Edge, ...], dict[str, Any]]:
    rng = Random(seed)
    max_blocks = max(2, min(5, n // 2))
    block_count = rng.randint(2, max_blocks)
    nodes = list(range(n))
    blocks: list[list[int]] = [
        nodes[i * n // block_count : (i + 1) * n // block_count]
        for i in range(block_count)
    ]
    blocks = [b for b in blocks if b]
    if len(blocks[-1]) == 1 and len(blocks) >= 2:
        blocks[-2].extend(blocks.pop())

    block_index = {u: idx for idx, block in enumerate(blocks) for u in block}
    edges: list[tuple[int, int]] = []
    for block in blocks:
        for idx, u in enumerate(block):
            edges.append((u, block[(idx + 1) % len(block)]))
    for left, right in itertools.pairwise(blocks):
        edges.append((rng.choice(left), rng.choice(right)))

    target_edges = min(int(n * max_edge_ratio), round(n * rng.uniform(1.5, 2.4)))
    present = set(edges)
    candidates = [
        (u, v)
        for u in nodes
        for v in nodes
        if u != v and (u, v) not in present and block_index[u] <= block_index[v]
    ]
    extra = max(0, min(len(candidates), target_edges - len(edges)))
    edges.extend(rng.sample(candidates, extra))
    clean_nodes, clean_edges = _relabel_deterministically(n, edges, rng)
    return (
        clean_nodes,
        clean_edges,
        {"block_count": len(blocks), "target_edges": target_edges},
    )


def _generate_planted_cycle(
    n: int, seed: int, *, max_edge_ratio: float = 3.0
) -> tuple[tuple[int, ...], tuple[Edge, ...], dict[str, Any]]:
    rng = Random(seed)
    cycle_fraction = rng.choice((0.5, 0.75, 1.0))
    cycle_len = max(3, round(n * cycle_fraction))
    nodes = list(range(n))
    cycle_nodes = nodes[:cycle_len]
    edges: list[tuple[int, int]] = [
        (u, cycle_nodes[(idx + 1) % cycle_len]) for idx, u in enumerate(cycle_nodes)
    ]
    for v in nodes[cycle_len:]:
        u = rng.randrange(v)
        edges.append((u, v) if rng.randrange(2) else (v, u))

    target_edges = min(int(n * max_edge_ratio), round(n * rng.uniform(1.5, 2.4)))
    present = set(edges)
    candidates = [
        (u, v) for u in nodes for v in nodes if u != v and (u, v) not in present
    ]
    extra = max(0, min(len(candidates), target_edges - len(edges)))
    edges.extend(rng.sample(candidates, extra))
    clean_nodes, clean_edges = _relabel_deterministically(n, edges, rng)
    return (
        clean_nodes,
        clean_edges,
        {"cycle_fraction": cycle_fraction, "cycle_len": cycle_len},
    )


def _generate_feedback_layered(
    n: int, seed: int, *, max_edge_ratio: float = 3.0
) -> tuple[tuple[int, ...], tuple[Edge, ...], dict[str, Any]]:
    rng = Random(seed)
    num_layers = rng.randint(4, min(7, max(4, n)))
    nodes = list(range(n))
    layers: list[list[int]] = [
        nodes[i * n // num_layers : (i + 1) * n // num_layers]
        for i in range(num_layers)
    ]
    layers = [layer for layer in layers if layer]
    node_layer = {u: idx for idx, layer in enumerate(layers) for u in layer}

    edges: list[tuple[int, int]] = []
    # Build a weakly connected forward skeleton across layers.
    for idx in range(len(layers) - 1):
        left = layers[idx]
        right = layers[idx + 1]
        for u in left:
            edges.append((u, rng.choice(right)))
        for v in right:
            edges.append((rng.choice(left), v))

    present = set(edges)
    forward_candidates = [
        (u, v)
        for u in nodes
        for v in nodes
        if u != v and (u, v) not in present and node_layer[u] < node_layer[v]
    ]
    backward_candidates = [
        (u, v)
        for u in nodes
        for v in nodes
        if u != v and (u, v) not in present and node_layer[u] > node_layer[v]
    ]
    target_total = min(int(n * max_edge_ratio), round(n * rng.uniform(1.6, 2.5)))
    feedback_ratio = rng.uniform(0.15, 0.35)
    num_feedback = max(1, round(target_total * feedback_ratio))
    num_feedback = min(num_feedback, len(backward_candidates))
    num_forward = max(
        0, min(len(forward_candidates), target_total - len(present) - num_feedback)
    )
    edges.extend(rng.sample(forward_candidates, num_forward))
    edges.extend(rng.sample(backward_candidates, num_feedback))
    clean_nodes, clean_edges = _relabel_deterministically(n, edges, rng)
    return (
        clean_nodes,
        clean_edges,
        {
            "layers": len(layers),
            "feedback_edges": num_feedback,
        },
    )


def _compute_stats(nodes: tuple[int, ...], edges: tuple[Edge, ...]) -> dict[str, Any]:
    dg = nx.DiGraph()
    dg.add_nodes_from(nodes)
    dg.add_edges_from(edges)
    sccs = list(nx.strongly_connected_components(dg))
    n = len(nodes)
    largest_scc = max((len(c) for c in sccs), default=0)
    cyclic_nodes = sum(len(c) for c in sccs if len(c) > 1)
    reciprocal = sum(1 for u, v in edges if dg.has_edge(v, u)) // 2
    return {
        "nodes": n,
        "edges": len(edges),
        "scc_count": len(sccs),
        "largest_scc": largest_scc,
        "cyclic_node_fraction": round(cyclic_nodes / n, 3) if n else 0.0,
        "reciprocal_pairs": reciprocal,
    }


def _clamp_even_neighbors(n: int, k: int) -> int:
    capped = min(k, n - 1)
    if capped % 2 == 1:
        capped -= 1
    return max(2, capped)


def _generate_one(
    pattern: str, n: int, seed: int, *, max_edge_ratio: float = 3.0
) -> tuple[Graph, dict[str, Any]]:
    rng = Random(seed)
    if pattern == "random":
        target_extra_ratio = rng.uniform(0.4, min(1.5, max(0.4, max_edge_ratio - 1.0)))
        edge_prob = round(min(0.25, target_extra_ratio / max(1, n - 1)), 4)
        nodes, edges, used_seed = generate_graph(
            "random", n, edge_prob=edge_prob, seed=seed
        )
        params: dict[str, Any] = {"edge_prob": edge_prob, "used_seed": used_seed}
        return Graph(tuple(nodes), _clean_edges(edges)), params

    if pattern == "cyclic":
        num_cycles = rng.choice((2, 3, 4))
        target_extra_ratio = rng.uniform(0.2, min(1.0, max(0.2, max_edge_ratio - 1.3)))
        edge_prob = round(min(0.2, target_extra_ratio / max(1, n - 1)), 4)
        nodes, edges, used_seed = generate_graph(
            "cyclic", n, num_cycles=num_cycles, edge_prob=edge_prob, seed=seed
        )
        params = {
            "num_cycles": num_cycles,
            "edge_prob": edge_prob,
            "used_seed": used_seed,
        }
        return Graph(tuple(nodes), _clean_edges(edges)), params

    if pattern == "mixed":
        cycle_prob = rng.choice((0.35, 0.55, 0.75))
        target_extra_ratio = rng.uniform(0.2, min(1.0, max(0.2, max_edge_ratio - 1.3)))
        edge_prob = round(min(0.2, target_extra_ratio / max(1, n - 1)), 4)
        nodes, edges, used_seed = generate_graph(
            "mixed", n, edge_prob=edge_prob, cycle_prob=cycle_prob, seed=seed
        )
        params = {
            "cycle_prob": cycle_prob,
            "edge_prob": edge_prob,
            "used_seed": used_seed,
        }
        return Graph(tuple(nodes), _clean_edges(edges)), params

    if pattern == "watts_strogatz":
        max_k = max(2, int(2 * max_edge_ratio))
        if max_k % 2 == 1:
            max_k -= 1
        k_choices = (
            tuple(cand for cand in (4, 6) if cand <= max_k) or (2,)
            if n <= 20
            else (min(4, max_k),)
        )
        k = _clamp_even_neighbors(n, rng.choice(k_choices))
        p = rng.choice((0.25, 0.4, 0.55, 0.7, 0.85))
        nodes, edges, used_seed = generate_graph(
            "watts_strogatz", n, k=k, p=p, ensure_connected=True, tries=100, seed=seed
        )
        params = {"k": k, "p": p, "used_seed": used_seed}
        return Graph(tuple(nodes), _clean_edges(edges)), params

    if pattern == "ws_random":
        max_k = max(2, int(2 * max_edge_ratio))
        if max_k % 2 == 1:
            max_k -= 1
        k_choices = (
            tuple(cand for cand in (4, 6) if cand <= max_k) or (2,)
            if n <= 20
            else (min(4, max_k),)
        )
        k = _clamp_even_neighbors(n, rng.choice(k_choices))
        p = rng.choice((0.25, 0.4, 0.55, 0.7, 0.85))
        nodes, edges = generate_watts_strogatz_digraph(
            n, seed, neighbor_count=k, rewiring_probability=p
        )
        params = {"neighbor_count": k, "rewiring_probability": p}
        return Graph(tuple(nodes), _clean_edges(edges)), params

    if pattern == "scc_chain":
        nodes, edges, params = _generate_scc_chain(
            n, seed, max_edge_ratio=max_edge_ratio
        )
        return Graph(nodes, edges), params

    if pattern == "planted_cycle":
        nodes, edges, params = _generate_planted_cycle(
            n, seed, max_edge_ratio=max_edge_ratio
        )
        return Graph(nodes, edges), params

    if pattern == "feedback_layered":
        nodes, edges, params = _generate_feedback_layered(
            n, seed, max_edge_ratio=max_edge_ratio
        )
        return Graph(nodes, edges), params

    raise ValueError(f"unknown pattern: {pattern!r}")


def _is_non_dag(graph: Graph) -> bool:
    dg = nx.DiGraph()
    dg.add_nodes_from(graph.nodes)
    dg.add_edges_from(graph.edges)
    return not nx.is_directed_acyclic_graph(dg)


def generate_cases(
    *,
    count: int = 100,
    min_nodes: int = 12,
    max_nodes: int = 35,
    max_edge_ratio: float = 3.0,
    seed: int | None = None,
    patterns: tuple[str, ...] = PATTERNS,
    verbose: bool = False,
) -> list[GraphCase]:
    if count <= 0:
        raise ValueError("count must be positive")
    if min_nodes < 3:
        raise ValueError("min_nodes must be at least 3 to form non-DAG graphs")
    if max_nodes < min_nodes:
        raise ValueError("max_nodes must be >= min_nodes")
    if max_edge_ratio < 1.0:
        raise ValueError("max_edge_ratio must be >= 1.0")
    if not patterns:
        raise ValueError("patterns must not be empty")
    for pattern in patterns:
        if pattern not in PATTERNS:
            raise ValueError(f"unknown pattern {pattern!r}; choose from {PATTERNS}")

    started = perf_counter()
    resolved_seed = resolve_seed(seed)
    rng = Random(resolved_seed)
    cases: list[GraphCase] = []
    for idx in range(count):
        pattern = patterns[idx % len(patterns)]
        n = rng.randint(min_nodes, max_nodes)
        base_seed = rng.randint(0, 2**31 - 1)
        chosen_graph: Graph | None = None
        chosen_params: dict[str, Any] = {}
        chosen_seed = base_seed
        max_edges = int(n * max_edge_ratio)
        for attempt in range(200):
            candidate_seed = base_seed + attempt
            candidate_graph, params = _generate_one(
                pattern, n, candidate_seed, max_edge_ratio=max_edge_ratio
            )
            if _is_non_dag(candidate_graph) and len(candidate_graph.edges) <= max_edges:
                chosen_graph = candidate_graph
                chosen_params = params
                chosen_seed = candidate_seed
                break
        if chosen_graph is None:
            raise RuntimeError(
                f"failed to generate a non-DAG graph for pattern={pattern!r}, n={n}, seed={base_seed}"
            )
        case_id = f"{idx + 1:03d}_{pattern}_n{n}_s{chosen_seed}"
        stats = _compute_stats(
            tuple(int(v) for v in chosen_graph.nodes), chosen_graph.edges
        )
        cases.append(
            GraphCase(
                case_id=case_id,
                index=idx + 1,
                pattern=pattern,
                seed=chosen_seed,
                graph=chosen_graph,
                params=chosen_params,
                stats=stats,
            )
        )
        if verbose and ((idx + 1) % 20 == 0 or idx + 1 == count):
            print(
                f"  generated {idx + 1}/{count} graphs ({perf_counter() - started:.2f}s)",
                flush=True,
            )

    if verbose:
        vs = [c.stats["nodes"] for c in cases]
        es = [c.stats["edges"] for c in cases]
        ratios = [e / v for v, e in zip(vs, es, strict=True)]
        pat_counts = Counter(c.pattern for c in cases)
        pat_summary = ", ".join(f"{k}:{pat_counts[k]}" for k in sorted(pat_counts))
        print(
            f"  graph generation complete in {perf_counter() - started:.2f}s | "
            f"V={min(vs)}..{max(vs)} E={min(es)}..{max(es)} "
            f"|E|/|V|={min(ratios):.2f}..{max(ratios):.2f} | {pat_summary}",
            flush=True,
        )
    return cases


def _build_dot_source(graph: Graph, reversed_edges: set[Edge] | None = None) -> str:
    ids = {node: f"n{index}" for index, node in enumerate(graph.nodes)}
    rev = reversed_edges or set()
    lines = [
        "digraph {",
        (
            "  graph [rankdir=LR, splines=polyline, bgcolor=transparent, "
            f"pad=0.1, margin=0, ranksep={RANK_SEP_IN:.2f}, nodesep={NODE_SEP_IN:.2f}];"
        ),
        (
            f"  node [shape=circle, fixedsize=true, width={NODE_DIAMETER_IN:.2f}, "
            f'height={NODE_DIAMETER_IN:.2f}, fontname="DejaVu Sans", '
            f'fontsize={NODE_FONT_SIZE_PT:.0f}, fontcolor="{NODE_TEXT_COLOR}", '
            f"penwidth={NODE_BORDER_WIDTH_PT:.1f}, style=filled, "
            f'fillcolor="{NODE_FILL_COLOR}", color="{NODE_BORDER_COLOR}"];'
        ),
        f'  edge [color="{EDGE_COLOR}", penwidth={EDGE_WIDTH_PT:.1f}, arrowsize=0.75];',
    ]
    for node in graph.nodes:
        lines.append(f'  {ids[node]} [label="{node}"];')
    for u, v in graph.edges:
        if (u, v) in rev:
            lines.append(f'  {ids[u]} -> {ids[v]} [color="#d62728", style=dashed];')
        else:
            lines.append(f"  {ids[u]} -> {ids[v]};")
    lines.append("}")
    return "\n".join(lines) + "\n"


def _parse_dot_json(
    graph: Graph, parsed: dict[str, Any]
) -> tuple[
    dict[int | str, tuple[float, float]],
    list[Any],
    int,
    int,
    tuple[float, float, float, float],
    set[Edge],
]:
    ids = {node: f"n{index}" for index, node in enumerate(graph.nodes)}
    labels = {label: node for node, label in ids.items()}
    nodes_by_gvid: dict[int, tuple[int | str, tuple[float, float]]] = {}
    for obj in parsed.get("objects", []):
        px, py = obj["pos"].split(",")[:2]
        nodes_by_gvid[obj["_gvid"]] = (labels[obj["name"]], (float(px), float(py)))
    node_positions: dict[int | str, tuple[float, float]] = {
        label: pos for label, pos in nodes_by_gvid.values()
    }
    routes = []
    reverse = 0
    same_rank = 0
    reversed_edge_set: set[Edge] = set()
    for edge in parsed.get("edges", []):
        u, start = nodes_by_gvid[edge["tail"]]
        v, end = nodes_by_gvid[edge["head"]]
        if end[0] < start[0]:
            reverse += 1
            reversed_edge_set.add((u, v))
        elif end[0] == start[0]:
            same_rank += 1
        commands = [
            op for op in edge.get("_draw_", []) if op.get("op") in ("b", "B", "L")
        ]
        if not commands:
            raise ValueError("missing Graphviz centerline")
        points = [start]
        corners = [start]
        for command in commands:
            control = [tuple(point) for point in command["points"]]
            if command["op"] == "L":
                points.extend(control)
                corners.extend(control)
                continue
            points.append(control[0])
            corners.extend(control[::3])
            for i in range(0, len(control) - 1, 3):
                a, b, c, d = control[i : i + 4]
                for step in range(1, 17):
                    t = step / 16
                    s = 1 - t
                    points.append(
                        tuple(
                            s**3 * w + 3 * s * s * t * x + 3 * s * t * t * y + t**3 * z
                            for w, x, y, z in zip(a, b, c, d, strict=True)
                        )
                    )
        points.append(end)
        corners.append(end)
        routes.append(planar_route((u, v), points, corners))

    bb_parts = [float(v) for v in parsed.get("bb", "0,0,1,1").split(",")]
    bb = (bb_parts[0], bb_parts[1], bb_parts[2], bb_parts[3])
    return node_positions, routes, reverse, same_rank, bb, reversed_edge_set


def _load_label_font(font_px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(findfont("DejaVu Sans"), font_px)
    except OSError:
        return ImageFont.load_default()


def _composite_dot_layer_lines(
    png_bytes: bytes,
    node_positions: dict[int | str, tuple[float, float]],
    bb: tuple[float, float, float, float],
    dpi: int,
    png_path: Path,
) -> None:
    with Image.open(BytesIO(png_bytes)) as fg_raw:
        fg = fg_raw.convert("RGBA")
    width, fg_height = fg.size
    label_margin = max(20, round(18 * dpi / 72))
    total_height = fg_height + label_margin
    bg = Image.new("RGBA", (width, total_height), (255, 255, 255, 255))
    draw = ImageDraw.Draw(bg)
    x0 = bb[0]
    pad_pt = 0.1 * 72.0
    rank_xs = sorted({round(pos[0], 1) for pos in node_positions.values()})
    dash = max(2, round(2 * dpi / 72))
    gap = max(3, round(3 * dpi / 72))
    line_w = max(1, round(0.8 * dpi / 72))
    line_color = (199, 199, 199, 255)
    font = _load_label_font(max(10, round(8 * dpi / 72)))
    label_y = fg_height + round(label_margin * 0.45)

    for layer_idx, x in enumerate(rank_xs):
        x_px = round((x - x0 + pad_pt) * dpi / 72.0)
        if 0 <= x_px < width:
            y = 0
            while y < fg_height:
                y_end = min(fg_height - 1, y + dash)
                draw.line([(x_px, y), (x_px, y_end)], fill=line_color, width=line_w)
                y += dash + gap
            draw.text(
                (x_px, label_y),
                f"L{layer_idx}",
                fill=(51, 51, 51, 255),
                font=font,
                anchor="mm",
            )
    bg.alpha_composite(fg, dest=(0, 0))
    bg.convert("RGB").save(png_path)


def run_dot_layout(
    graph: Graph,
    png_path: Path,
    rel_image: str,
    *,
    dot_executable: str,
    timeout: float,
    dpi: int,
) -> dict[str, Any]:
    png_path.parent.mkdir(parents=True, exist_ok=True)
    plain_source = _build_dot_source(graph)
    started = perf_counter()
    try:
        json_proc = subprocess.run(
            [dot_executable, "-Kdot", "-Gsplines=polyline", "-Grankdir=LR", "-Tjson"],
            input=plain_source,
            encoding="utf-8",
            capture_output=True,
            timeout=timeout,
            check=True,
        )
        parsed = json.loads(json_proc.stdout)
        node_positions, routes, reverse, same_rank, bb, reversed_edge_set = (
            _parse_dot_json(graph, parsed)
        )
        styled_source = _build_dot_source(graph, reversed_edges=reversed_edge_set)
        png_proc = subprocess.run(
            [dot_executable, "-Kdot", "-Tpng", f"-Gdpi={dpi}"],
            input=styled_source.encode("utf-8"),
            capture_output=True,
            timeout=timeout,
            check=True,
        )
        elapsed = perf_counter() - started
        geom = completed_metrics(routes)
        _composite_dot_layer_lines(png_proc.stdout, node_positions, bb, dpi, png_path)
    except Exception as exc:  # noqa: BLE001
        return {
            "status": "error",
            "image": None,
            "seconds": round(perf_counter() - started, 4),
            "metrics": {},
            "error": str(exc),
        }

    layers = len({round(pos[0], 1) for pos in node_positions.values()})
    raw_pt = float(geom["total_edge_length"])
    total_length_in = raw_pt / 72.0
    width_in = max(0.0, (bb[2] - bb[0]) / 72.0)
    height_in = max(0.0, (bb[3] - bb[1]) / 72.0)
    length_ratio = geom.get("length_per_frame_diagonal")
    return {
        "status": "ok",
        "image": rel_image,
        "seconds": round(elapsed, 4),
        "metrics": {
            "layers": layers,
            "width": round(width_in, 2),
            "height": round(height_in, 2),
            "crossings": int(geom["geometric_crossings"]),
            "total_edge_length": round(total_length_in, 2),
            "total_edge_length_unit": "in",
            "total_edge_length_raw_pt": round(raw_pt, 2),
            "length_per_frame_diagonal": (
                round(float(length_ratio), 2) if length_ratio is not None else None
            ),
            "reverse_direction_edges": reverse,
            "bends": int(geom["bends"]),
            "same_rank_edges": same_rank,
        },
        "error": None,
    }


def run_radial_layout(
    graph: Graph,
    png_path: Path,
    rel_image: str,
    *,
    dpi: int = 150,
) -> dict[str, Any]:
    png_path.parent.mkdir(parents=True, exist_ok=True)
    started = perf_counter()
    try:
        acyclic = remove_cycles(graph.nodes, graph.edges)
        layout_edges = tuple(dict.fromkeys(acyclic.edges))
        ranks = assign_layers(acyclic.nodes, layout_edges)
        proper = insert_dummy_nodes(acyclic.nodes, layout_edges, ranks)
        embedding = reduce_crossings(proper.layers, proper.edges)
        positions = assign_coordinates(embedding)
        elapsed = perf_counter() - started

        sampling_steps = _sampling_steps(positions.polar, positions.winding)
        centerlines = {
            edge: planar_route(
                edge,
                _sample_chain(
                    chain, positions.polar, positions.winding, sampling_steps
                ),
            )
            for edge, chain in proper.chains.items()
        }
        multiplicities: Counter[Edge] = Counter()
        routes = []
        for edge in graph.edges:
            reverse = edge in acyclic.reversed_edges
            layout_edge: Edge = (edge[1], edge[0]) if reverse else edge
            multiplicities[layout_edge] += 1
            points = centerlines[layout_edge].points
            routes.append(planar_route(edge, points[::-1] if reverse else points))
        comp = completed_metrics(routes, bends=False, geometry=False)
        rad_geom = radial_drawing_metrics(
            centerlines, multiplicities, proper.chains, positions
        )

        figure = create_radial_figure(
            acyclic.nodes,
            graph.edges,
            positions.cartesian,
            positions.polar,
            positions.radii,
            proper.chains,
            positions.winding,
            acyclic.reversed_edges,
        )
        try:
            ax = figure.axes[0]
            x0, x1 = ax.get_xlim()
            inches_per_unit = figure.get_figwidth() / max(1e-9, x1 - x0)
            total_length_in = float(comp["total_edge_length"]) * inches_per_unit
            outer_diam = 2.0 * max(positions.radii.values(), default=0.0)
            width_in = (
                max(outer_diam, float(comp["centerline_bbox_width"])) * inches_per_unit
            )
            height_in = (
                max(outer_diam, float(comp["centerline_bbox_height"])) * inches_per_unit
            )
            figure.savefig(
                png_path,
                dpi=dpi,
                bbox_inches="tight",
                facecolor="white",
            )
        finally:
            plt.close(figure)
    except Exception as exc:  # noqa: BLE001
        return {
            "status": "error",
            "image": None,
            "seconds": round(perf_counter() - started, 4),
            "metrics": {},
            "error": str(exc),
        }

    length_ratio = comp.get("length_per_frame_diagonal")
    return {
        "status": "ok",
        "image": rel_image,
        "seconds": round(elapsed, 4),
        "metrics": {
            "layers": len(proper.layers),
            "width": round(width_in, 2),
            "height": round(height_in, 2),
            "crossings": int(rad_geom["geometric_crossings"]),
            "total_edge_length": round(total_length_in, 2),
            "total_edge_length_unit": "in",
            "length_per_frame_diagonal": (
                round(float(length_ratio), 2) if length_ratio is not None else None
            ),
            "reverse_direction_edges": len(acyclic.reversed_edges),
            "bends": int(rad_geom["bends"]),
            "dummy_nodes": len(proper.dummy_nodes),
            "combinatorial_crossings": embedding.crossings,
        },
        "error": None,
    }


def run_torus_layout(
    graph: Graph,
    png_path: Path,
    rel_image: str,
    *,
    dpi: int,
    local_license: bool,
) -> dict[str, Any]:
    png_path.parent.mkdir(parents=True, exist_ok=True)
    started = perf_counter()
    try:
        with use_local_license(local_license):
            result = run_pipeline(graph)
        elapsed = perf_counter() - started
        if result is None:
            return {
                "status": "no_solution",
                "image": None,
                "seconds": round(elapsed, 4),
                "metrics": {},
                "error": "layer assignment returned no solution",
            }
        paths, _ = subdivision_metrics(graph, result.subdivided)
        routes, bounds = torus_routes(
            paths, result.subdivided, result.crossing, result.coordinates
        )
        geom = completed_metrics(routes, bounds)
        reverse_edges = sum(
            any(b[0] < a[0] for a, b in itertools.pairwise(route.points))
            for route in routes
        )
        crossings_comb = count_crossings(result.subdivided, result.crossing)

        num_layers = len(result.subdivided.layers)
        y_span = result.coordinates.period
        draw_layout(
            result.subdivided,
            result.crossing,
            result.coordinates,
            options=DrawingOptions(dpi=dpi),
            save_path=png_path,
            show=False,
        )
    except Exception as exc:  # noqa: BLE001
        return {
            "status": "error",
            "image": None,
            "seconds": round(perf_counter() - started, 4),
            "metrics": {},
            "error": str(exc),
        }

    width_in = num_layers * LAYER_STEP_IN
    height_in = y_span * NODE_STEP_IN
    total_length_in = sum(
        math.hypot((b[0] - a[0]) * LAYER_STEP_IN, (b[1] - a[1]) * NODE_STEP_IN)
        for route in routes
        for a, b in itertools.pairwise(route.points)
    )
    frame_diag_in = math.hypot(width_in, height_in)
    length_ratio = (total_length_in / frame_diag_in) if frame_diag_in > 0 else None
    return {
        "status": "ok",
        "image": rel_image,
        "seconds": round(elapsed, 4),
        "metrics": {
            "layers": result.search.layer_count,
            "width": round(width_in, 2),
            "height": round(height_in, 2),
            "crossings": int(geom["geometric_crossings"]),
            "total_edge_length": round(total_length_in, 2),
            "total_edge_length_unit": "in",
            "length_per_frame_diagonal": (
                round(length_ratio, 2) if length_ratio is not None else None
            ),
            "reverse_direction_edges": reverse_edges,
            "bends": int(geom["bends"]),
            "torus_edges": result.search.torus_count,
            "dummy_nodes": len(result.subdivided.dummy_nodes),
            "combinatorial_crossings": crossings_comb,
            "seam_method_used": result.seam_method_used,
        },
        "error": None,
    }


_LOWER_IS_BETTER_KEYS: tuple[str, ...] = (
    "layers",
    "height",
    "crossings",
    "total_edge_length",
    "width",
    "reverse_direction_edges",
    "bends",
    "seconds",
)


def _best_metrics_by_method(results: dict[str, Any]) -> dict[str, set[str]]:
    best: dict[str, set[str]] = {method: set() for method in METHODS}
    for key in _LOWER_IS_BETTER_KEYS:
        values: list[tuple[str, float]] = []
        for method in METHODS:
            entry = results.get(method) or {}
            if entry.get("status") != "ok":
                continue
            raw_val = (
                entry.get("seconds")
                if key == "seconds"
                else (entry.get("metrics") or {}).get(key)
            )
            if isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool):
                values.append((method, float(raw_val)))
        if len(values) < 2:
            continue
        min_val = min(val for _, val in values)
        for method, val in values:
            if abs(val - min_val) <= 1e-9:
                best[method].add(key)
    return best


def _format_metric_cell(
    label: str,
    value: str,
    sub: str | None = None,
    *,
    is_best: bool = False,
) -> str:
    sub_html = f'<span class="metric-sub">{html.escape(sub)}</span>' if sub else ""
    cls = "metric-cell metric-best" if is_best else "metric-cell"
    return (
        f'<div class="{cls}">'
        f'<span class="metric-label">{html.escape(label)}</span>'
        f'<span class="metric-val">{html.escape(value)}{sub_html}</span>'
        "</div>"
    )


def _format_metrics_grid(
    entry: dict[str, Any], best_keys: set[str] | None = None
) -> str:
    status = entry.get("status", "error")
    if status != "ok":
        return f'<div class="metrics-status">{html.escape(str(status))}</div>'
    seconds = entry.get("seconds")
    metrics = entry.get("metrics") or {}
    best = best_keys or set()

    def fmt_int(key: str) -> str:
        val = metrics.get(key)
        return str(val) if val is not None else "—"

    def fmt_in(key: str) -> str:
        val = metrics.get(key)
        return f"{val:.1f} in" if isinstance(val, (int, float)) else "—"

    total_len = metrics.get("total_edge_length")
    len_str = f"{total_len:.1f} in" if isinstance(total_len, (int, float)) else "—"
    diag_ratio = metrics.get("length_per_frame_diagonal")
    diag_sub = (
        f" (比 {diag_ratio:.2f})" if isinstance(diag_ratio, (int, float)) else None
    )
    sec_str = f"{seconds:.3f}s" if isinstance(seconds, (int, float)) else "—"

    cells = [
        _format_metric_cell("階層数", fmt_int("layers"), is_best="layers" in best),
        _format_metric_cell("高さ", fmt_in("height"), is_best="height" in best),
        _format_metric_cell(
            "交差数", fmt_int("crossings"), is_best="crossings" in best
        ),
        _format_metric_cell(
            "総エッジ長", len_str, diag_sub, is_best="total_edge_length" in best
        ),
        _format_metric_cell("幅", fmt_in("width"), is_best="width" in best),
        _format_metric_cell(
            "逆向き辺",
            fmt_int("reverse_direction_edges"),
            is_best="reverse_direction_edges" in best,
        ),
        _format_metric_cell("折れ数", fmt_int("bends"), is_best="bends" in best),
        _format_metric_cell("実行時間", sec_str, is_best="seconds" in best),
    ]
    return f'<div class="metrics-grid">{"".join(cells)}</div>'


def build_html(manifest: dict[str, Any]) -> str:
    cases = manifest.get("cases", [])
    meta = manifest.get("meta", {})
    pattern_counts = Counter(c["pattern"] for c in cases)
    method_ok = {
        m: sum(
            1
            for c in cases
            if (c.get("results", {}).get(m, {}) or {}).get("status") == "ok"
        )
        for m in METHODS
    }

    pattern_options = [f'<option value="all">All patterns ({len(cases)})</option>']
    for pat in sorted(pattern_counts):
        pattern_options.append(
            f'<option value="{html.escape(pat)}">{html.escape(pat)} ({pattern_counts[pat]})</option>'
        )

    cards_html: list[str] = []
    case_specs: dict[str, dict[str, Any]] = {}
    max_edge_ratio = float(meta.get("max_edge_ratio", 3.0))
    for case in cases:
        results = case.get("results", {})
        stats = case.get("stats", {})
        all_ok = all((results.get(m, {}) or {}).get("status") == "ok" for m in METHODS)
        torus_res = results.get("torus") or {}
        torus_metrics = torus_res.get("metrics") or {}
        dot_metrics = (results.get("dot") or {}).get("metrics") or {}
        radial_metrics = (results.get("radial") or {}).get("metrics") or {}

        def _data_num(val: Any) -> str:
            return str(val) if isinstance(val, (int, float)) else ""

        torus_layers = _data_num(torus_metrics.get("layers"))
        torus_height = _data_num(torus_metrics.get("height"))
        torus_cr = _data_num(torus_metrics.get("crossings"))
        torus_len = _data_num(torus_metrics.get("total_edge_length"))
        torus_sec = _data_num(torus_res.get("seconds"))
        dot_cr = _data_num(dot_metrics.get("crossings"))
        dot_height = _data_num(dot_metrics.get("height"))
        radial_cr = _data_num(radial_metrics.get("crossings"))
        radial_height = _data_num(radial_metrics.get("height"))

        case_specs[case["id"]] = {
            "id": case["id"],
            "pattern": case["pattern"],
            "nodes": stats.get("nodes"),
            "seed": case.get("seed"),
            "max_edge_ratio": max_edge_ratio,
            "params": case.get("params") or {},
            "stats": stats,
        }

        cols_html: list[str] = []
        method_labels = {
            "dot": "Graphviz dot",
            "radial": "Radial",
            "torus": "Proposed (Torus)",
        }
        best_by_method = _best_metrics_by_method(results)
        for method in METHODS:
            res = results.get(method) or {}
            status = res.get("status", "pending")
            img_rel = res.get("image")
            err = res.get("error")
            metrics_html = _format_metrics_grid(res, best_by_method.get(method))
            if status == "ok" and img_rel:
                body = (
                    f'<img src="{html.escape(img_rel)}" alt="{html.escape(case["id"])} {method}" '
                    f'loading="lazy" class="thumb" '
                    f'data-case="{html.escape(case["id"])}" data-method="{method}" '
                    f'data-label="{html.escape(method_labels[method])}">'
                )
            else:
                msg = html.escape(err or status)
                body = f'<div class="error-box">{msg}</div>'
            cols_html.append(
                f'<div class="method-col" data-method="{method}">'
                f'<div class="method-head">'
                f'<span class="method-name">{html.escape(method_labels[method])}</span>'
                f"</div>"
                f"{metrics_html}"
                f'<div class="img-wrap">{body}</div>'
                f"</div>"
            )

        params_dict = case.get("params") or {}
        params_html = "".join(
            f'<span class="param-pill">{html.escape(f"{k}={v}")}</span>'
            for k, v in params_dict.items()
            if k != "used_seed"
        )

        cards_html.append(
            f'<section class="case-card" '
            f'data-id="{html.escape(case["id"])}" '
            f'data-pattern="{html.escape(case["pattern"])}" '
            f'data-status="{"ok" if all_ok else "error"}" '
            f'data-index="{case["index"]}" '
            f'data-nodes="{stats.get("nodes", 0)}" '
            f'data-edges="{stats.get("edges", 0)}" '
            f'data-torus-layers="{torus_layers}" '
            f'data-torus-height="{torus_height}" '
            f'data-torus-crossings="{torus_cr}" '
            f'data-torus-length="{torus_len}" '
            f'data-torus-seconds="{torus_sec}" '
            f'data-dot-crossings="{dot_cr}" '
            f'data-dot-height="{dot_height}" '
            f'data-radial-crossings="{radial_cr}" '
            f'data-radial-height="{radial_height}">'
            f'<header class="case-head">'
            f'<div class="case-title">#{case["index"]:03d} <code>{html.escape(case["id"])}</code></div>'
            f'<div class="case-meta">'
            f'<span class="pill">{html.escape(case["pattern"])}</span>'
            f"<span>V={stats.get('nodes', '?')}</span>"
            f"<span>E={stats.get('edges', '?')}</span>"
            f"<span>SCC={stats.get('scc_count', '?')} (max={stats.get('largest_scc', '?')})</span>"
            f"<span>cyc={stats.get('cyclic_node_fraction', '?')}</span>"
            f"<span>seed={case.get('seed', '?')}</span>"
            f"{params_html}"
            f'<button type="button" class="save-btn" data-case-id="{html.escape(case["id"])}">☆ 保存</button>'
            f"</div>"
            f"</header>"
            f'<div class="grid-3">{"".join(cols_html)}</div>'
            f"</section>"
        )

    case_specs_json = json.dumps(case_specs, ensure_ascii=False).replace("</", "<\\/")

    summary_line = (
        f"Graphs: {len(cases)} | "
        f"Nodes: {meta.get('min_nodes', '?')}–{meta.get('max_nodes', '?')} | "
        f"Seed: {meta.get('seed', '?')} | "
        f"dot ok: {method_ok['dot']}/{len(cases)} | "
        f"radial ok: {method_ok['radial']}/{len(cases)} | "
        f"torus ok: {method_ok['torus']}/{len(cases)} | "
        f"Updated: {html.escape(str(meta.get('updated_at', '')))}"
    )

    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Layout Comparison Gallery ({len(cases)} graphs)</title>
<style>
  :root {{
    --bg: #f5f7fa;
    --card: #ffffff;
    --border: #dce2ea;
    --text: #1b2430;
    --muted: #5a6778;
    --accent: #1f6feb;
    --thumb-h: 520px;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
  }}
  .topbar {{
    position: sticky;
    top: 0;
    z-index: 20;
    background: rgba(255, 255, 255, 0.96);
    backdrop-filter: blur(6px);
    border-bottom: 1px solid var(--border);
    padding: 12px 20px;
  }}
  .topbar h1 {{
    margin: 0 0 4px;
    font-size: 18px;
  }}
  .summary {{
    font-size: 12px;
    color: var(--muted);
    margin-bottom: 10px;
  }}
  .controls {{
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
    font-size: 13px;
  }}
  .controls label {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }}
  select, input[type="search"] {{
    padding: 5px 8px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: #fff;
    font-size: 13px;
  }}
  main {{
    max-width: 100%;
    margin: 10px auto;
    padding: 0 10px 32px;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }}
  .case-card {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 8px 10px;
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.04);
  }}
  .case-head {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    margin-bottom: 8px;
    padding-bottom: 6px;
    border-bottom: 1px solid #eef2f6;
  }}
  .case-title {{
    font-weight: 600;
    font-size: 14px;
  }}
  .case-meta {{
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    font-size: 12px;
    color: var(--muted);
  }}
  .pill {{
    background: #e9f1fe;
    color: #154fa3;
    padding: 1px 8px;
    border-radius: 999px;
    font-weight: 600;
  }}
  .param-pill {{
    background: #f1f5f9;
    border: 1px solid #cbd5e1;
    color: #334155;
    padding: 1px 6px;
    border-radius: 5px;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 11px;
  }}
  .btn {{
    padding: 4px 10px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: #fff;
    color: var(--text);
    font-size: 12px;
    cursor: pointer;
  }}
  .btn:hover {{
    background: #eef2f6;
  }}
  .save-btn {{
    padding: 2px 9px;
    border: 1px solid #cbd5e1;
    border-radius: 999px;
    background: #fff;
    color: #334155;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
  }}
  .save-btn.saved {{
    background: #fef3c7;
    border-color: #f59e0b;
    color: #92400e;
  }}
  .save-status {{
    font-size: 12px;
    color: var(--muted);
  }}
  .grid-3 {{
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 8px;
  }}
  @media (max-width: 960px) {{
    .grid-3 {{ grid-template-columns: 1fr; }}
  }}
  .method-col {{
    border: 1px solid #e6ebf2;
    border-radius: 8px;
    padding: 6px;
    background: #fbfcfe;
    display: flex;
    flex-direction: column;
  }}
  .method-head {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 6px;
    margin-bottom: 5px;
    font-size: 13px;
  }}
  .method-name {{
    font-weight: 600;
  }}
  .metrics-grid {{
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 4px;
    margin-bottom: 6px;
  }}
  .metric-cell {{
    background: #eef2f6;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 3px 6px;
    display: flex;
    flex-direction: column;
    min-width: 0;
  }}
  .metric-cell.metric-best {{
    background: #dcfce7;
    border-color: #86efac;
  }}
  .metric-cell.metric-best .metric-label {{
    color: #166534;
    font-weight: 600;
  }}
  .metric-cell.metric-best .metric-val {{
    color: #14532d;
  }}
  .metric-label {{
    font-size: 10px;
    color: var(--muted);
    line-height: 1.2;
  }}
  .metric-val {{
    font-size: 12px;
    font-weight: 600;
    color: #1b2430;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .metric-sub {{
    font-size: 10px;
    font-weight: 400;
    color: var(--muted);
  }}
  .metrics-status {{
    background: #fef3f2;
    color: #b42318;
    border: 1px solid #fecdca;
    border-radius: 5px;
    padding: 4px 8px;
    font-size: 12px;
    font-weight: 600;
    margin-bottom: 6px;
  }}
  .img-wrap {{
    height: var(--thumb-h);
    display: flex;
    align-items: center;
    justify-content: center;
    background: #fff;
    border-radius: 6px;
    overflow: hidden;
  }}
  .thumb {{
    width: 100%;
    height: 100%;
    object-fit: contain;
    cursor: zoom-in;
  }}
  .error-box {{
    color: #b42318;
    background: #fef3f2;
    border: 1px solid #fecdca;
    padding: 8px 10px;
    border-radius: 6px;
    font-size: 12px;
    word-break: break-word;
  }}
  .modal {{
    position: fixed;
    inset: 0;
    background: rgba(15, 23, 42, 0.85);
    display: none;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    z-index: 100;
    padding: 20px;
  }}
  .modal.open {{ display: flex; }}
  .modal-bar {{
    color: #fff;
    margin-bottom: 10px;
    font-size: 14px;
    display: flex;
    gap: 16px;
    align-items: center;
  }}
  .modal img {{
    max-width: 94vw;
    max-height: 86vh;
    background: #fff;
    border-radius: 8px;
    padding: 6px;
  }}
  .modal button {{
    background: rgba(255, 255, 255, 0.16);
    color: #fff;
    border: 1px solid rgba(255, 255, 255, 0.35);
    border-radius: 6px;
    padding: 4px 10px;
    cursor: pointer;
  }}
</style>
</head>
<body>
<header class="topbar">
  <h1>Graph Layout Side-by-Side Comparison: Graphviz dot / Radial / Proposed (Torus)</h1>
  <div class="summary">{summary_line}</div>
  <div class="controls">
    <label>Pattern
      <select id="patternFilter">{"".join(pattern_options)}</select>
    </label>
    <label>Status
      <select id="statusFilter">
        <option value="all">All</option>
        <option value="ok">All 3 succeeded</option>
        <option value="error">Any failed</option>
        <option value="saved">保存済みのみ</option>
      </select>
    </label>
    <label>Sort
      <select id="sortKey">
        <option value="index">Index</option>
        <option value="nodes">Nodes</option>
        <option value="edges">Edges</option>
        <option value="torusLayers">Torus layers</option>
        <option value="torusHeight">Torus height</option>
        <option value="torusCrossings">Torus crossings</option>
        <option value="torusLength">Torus edge length</option>
        <option value="torusSeconds">Torus runtime</option>
        <option value="dotCrossings">dot crossings</option>
        <option value="dotHeight">dot height</option>
        <option value="radialCrossings">Radial crossings</option>
      </select>
      <select id="sortOrder" aria-label="Sort direction">
        <option value="asc">昇順 ↑</option>
        <option value="desc">降順 ↓</option>
      </select>
    </label>
    <label>Search
      <input id="searchInput" type="search" placeholder="id, seed, pattern...">
    </label>
    <label>Height
      <input id="heightRange" type="range" min="240" max="960" value="520" step="20">
      <span id="heightVal">520px</span>
    </label>
    <span class="save-status">保存済み: <strong id="savedCount">0</strong></span>
    <span id="saveStatus" class="save-status"></span>
    <span id="visibleCount"></span>
  </div>
</header>
<main id="gallery">{"".join(cards_html)}</main>
<script id="caseSpecs" type="application/json">{case_specs_json}</script>
<div id="modal" class="modal" role="dialog" aria-modal="true">
  <div class="modal-bar">
    <button id="prevBtn" type="button">&larr; Prev method</button>
    <span id="modalTitle"></span>
    <button id="nextBtn" type="button">Next method &rarr;</button>
    <button id="closeBtn" type="button">Close (Esc)</button>
  </div>
  <img id="modalImg" src="" alt="">
</div>
<script>
(() => {{
  const gallery = document.getElementById("gallery");
  const cards = Array.from(gallery.querySelectorAll(".case-card"));
  const patternFilter = document.getElementById("patternFilter");
  const statusFilter = document.getElementById("statusFilter");
  const sortKey = document.getElementById("sortKey");
  const sortOrder = document.getElementById("sortOrder");
  const searchInput = document.getElementById("searchInput");
  const heightRange = document.getElementById("heightRange");
  const heightVal = document.getElementById("heightVal");
  const visibleCount = document.getElementById("visibleCount");
  const savedCount = document.getElementById("savedCount");
  const saveStatus = document.getElementById("saveStatus");
  const caseSpecs = JSON.parse(document.getElementById("caseSpecs").textContent || "{{}}");
  const isHttp = window.location.protocol === "http:" || window.location.protocol === "https:";
  const savedMap = new Map();
  let hasApi = false;

  function syncButtons() {{
    savedCount.textContent = String(savedMap.size);
    for (const btn of gallery.querySelectorAll(".save-btn")) {{
      const isSaved = savedMap.has(btn.dataset.caseId);
      btn.classList.toggle("saved", isSaved);
      btn.textContent = isSaved ? "★ 保存済み" : "☆ 保存";
    }}
  }}

  async function persistSaved() {{
    const payload = {{ saved: Array.from(savedMap.values()) }};
    if (!hasApi) {{
      saveStatus.textContent = "サーバー未接続（generate_comparison_gallery.py で起動してください）";
      return;
    }}
    try {{
      const resp = await fetch("/api/saved", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify(payload),
      }});
      if (!resp.ok) throw new Error(`HTTP ${{resp.status}}`);
      saveStatus.textContent = "saved.json 保存済み";
    }} catch (err) {{
      saveStatus.textContent = `saved.json 保存失敗 (${{err.message}})`;
    }}
  }}

  async function initSaved() {{
    if (isHttp) {{
      try {{
        const apiResp = await fetch("/api/saved", {{ cache: "no-store" }});
        if (apiResp.ok) {{
          hasApi = true;
          const data = await apiResp.json();
          for (const item of data.saved || []) {{
            if (item && item.id) savedMap.set(item.id, item);
          }}
        }}
      }} catch (_err) {{}}
    }}
    saveStatus.textContent = hasApi ? "saved.json 自動保存中" : "サーバー未接続";
    syncButtons();
    updateView();
  }}

  function readNumeric(card, key) {{
    const raw = card.dataset[key];
    if (raw === undefined || raw === "") return null;
    const num = Number(raw);
    return Number.isFinite(num) ? num : null;
  }}

  function updateView() {{
    const pat = patternFilter.value;
    const st = statusFilter.value;
    const q = searchInput.value.trim().toLowerCase();
    const key = sortKey.value;
    const dir = sortOrder.value === "asc" ? 1 : -1;

    const sorted = cards.slice().sort((a, b) => {{
      const va = readNumeric(a, key);
      const vb = readNumeric(b, key);
      if (va === null && vb === null) {{
        return Number(a.dataset.index) - Number(b.dataset.index);
      }}
      if (va === null) return 1;
      if (vb === null) return -1;
      if (va !== vb) return (va - vb) * dir;
      return Number(a.dataset.index) - Number(b.dataset.index);
    }});

    let shown = 0;
    for (const card of sorted) {{
      gallery.appendChild(card);
      const matchPat = pat === "all" || card.dataset.pattern === pat;
      const matchStatus =
        st === "all" ||
        (st === "saved" ? savedMap.has(card.dataset.id) : card.dataset.status === st);
      const matchQuery = !q || card.dataset.id.toLowerCase().includes(q) || card.textContent.toLowerCase().includes(q);
      const visible = matchPat && matchStatus && matchQuery;
      card.style.display = visible ? "" : "none";
      if (visible) shown += 1;
    }}
    visibleCount.textContent = `Showing ${{shown}} / ${{cards.length}}`;
  }}

  heightRange.addEventListener("input", () => {{
    const px = `${{heightRange.value}}px`;
    document.documentElement.style.setProperty("--thumb-h", px);
    heightVal.textContent = px;
  }});

  [patternFilter, statusFilter, sortKey, sortOrder].forEach((el) => el.addEventListener("change", updateView));
  searchInput.addEventListener("input", updateView);

  gallery.addEventListener("click", async (ev) => {{
    const saveBtn = ev.target.closest(".save-btn");
    if (saveBtn) {{
      const caseId = saveBtn.dataset.caseId;
      if (savedMap.has(caseId)) {{
        savedMap.delete(caseId);
      }} else {{
        const spec = caseSpecs[caseId];
        if (spec) {{
          savedMap.set(caseId, {{ ...spec, saved_at: new Date().toISOString() }});
        }}
      }}
      syncButtons();
      if (statusFilter.value === "saved") updateView();
      await persistSaved();
      return;
    }}
    const img = ev.target.closest(".thumb");
    if (!img) return;
    const card = img.closest(".case-card");
    const thumbs = Array.from(card.querySelectorAll(".thumb"));
    openAt(card, thumbs.indexOf(img));
  }});

  void initSaved();

  const modal = document.getElementById("modal");
  const modalImg = document.getElementById("modalImg");
  const modalTitle = document.getElementById("modalTitle");
  let activeCard = null;
  let activeIdx = 0;

  function openAt(card, idx) {{
    const thumbs = Array.from(card.querySelectorAll(".thumb"));
    if (!thumbs.length) return;
    activeCard = card;
    activeIdx = (idx + thumbs.length) % thumbs.length;
    const target = thumbs[activeIdx];
    modalImg.src = target.src;
    modalTitle.textContent = `${{card.dataset.id}} — ${{target.dataset.label}}`;
    modal.classList.add("open");
  }}

  document.getElementById("prevBtn").addEventListener("click", () => activeCard && openAt(activeCard, activeIdx - 1));
  document.getElementById("nextBtn").addEventListener("click", () => activeCard && openAt(activeCard, activeIdx + 1));
  document.getElementById("closeBtn").addEventListener("click", () => modal.classList.remove("open"));
  modal.addEventListener("click", (ev) => {{
    if (ev.target === modal) modal.classList.remove("open");
  }});
  document.addEventListener("keydown", (ev) => {{
    if (!modal.classList.contains("open")) return;
    if (ev.key === "Escape") modal.classList.remove("open");
    if (ev.key === "ArrowLeft" && activeCard) openAt(activeCard, activeIdx - 1);
    if (ev.key === "ArrowRight" && activeCard) openAt(activeCard, activeIdx + 1);
  }});
}})();
</script>
</body>
</html>
"""


def _write_outputs(output_dir: Path, manifest: dict[str, Any]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "manifest.json"
    html_path = output_dir / "index.html"
    saved_path = output_dir / "saved.json"
    if not saved_path.exists():
        saved_path.write_text('{\n  "saved": []\n}\n', encoding="utf-8")
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    html_path.write_text(build_html(manifest), encoding="utf-8")


def _has_complete_images(output_dir: Path, entry: dict[str, Any]) -> bool:
    results = entry.get("results") or {}
    for method in METHODS:
        res = results.get(method) or {}
        if res.get("status") != "ok":
            return False
        rel = res.get("image")
        if not rel or not (output_dir / rel).is_file():
            return False
    return True


def load_saved_cases(saved_path: Path) -> list[GraphCase]:
    saved_path = Path(saved_path)
    if not saved_path.is_file():
        raise FileNotFoundError(f"saved file not found: {saved_path}")
    raw = json.loads(saved_path.read_text(encoding="utf-8"))
    items = raw.get("saved", []) if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        raise TypeError(f"invalid saved JSON structure in {saved_path}")

    cases: list[GraphCase] = []
    for idx, item in enumerate(items):
        pattern = str(item["pattern"])
        n = int(item["nodes"])
        seed = int(item["seed"])
        max_edge_ratio = float(item.get("max_edge_ratio", 3.0))
        graph, params = _generate_one(pattern, n, seed, max_edge_ratio=max_edge_ratio)
        if not _is_non_dag(graph):
            raise ValueError(
                f"saved entry {item.get('id', idx)} regenerated a DAG unexpectedly"
            )
        case_id = str(item.get("id") or f"{idx + 1:03d}_{pattern}_n{n}_s{seed}")
        stats = _compute_stats(tuple(int(v) for v in graph.nodes), graph.edges)
        cases.append(
            GraphCase(
                case_id=case_id,
                index=idx + 1,
                pattern=pattern,
                seed=seed,
                graph=graph,
                params=params,
                stats=stats,
            )
        )
    return cases


class _GalleryHTTPHandler(SimpleHTTPRequestHandler):
    def __init__(
        self,
        *args: Any,
        output_dir: Path,
        saved_path: Path | None = None,
        **kwargs: Any,
    ) -> None:
        self.output_dir = output_dir
        self.saved_path = (
            saved_path if saved_path is not None else output_dir / "saved.json"
        )
        super().__init__(*args, directory=str(output_dir), **kwargs)

    def _send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
        body = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode(
            "utf-8"
        )
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path.split("?", 1)[0] == "/api/saved":
            if self.saved_path.is_file():
                data = json.loads(self.saved_path.read_text(encoding="utf-8"))
            else:
                data = {"saved": []}
            self._send_json(HTTPStatus.OK, data)
            return
        super().do_GET()

    def do_POST(self) -> None:
        if self.path.split("?", 1)[0] != "/api/saved":
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        saved = data.get("saved") if isinstance(data, dict) else None
        if not isinstance(saved, list):
            self._send_json(
                HTTPStatus.BAD_REQUEST, {"error": "payload must contain 'saved' list"}
            )
            return
        self.saved_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.saved_path.with_name(f"{self.saved_path.name}.tmp")
        tmp_path.write_text(
            json.dumps({"saved": saved}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        tmp_path.replace(self.saved_path)
        self._send_json(HTTPStatus.OK, {"ok": True, "count": len(saved)})

    def log_message(self, format: str, *args: Any) -> None:
        return


def create_gallery_server(
    output_dir: Path,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    saved_path: Path | None = None,
) -> ThreadingHTTPServer:
    output_dir = Path(output_dir)
    resolved_saved = saved_path if saved_path is not None else output_dir / "saved.json"
    handler = partial(
        _GalleryHTTPHandler, output_dir=output_dir, saved_path=resolved_saved
    )
    try:
        return ThreadingHTTPServer((host, port), handler)
    except OSError:
        if port == 0:
            raise
        return ThreadingHTTPServer((host, 0), handler)


def serve_gallery(
    output_dir: Path,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    saved_path: Path | None = None,
    open_browser: bool = True,
) -> None:
    output_dir = Path(output_dir)
    resolved_saved = saved_path if saved_path is not None else output_dir / "saved.json"
    server = create_gallery_server(
        output_dir, host=host, port=port, saved_path=resolved_saved
    )
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}/"
    print(
        f"Serving gallery at {url} (saving to {resolved_saved}, Ctrl+C to stop)",
        flush=True,
    )
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping gallery server.", flush=True)
    finally:
        server.server_close()


def run_gallery(
    *,
    count: int = 100,
    min_nodes: int = 12,
    max_nodes: int = 35,
    max_edge_ratio: float = 3.0,
    seed: int | None = None,
    patterns: tuple[str, ...] = PATTERNS,
    output_dir: Path = ROOT / "output" / "comparison_gallery",
    dot_executable: str | None = None,
    dot_timeout: float = 30.0,
    dpi: int = 150,
    local_license: bool = False,
    resume: bool = False,
    html_only: bool = False,
    from_saved: bool = False,
    saved_path: Path | None = None,
) -> Path:
    output_dir = Path(output_dir)
    manifest_path = output_dir / "manifest.json"

    if html_only:
        if not manifest_path.is_file():
            raise FileNotFoundError(f"manifest.json not found in {output_dir}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        _write_outputs(output_dir, manifest)
        return output_dir / "index.html"

    resolved_dot = dot_executable or shutil.which("dot") or "dot"
    if shutil.which(resolved_dot) is None and not Path(resolved_dot).is_file():
        raise FileNotFoundError(f"Graphviz dot executable not found: {resolved_dot}")

    existing_by_id: dict[str, dict[str, Any]] = {}
    old_seed: int | None = None
    if resume and manifest_path.is_file():
        old_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        saved_seed = (old_manifest.get("meta") or {}).get("seed")
        if isinstance(saved_seed, int):
            old_seed = saved_seed
        for item in old_manifest.get("cases", []):
            existing_by_id[item["id"]] = item

    resolved_seed = resolve_seed(
        old_seed if seed is None and old_seed is not None else seed
    )
    license_label = "local" if local_license else "WLS (.env)"
    print(
        f"Config: count={count}, nodes={min_nodes}..{max_nodes}, "
        f"max_edge_ratio={max_edge_ratio}, seed={resolved_seed}, "
        f"license={license_label}, resume={resume}, output={output_dir}",
        flush=True,
    )

    images_dir = output_dir / "images"
    if not resume:
        if images_dir.exists():
            print(f"Clearing existing images directory: {images_dir}", flush=True)
            shutil.rmtree(images_dir)
        images_dir.mkdir(parents=True, exist_ok=True)
    else:
        images_dir.mkdir(parents=True, exist_ok=True)

    if from_saved:
        target_saved = (
            Path(saved_path) if saved_path is not None else output_dir / "saved.json"
        )
        print(
            f"[1/2] Loading and regenerating saved graphs from {target_saved}...",
            flush=True,
        )
        cases = load_saved_cases(target_saved)
        count = len(cases)
        print(f"  loaded {count} saved graphs.", flush=True)
    else:
        target_saved = None
        print(
            f"[1/2] Generating {count} non-DAG graphs (seed={resolved_seed})...",
            flush=True,
        )
        cases = generate_cases(
            count=count,
            min_nodes=min_nodes,
            max_nodes=max_nodes,
            max_edge_ratio=max_edge_ratio,
            seed=resolved_seed,
            patterns=patterns,
            verbose=True,
        )

    meta_dict: dict[str, Any] = {
        "count": len(cases),
        "min_nodes": min((c.stats["nodes"] for c in cases), default=min_nodes),
        "max_nodes": max((c.stats["nodes"] for c in cases), default=max_nodes),
        "max_edge_ratio": max_edge_ratio,
        "seed": resolved_seed,
        "patterns": sorted({c.pattern for c in cases})
        if from_saved
        else list(patterns),
        "dpi": dpi,
        "local_license": local_license,
        "updated_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    if target_saved is not None:
        meta_dict["from_saved"] = str(target_saved)

    manifest: dict[str, Any] = {
        "meta": meta_dict,
        "cases": [],
    }

    print(
        "[2/2] Rendering layouts (dot / radial / torus) and updating HTML...",
        flush=True,
    )
    case_entries: list[dict[str, Any]] = []
    for case in cases:
        if (
            resume
            and case.case_id in existing_by_id
            and _has_complete_images(output_dir, existing_by_id[case.case_id])
        ):
            case_entries.append(existing_by_id[case.case_id])
            print(f"[{case.index}/{count}] skip (resume): {case.case_id}", flush=True)
            continue

        print(
            f"[{case.index}/{count}] {case.case_id} "
            f"(V={case.stats['nodes']}, E={case.stats['edges']}) "
            "running dot -> radial -> torus...",
            flush=True,
        )
        rel_dir = Path("images") / case.case_id
        abs_dir = output_dir / rel_dir
        dot_res = run_dot_layout(
            case.graph,
            abs_dir / "dot.png",
            str(rel_dir / "dot.png"),
            dot_executable=resolved_dot,
            timeout=dot_timeout,
            dpi=dpi,
        )
        radial_res = run_radial_layout(
            case.graph,
            abs_dir / "radial.png",
            str(rel_dir / "radial.png"),
            dpi=dpi,
        )
        torus_res = run_torus_layout(
            case.graph,
            abs_dir / "torus.png",
            str(rel_dir / "torus.png"),
            dpi=dpi,
            local_license=local_license,
        )

        entry = {
            "id": case.case_id,
            "index": case.index,
            "pattern": case.pattern,
            "seed": case.seed,
            "params": case.params,
            "stats": case.stats,
            "results": {
                "dot": dot_res,
                "radial": radial_res,
                "torus": torus_res,
            },
        }
        case_entries.append(entry)
        manifest["cases"] = case_entries
        manifest["meta"]["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        _write_outputs(output_dir, manifest)
        print(
            f"[{case.index}/{count}] {case.case_id} done -> "
            f"dot={dot_res['status']}({dot_res['seconds']:.2f}s) "
            f"radial={radial_res['status']}({radial_res['seconds']:.2f}s) "
            f"torus={torus_res['status']}({torus_res['seconds']:.2f}s)",
            flush=True,
        )

    manifest["cases"] = case_entries
    manifest["meta"]["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    _write_outputs(output_dir, manifest)
    return output_dir / "index.html"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--count", type=int, default=100, help="number of graphs to generate"
    )
    parser.add_argument("--min-nodes", type=int, default=12, help="minimum node count")
    parser.add_argument("--max-nodes", type=int, default=35, help="maximum node count")
    parser.add_argument(
        "--max-edge-ratio",
        type=float,
        default=3.0,
        help="maximum |E|/|V| ratio for generated graphs (default: 3.0)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="master random seed (default: random each run)",
    )
    parser.add_argument(
        "--pattern",
        "--patterns",
        dest="patterns",
        type=str,
        default="all",
        help=f"pattern name, comma-separated patterns, or 'all' ({', '.join(PATTERNS)})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "output" / "comparison_gallery",
        help="output directory for images, manifest.json, and index.html",
    )
    parser.add_argument(
        "--dot",
        type=str,
        default=shutil.which("dot") or "dot",
        help="path to Graphviz dot executable",
    )
    parser.add_argument(
        "--dot-timeout", type=float, default=30.0, help="dot timeout in seconds"
    )
    parser.add_argument("--dpi", type=int, default=150, help="rendered PNG DPI")
    parser.add_argument(
        "--local-license",
        action="store_true",
        help="use local Gurobi license instead of .env WLS",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="skip cases already completed in manifest.json",
    )
    parser.add_argument(
        "--html-only",
        action="store_true",
        help="rebuild index.html from existing manifest.json without running layouts",
    )
    parser.add_argument(
        "--from-saved",
        action="store_true",
        help=f"regenerate and render graphs from {DEFAULT_SAVED_PATH}",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="serve an existing gallery without regenerating",
    )
    parser.add_argument(
        "--no-serve",
        action="store_true",
        help="exit after generating without starting the HTTP server",
    )
    parser.add_argument(
        "--no-open",
        action="store_true",
        help="do not open the browser automatically when serving",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="port for HTTP server (default: 8765)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    if args.serve:
        serve_gallery(
            args.output,
            port=args.port,
            saved_path=DEFAULT_SAVED_PATH,
            open_browser=not args.no_open,
        )
        return
    patterns = (
        PATTERNS
        if args.patterns.strip().lower() == "all"
        else tuple(p.strip() for p in args.patterns.split(",") if p.strip())
    )
    html_path = run_gallery(
        count=args.count,
        min_nodes=args.min_nodes,
        max_nodes=args.max_nodes,
        max_edge_ratio=args.max_edge_ratio,
        seed=args.seed,
        patterns=patterns,
        output_dir=args.output,
        dot_executable=args.dot,
        dot_timeout=args.dot_timeout,
        dpi=args.dpi,
        local_license=args.local_license,
        resume=args.resume,
        html_only=args.html_only,
        from_saved=args.from_saved,
        saved_path=DEFAULT_SAVED_PATH if args.from_saved else None,
    )
    print(f"Gallery ready: {html_path}", flush=True)
    if not args.no_serve:
        serve_gallery(
            args.output,
            port=args.port,
            saved_path=DEFAULT_SAVED_PATH,
            open_browser=not args.no_open,
        )


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Benchmark release Rust `layout-cli` vs Python pipelines across n=20, 50, 100, 200."""

from __future__ import annotations

import json
from pathlib import Path
import random
from statistics import median
import subprocess
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from cylindrical_layout.coordinate_assignment import assign_coordinates as cyl_coords
from cylindrical_layout.crossing_reduction import reduce_crossings as cyl_cross
from cylindrical_layout.layer_assignment import assign_layers as cyl_layers
from cylindrical_layout.subdivision import insert_dummy_nodes as cyl_sub
from layout_common.cycle_removal import remove_cycles
from layout_common.hierarchy import insert_dummy_nodes as rad_sub
from radial_layout.coordinate_assignment import assign_coordinates as rad_coords
from radial_layout.crossing_reduction import reduce_crossings as rad_cross
from radial_layout.layer_assignment import assign_layers as rad_layers
from torus_layout.models import Graph, PipelineConfig
from torus_layout.pipeline import run_pipeline as py_torus_pipeline

RUST_BIN = ROOT / "rust/target/release/layout-cli"


def _make_cyclic_ws(n: int, seed: int) -> dict:
    rng = random.Random(seed)
    edges: set[tuple[int, int]] = set()
    for i in range(n):
        edges.add((i, (i + 1) % n))
    target_extra = max(n, int(n * 1.2))
    while len(edges) < n + target_extra:
        u = rng.randrange(n)
        v = (u + rng.randint(2, max(3, n // 4))) % n
        if u != v:
            edges.add((u, v))
    return {"nodes": list(range(n)), "edges": [[u, v] for u, v in sorted(edges)]}


def _load_graphs() -> list[tuple[str, int, dict]]:
    out: list[tuple[str, int, dict]] = []
    ablation = ROOT / "experiments/paper_ablation_inputs.jsonl"
    lines = [json.loads(l) for l in ablation.read_text(encoding="utf-8").splitlines() if l.strip()]
    for target_n in (20, 50):
        for item in lines:
            if item["nodes"] == target_n and item.get("family") == "ws_random":
                out.append((item["id"], target_n, item["graph"]))
                break
    out.append(("synth_ws-100", 100, _make_cyclic_ws(100, 2026)))
    out.append(("synth_ws-200", 200, _make_cyclic_ws(200, 2027)))
    return out


def _normalize(raw: dict) -> tuple[list[int], list[tuple[int, int]]]:
    nodes = list(dict.fromkeys(raw["nodes"]))
    idx = {v: i for i, v in enumerate(nodes)}
    seen: set[tuple[int, int]] = set()
    edges: list[tuple[int, int]] = []
    for u, v in raw["edges"]:
        e = (idx[u], idx[v])
        if e[0] != e[1] and e not in seen:
            seen.add(e)
            edges.append(e)
    return list(range(len(nodes))), edges


def _run_rust(method: str, graph: dict, extra: list[str] | None = None) -> dict:
    cmd = [str(RUST_BIN), method, *(extra or [])]
    proc = subprocess.run(
        cmd,
        input=json.dumps(graph),
        text=True,
        capture_output=True,
        check=True,
    )
    return json.loads(proc.stdout)


def _bench_cylindrical(name: str, n: int, raw: dict) -> None:
    nodes, edges = _normalize(raw)
    reps = 5 if n <= 100 else 3

    py_runs = []
    for _ in range(reps):
        t0 = perf_counter()
        lvl = cyl_layers(nodes, edges, method="se-mst")
        t1 = perf_counter()
        sub = cyl_sub(nodes, edges, lvl)
        t2 = perf_counter()
        ord_res = cyl_cross(sub, rounds=5)
        t3 = perf_counter()
        _ = cyl_coords(sub, ord_res.order)
        t4 = perf_counter()
        py_runs.append(
            {
                "leveling": (t1 - t0) * 1000.0,
                "subdivision": (t2 - t1) * 1000.0,
                "crossing": (t3 - t2) * 1000.0,
                "coordinates": (t4 - t3) * 1000.0,
                "total": (t4 - t0) * 1000.0,
            }
        )

    rs_runs = [_run_rust("cylindrical", raw)["timings_ms"] for _ in range(reps)]
    print(f"  [cylindrical] {name} (n={n}, m={len(edges)})")
    for k in ("leveling", "subdivision", "crossing", "coordinates", "total"):
        pm = median(r[k] for r in py_runs)
        rm = median(r[k] for r in rs_runs)
        spd = pm / rm if rm > 0 else float("inf")
        print(f"    {k:12s}: py={pm:8.3f} ms | rs={rm:7.3f} ms | speedup={spd:6.1f}x")


def _bench_radial(name: str, n: int, raw: dict) -> None:
    nodes, edges = _normalize(raw)
    reps = 5 if n <= 50 else 1

    py_runs = []
    for _ in range(reps):
        t0 = perf_counter()
        acyclic = remove_cycles(nodes, edges)
        layout_edges = tuple(dict.fromkeys(acyclic.edges))
        ranks = rad_layers(acyclic.nodes, layout_edges)
        t1 = perf_counter()
        sub = rad_sub(acyclic.nodes, layout_edges, ranks)
        t2 = perf_counter()
        emb = rad_cross(sub.layers, sub.edges)
        t3 = perf_counter()
        _ = rad_coords(emb)
        t4 = perf_counter()
        py_runs.append(
            {
                "layering": (t1 - t0) * 1000.0,
                "subdivision": (t2 - t1) * 1000.0,
                "crossing": (t3 - t2) * 1000.0,
                "coordinates": (t4 - t3) * 1000.0,
                "total": (t4 - t0) * 1000.0,
            }
        )

    rs_runs = []
    for _ in range(reps):
        tm = _run_rust("radial", raw)["timings_ms"]
        rs_runs.append(
            {
                "layering": tm["cycle_removal"] + tm["layering"],
                "subdivision": tm["subdivision"],
                "crossing": tm["crossing"],
                "coordinates": tm["coordinates"],
                "total": tm["total"],
            }
        )
    print(f"  [radial]      {name} (n={n}, m={len(edges)})")
    for k in ("layering", "subdivision", "crossing", "coordinates", "total"):
        pm = median(r[k] for r in py_runs)
        rm = median(r[k] for r in rs_runs)
        spd = pm / rm if rm > 0 else float("inf")
        print(f"    {k:12s}: py={pm:8.3f} ms | rs={rm:7.3f} ms | speedup={spd:6.1f}x")


def _bench_toroidal(name: str, n: int, raw: dict) -> None:
    nodes, edges = _normalize(raw)
    t0 = perf_counter()
    py_res = py_torus_pipeline(Graph(tuple(nodes), tuple(edges)), PipelineConfig())
    py_total = (perf_counter() - t0) * 1000.0
    if py_res is None:
        print(f"  [toroidal]    {name}: Python returned None")
        return

    py_layer = (py_res.search.runtime + py_res.balance_time) * 1000.0
    py_down = (py_res.subdivision_time + py_res.crossing_time + py_res.coordinate_time) * 1000.0
    rs_res = _run_rust("toroidal", raw, ["--time-limit", "10.0"])
    rt = rs_res["timings_ms"]
    rs_layer = rt["search"] + rt["balance"]
    rs_down = rt["subdivision"] + rt["crossing"] + rt["coordinates"]
    rs_total = rt["total"]

    print(
        f"  [toroidal]    {name} (n={n}, m={len(edges)}, "
        f"T*={rs_res['torus_count']}, L*={rs_res['layer_count']})"
    )
    for label, pm, rm in (
        ("layering", py_layer, rs_layer),
        ("downstream", py_down, rs_down),
        ("total", py_total, rs_total),
    ):
        spd = pm / rm if rm > 0 else float("inf")
        print(f"    {label:12s}: py={pm:8.3f} ms | rs={rm:7.3f} ms | speedup={spd:6.1f}x")


def main() -> int:
    if not RUST_BIN.exists():
        print(f"Missing release binary: {RUST_BIN}", file=sys.stderr)
        return 1

    graphs = _load_graphs()
    print("=== Cylindrical Benchmark (median) ===")
    for name, n, raw in graphs:
        _bench_cylindrical(name, n, raw)

    print("\n=== Radial Benchmark (median) ===", flush=True)
    for name, n, raw in graphs:
        if n <= 100:
            _bench_radial(name, n, raw)

    print("\n=== Toroidal Benchmark (single run, Gurobi WLS) ===", flush=True)
    for name, n, raw in graphs:
        if n <= 50:
            _bench_toroidal(name, n, raw)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Verify 100% parity between Python core helpers and Rust `layout-core`."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from layout_common.cycle_removal import remove_cycles
from layout_common.hierarchy import insert_dummy_nodes
from radial_layout.layer_assignment import assign_layers as assign_network_simplex
from torus_layout.layering.lib.scc import decompose_scc


def _load_cases() -> list[tuple[str, dict]]:
    cases: list[tuple[str, dict]] = [
        (
            "edge_empty",
            {"nodes": [], "edges": []},
        ),
        (
            "edge_isolated",
            {"nodes": ["a", "b", "c"], "edges": []},
        ),
        (
            "edge_two_cycle",
            {"nodes": [0, 1], "edges": [[0, 1], [1, 0]]},
        ),
        (
            "edge_multi_component_sccs",
            {
                "nodes": [10, 20, 30, 40, 50, 60],
                "edges": [
                    [10, 20],
                    [20, 10],
                    [20, 30],
                    [30, 40],
                    [40, 30],
                    [20, 30],
                    [50, 60],
                ],
            },
        ),
        (
            "edge_dag_density_balance",
            {
                "nodes": [0, 1, 2, 3, 4, 5],
                "edges": [[0, 1], [1, 3], [0, 2], [2, 3], [0, 4], [4, 5], [5, 3]],
            },
        ),
    ]

    for candidate in (
        ROOT.parent / "pacificvis2027-visnotes-saku/data/stage-inputs.jsonl",
        ROOT / "experiments/paper_ablation_inputs.jsonl",
    ):
        if candidate.exists():
            lines = [
                line
                for line in candidate.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            for line in lines[:24]:
                item = json.loads(line)
                cases.append((item["id"], item["graph"]))
            break

    return cases


def _normalize_indexed(raw: dict) -> tuple[int, list[tuple[int, int]]]:
    nodes = list(dict.fromkeys(raw["nodes"]))
    idx = {label: i for i, label in enumerate(nodes)}
    seen: set[tuple[int, int]] = set()
    edges: list[tuple[int, int]] = []
    for u, v in raw["edges"]:
        pair = (idx[u], idx[v])
        if pair not in seen:
            seen.add(pair)
            edges.append(pair)
    return len(nodes), edges


def main() -> int:
    rust_dir = ROOT / "rust"
    build = subprocess.run(
        ["/Users/mitch/.cargo/bin/cargo", "build", "-p", "layout-core", "--example", "dump_core"],
        cwd=rust_dir,
        check=False,
    )
    if build.returncode != 0:
        return build.returncode
    binary = rust_dir / "target/debug/examples/dump_core"

    cases = _load_cases()
    mismatches = 0
    for name, raw in cases:
        proc = subprocess.run(
            [str(binary)],
            input=json.dumps(raw),
            text=True,
            capture_output=True,
            check=True,
        )
        rust = json.loads(proc.stdout)

        n, edges = _normalize_indexed(raw)
        py_nodes = list(range(n))

        py_scc = decompose_scc(py_nodes, edges)
        py_comp = [list(c) for c in py_scc.components]
        py_inter = sorted(list(e) for e in py_scc.inter_edges)
        rust_inter = sorted(rust["scc"]["inter_edges"])

        py_cyc = remove_cycles(py_nodes, edges)
        py_dag = [list(e) for e in py_cyc.edges]
        py_rev = sorted(list(e) for e in py_cyc.reversed_edges)
        rust_rev = sorted(rust["cycle_removal"]["reversed_edges"])

        py_dag_unique = list(dict.fromkeys(py_cyc.edges))
        py_ranks_map = assign_network_simplex(py_nodes, py_dag_unique, method="network-simplex")
        py_ranks = [py_ranks_map[i] for i in range(n)]

        py_proper = insert_dummy_nodes(py_nodes, py_dag_unique, py_ranks_map)
        py_layer_sizes = [len(py_proper.layers[k]) for k in sorted(py_proper.layers)]
        py_chain_lengths = [len(py_proper.chains[e]) for e in py_dag_unique]

        checks = [
            ("scc.components", rust["scc"]["components"], py_comp),
            ("scc.inter_edges", rust_inter, py_inter),
            ("cycle_removal.dag_edges", rust["cycle_removal"]["dag_edges"], py_dag),
            ("cycle_removal.reversed_edges", rust_rev, py_rev),
            ("network_simplex.ranks", rust["network_simplex"]["ranks"], py_ranks),
            ("hierarchy.layer_count", rust["hierarchy"]["layer_count"], len(py_proper.layers)),
            ("hierarchy.layer_sizes", rust["hierarchy"]["layer_sizes"], py_layer_sizes),
            ("hierarchy.dummy_count", rust["hierarchy"]["dummy_count"], len(py_proper.dummy_nodes)),
            ("hierarchy.chain_lengths", rust["hierarchy"]["chain_lengths"], py_chain_lengths),
            ("hierarchy.proper_edge_count", rust["hierarchy"]["proper_edge_count"], len(py_proper.edges)),
        ]
        bad = [(k, rv, pv) for k, rv, pv in checks if rv != pv]
        if bad:
            mismatches += 1
            print(f"FAIL {name}:")
            for k, rv, pv in bad:
                print(f"  {k}: rust={rv} != python={pv}")
        else:
            print(f"OK   {name} (n={n}, m={len(edges)})")

    print(f"\nChecked {len(cases)} cases: {len(cases) - mismatches} matched, {mismatches} mismatched.")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())

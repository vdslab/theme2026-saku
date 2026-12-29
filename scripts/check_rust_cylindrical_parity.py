#!/usr/bin/env python3
"""Verify 100% parity between Python `cylindrical_layout` and Rust `cylindrical`."""

from __future__ import annotations

import json
import math
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from cylindrical_layout.models import DummyNode
from cylindrical_layout.pipeline import run_pipeline

COORD_TOL = 1e-9


def _load_cases() -> list[tuple[str, dict]]:
    cases: list[tuple[str, dict]] = [
        ("edge_empty", {"nodes": [], "edges": []}),
        ("edge_single", {"nodes": [0], "edges": []}),
        ("edge_two_cycle", {"nodes": [0, 1], "edges": [[0, 1], [1, 0]]}),
        (
            "edge_6_cycle_chords",
            {
                "nodes": [0, 1, 2, 3, 4, 5],
                "edges": [
                    [0, 1],
                    [1, 2],
                    [2, 3],
                    [3, 4],
                    [4, 5],
                    [5, 0],
                    [0, 3],
                    [2, 5],
                    [4, 1],
                ],
            },
        ),
        (
            "edge_same_layer_dense",
            {
                "nodes": [0, 1, 2, 3, 4, 5, 6, 7],
                "edges": [
                    [i, (i + 1) % 8] for i in range(8)
                ]
                + [
                    [i, (i + 2) % 8] for i in range(8)
                ]
                + [[0, 4], [4, 0], [1, 5], [5, 1]],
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


def _normalize_indexed(raw: dict) -> tuple[list[int], list[tuple[int, int]]]:
    nodes = list(dict.fromkeys(raw["nodes"]))
    idx = {label: i for i, label in enumerate(nodes)}
    seen: set[tuple[int, int]] = set()
    edges: list[tuple[int, int]] = []
    for u, v in raw["edges"]:
        iu, iv = idx[u], idx[v]
        if iu != iv and (iu, iv) not in seen:
            seen.add((iu, iv))
            edges.append((iu, iv))
    return list(range(len(nodes))), edges


def main() -> int:
    rust_dir = ROOT / "rust"
    build = subprocess.run(
        ["/Users/mitch/.cargo/bin/cargo", "build", "-p", "cylindrical", "--example", "dump_cylindrical"],
        cwd=rust_dir,
        check=False,
    )
    if build.returncode != 0:
        return build.returncode
    binary = rust_dir / "target/debug/examples/dump_cylindrical"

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

        py_nodes, py_edges = _normalize_indexed(raw)
        py = run_pipeline(py_nodes, py_edges)

        py_ntl = [py.leveling.node_to_layer[i] for i in py_nodes]
        py_order_orig = [
            [v for v in py.ordering.order[layer] if not isinstance(v, DummyNode)]
            for layer in range(py.leveling.layer_count)
        ]
        py_pos = [list(py.coordinates.positions[i]) for i in py_nodes]

        bad: list[str] = []
        for field, rv, pv in [
            ("layer_count", rust["layer_count"], py.leveling.layer_count),
            ("capacity", rust["capacity"], py.leveling.capacity),
            ("total_span", rust["total_span"], py.leveling.total_span),
            ("node_to_layer", rust["node_to_layer"], py_ntl),
            ("dummy_count", rust["dummy_count"], len(py.subdivided.dummy_nodes)),
            ("crossings", rust["crossings"], py.ordering.crossings),
            ("order_original_only", rust["order_original_only"], py_order_orig),
            ("complex_scc_count", rust["complex_scc_count"], py.coordinates.complex_scc_count),
            ("skewed_runs", rust["skewed_runs"], py.coordinates.skewed_runs),
        ]:
            if rv != pv:
                bad.append(f"{field}: rust={rv} != python={pv}")

        if not math.isclose(rust["min_y"], py.coordinates.min_y, abs_tol=COORD_TOL):
            bad.append(f"min_y: rust={rust['min_y']} != python={py.coordinates.min_y}")
        if not math.isclose(rust["max_y"], py.coordinates.max_y, abs_tol=COORD_TOL):
            bad.append(f"max_y: rust={rust['max_y']} != python={py.coordinates.max_y}")

        max_pos_diff = 0.0
        if len(rust["positions_original"]) == len(py_pos):
            for rp, pp in zip(rust["positions_original"], py_pos):
                max_pos_diff = max(max_pos_diff, abs(rp[0] - pp[0]), abs(rp[1] - pp[1]))
            if max_pos_diff > COORD_TOL:
                bad.append(f"positions max_diff={max_pos_diff:.3e}")
        else:
            bad.append("positions length mismatch")

        if bad:
            mismatches += 1
            print(f"FAIL {name}:")
            for msg in bad:
                print(f"  {msg}")
        else:
            print(
                f"OK   {name} (n={len(py_nodes)}, k={py.leveling.layer_count}, "
                f"span={py.leveling.total_span}, cross={py.ordering.crossings}, "
                f"max_diff={max_pos_diff:.1e})"
            )

    print(f"\nChecked {len(cases)} cases: {len(cases) - mismatches} matched, {mismatches} mismatched.")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())

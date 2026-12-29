#!/usr/bin/env python3
"""Verify 100% parity between Python `radial_layout` and Rust `radial`."""

from __future__ import annotations

import json
import math
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from layout_common.cycle_removal import remove_cycles
from layout_common.hierarchy import insert_dummy_nodes
from radial_layout.coordinate_assignment import assign_coordinates
from radial_layout.crossing_reduction import reduce_crossings
from radial_layout.curves import sample_chain, sampling_steps
from radial_layout.layer_assignment import assign_layers

COORD_TOL = 1e-9


def _load_cases() -> list[tuple[str, dict]]:
    cases: list[tuple[str, dict]] = [
        ("edge_empty", {"nodes": [], "edges": []}),
        ("edge_single", {"nodes": [0], "edges": []}),
        ("edge_two_cycle", {"nodes": [0, 1], "edges": [[0, 1], [1, 0]]}),
        (
            "edge_6_cycle_antiparallel",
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
                    [3, 0],
                    [2, 5],
                ],
            },
        ),
        (
            "edge_multi_comp",
            {
                "nodes": [0, 1, 2, 3, 4, 5],
                "edges": [[0, 1], [1, 2], [2, 0], [3, 4], [4, 5]],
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
        pair = (idx[u], idx[v])
        if pair not in seen:
            seen.add(pair)
            edges.append(pair)
    return list(range(len(nodes))), edges


def main() -> int:
    rust_dir = ROOT / "rust"
    build = subprocess.run(
        ["/Users/mitch/.cargo/bin/cargo", "build", "-p", "radial", "--example", "dump_radial"],
        cwd=rust_dir,
        check=False,
    )
    if build.returncode != 0:
        return build.returncode
    binary = rust_dir / "target/debug/examples/dump_radial"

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
        acyclic = remove_cycles(py_nodes, py_edges)
        layout_edges = tuple(dict.fromkeys(acyclic.edges))
        ranks = assign_layers(acyclic.nodes, layout_edges)
        proper = insert_dummy_nodes(acyclic.nodes, layout_edges, ranks)
        emb = reduce_crossings(proper.layers, proper.edges)
        coords = assign_coordinates(emb)
        steps = sampling_steps(coords.polar, coords.winding, quality=24.0)
        py_counts = [
            len(sample_chain(proper.chains[e], coords.polar, coords.winding, steps))
            for e in layout_edges
        ]

        py_rev = sorted(list(e) for e in acyclic.reversed_edges)
        rust_rev = sorted(rust["reversed_edges"])
        py_ranks = [ranks[i] for i in py_nodes]
        py_radii = [coords.radii[k] for k in sorted(coords.radii)]
        py_polar = [list(coords.polar[i]) for i in py_nodes]
        py_cart = [list(coords.cartesian[i]) for i in py_nodes]

        bad: list[str] = []
        for field, rv, pv in [
            ("reversed_edges", rust_rev, py_rev),
            ("ranks", rust["ranks"], py_ranks),
            ("layer_count", rust["layer_count"], len(proper.layers)),
            ("dummy_count", rust["dummy_count"], len(proper.dummy_nodes)),
            ("crossings", rust["crossings"], emb.crossings),
            ("sampled_point_counts", rust["sampled_point_counts"], py_counts),
        ]:
            if rv != pv:
                bad.append(f"{field}: rust={rv} != python={pv}")

        max_radii_diff = 0.0
        if len(rust["radii"]) == len(py_radii):
            for rr, pr in zip(rust["radii"], py_radii):
                max_radii_diff = max(max_radii_diff, abs(rr - pr))
            if max_radii_diff > COORD_TOL:
                bad.append(f"radii max_diff={max_radii_diff:.3e}")
        else:
            bad.append("radii length mismatch")

        max_polar_diff = 0.0
        if len(rust["polar_original"]) == len(py_polar):
            for rp, pp in zip(rust["polar_original"], py_polar):
                max_polar_diff = max(max_polar_diff, abs(rp[0] - pp[0]), abs(rp[1] - pp[1]))
            if max_polar_diff > COORD_TOL:
                bad.append(f"polar max_diff={max_polar_diff:.3e}")
        else:
            bad.append("polar length mismatch")

        max_cart_diff = 0.0
        if len(rust["cartesian_original"]) == len(py_cart):
            for rc, pc in zip(rust["cartesian_original"], py_cart):
                max_cart_diff = max(max_cart_diff, abs(rc[0] - pc[0]), abs(rc[1] - pc[1]))
            if max_cart_diff > COORD_TOL:
                bad.append(f"cartesian max_diff={max_cart_diff:.3e}")
        else:
            bad.append("cartesian length mismatch")

        if bad:
            mismatches += 1
            print(f"FAIL {name}:")
            for msg in bad:
                print(f"  {msg}")
        else:
            print(
                f"OK   {name} (n={len(py_nodes)}, L={len(proper.layers)}, "
                f"cross={emb.crossings}, max_cart={max_cart_diff:.1e})"
            )

    print(f"\nChecked {len(cases)} cases: {len(cases) - mismatches} matched, {mismatches} mismatched.")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())

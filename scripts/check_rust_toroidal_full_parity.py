#!/usr/bin/env python3
"""Verify full-pipeline Gurobi parity (T*, L*, total_span, certificates, LP coords) vs Rust.

Default mode runs 5 synthetic + 7 diverse ablation cases (n <= 30).
Pass `--all` to run all 40 cases of `experiments/paper_ablation_inputs.jsonl` (n=20 and n=50)
plus 5 representative public real graphs (including GeneratorRegulatorProtector and school13_w2)
and real-graph cylindrical/radial parity checks.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "experiments"))

from cylindrical_layout.coordinate_assignment import assign_coordinates as cyl_coords
from cylindrical_layout.crossing_reduction import reduce_crossings as cyl_cross
from cylindrical_layout.layer_assignment import assign_layers as cyl_layers
from cylindrical_layout.subdivision import insert_dummy_nodes as cyl_sub
from layering_certificates import check_layering_certificates
from layout_common.cycle_removal import remove_cycles
from layout_common.hierarchy import insert_dummy_nodes as rad_sub
from radial_layout.coordinate_assignment import assign_coordinates as rad_coords
from radial_layout.crossing_reduction import reduce_crossings as rad_cross
from radial_layout.layer_assignment import assign_layers as rad_layers
from torus_layout.coordinates import assign_coordinates
from torus_layout.layering import minimize_wraps
from torus_layout.layering.balance import diff as diff_balance
from torus_layout.models import (
    CrossingResult,
    Graph,
    PipelineConfig,
    SubdividedGraph,
)
from torus_layout.pipeline import run_pipeline

LP_TOL = 1e-7
GAP_TOL = 1e-8
REAL_CASE_IDS = (
    "elk-11a3961e89",  # ptolemy_electricpowersystem_GeneratorRegulatorProtectorWithBusNotAsAspect
    "dutch_classrooms-school13-w2",
    "aquanet-arctic-seas",
    "polybench-2mm",
    "itc99-b01",
)


def _load_cases(*, run_all: bool) -> tuple[list[tuple[str, dict]], list[tuple[str, dict]]]:
    cases: list[tuple[str, dict]] = [
        ("edge_single_edge", {"nodes": [0, 1], "edges": [[0, 1]]}),
        ("edge_2_cycle", {"nodes": [0, 1], "edges": [[0, 1], [1, 0]]}),
        ("edge_3_cycle", {"nodes": [0, 1, 2], "edges": [[0, 1], [1, 2], [2, 0]]}),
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
                    [3, 0],
                    [2, 5],
                ],
            },
        ),
        (
            "edge_two_sccs",
            {
                "nodes": [0, 1, 2, 3, 4, 5],
                "edges": [
                    [0, 1],
                    [1, 2],
                    [2, 0],
                    [2, 3],
                    [3, 4],
                    [4, 5],
                    [5, 3],
                ],
            },
        ),
    ]

    path = ROOT / "experiments/paper_ablation_inputs.jsonl"
    if path.exists():
        lines = [l for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
        if run_all:
            for line in lines:
                item = json.loads(line)
                cases.append((item["id"], item["graph"]))
        else:
            picked = []
            seen_families: dict[str, int] = {}
            for line in lines:
                item = json.loads(line)
                if item["nodes"] > 30:
                    continue
                fam = item.get("family", "other")
                if seen_families.get(fam, 0) < 2:
                    picked.append((item["id"], item["graph"]))
                    seen_families[fam] = seen_families.get(fam, 0) + 1
                if len(picked) >= 7:
                    break
            cases.extend(picked)

    real_cases: list[tuple[str, dict]] = []
    if run_all:
        real_path = ROOT.parent / "pacificvis2027-visnotes-saku/data/real/expanded-inputs.json"
        if real_path.exists():
            data = json.loads(real_path.read_text(encoding="utf-8"))
            by_id = {c["id"]: c for c in data["cases"]}
            for cid in REAL_CASE_IDS:
                if cid in by_id:
                    c = by_id[cid]
                    real_cases.append(
                        (cid, {"nodes": c["graph_nodes"], "edges": c["graph_edges"]})
                    )
            cases.extend(real_cases)

    return cases, real_cases


def _normalize_indexed(raw: dict) -> tuple[list[int], list[tuple[int, int]]]:
    nodes = list(dict.fromkeys(raw["nodes"]))
    idx = {label: i for i, label in enumerate(nodes)}
    seen: set[tuple[int, int]] = set()
    edges: list[tuple[int, int]] = []
    for u, v in raw["edges"]:
        pair = (idx[u], idx[v])
        if pair[0] != pair[1] and pair not in seen:
            seen.add(pair)
            edges.append(pair)
    return list(range(len(nodes))), edges


def _total_span(
    edges: list[tuple[int, int]],
    ranks: dict[int, int],
    flags: dict[tuple[int, int], bool],
    layer_count: int,
) -> int:
    return sum(ranks[v] - ranks[u] + layer_count * int(flags[(u, v)]) for u, v in edges)


def _lp_objective(
    sub_edges: list[tuple[int, int]],
    orig_n: int,
    node_count: int,
    winding: list[int],
    positions: dict[int, tuple[float, float]],
    period: float,
    bend_weight: float,
) -> float:
    incoming: list[list[int]] = [[] for _ in range(node_count)]
    outgoing: list[list[int]] = [[] for _ in range(node_count)]
    disp = []
    total = 0.0
    for eid, (u, v) in enumerate(sub_edges):
        incoming[v].append(eid)
        outgoing[u].append(eid)
        d = positions[v][1] - positions[u][1] + winding[eid] * period
        disp.append(d)
        total += abs(d)
    if bend_weight > 0.0:
        for node in range(orig_n, node_count):
            if len(incoming[node]) == 1 and len(outgoing[node]) == 1:
                i, j = incoming[node][0], outgoing[node][0]
                total += bend_weight * abs(disp[j] - disp[i])
    return total


def _verify_periodic_gaps(order: list[list[int]], positions: list[list[float]], period: float) -> None:
    for nodes in order:
        for u, v in zip(nodes, nodes[1:]):
            gap = positions[v][1] - positions[u][1]
            assert gap >= 1.0 - GAP_TOL, f"separation violation: {gap}"
        if nodes:
            wrap = period - (positions[nodes[-1]][1] - positions[nodes[0]][1])
            assert wrap >= 1.0 - GAP_TOL, f"wrap separation violation: {wrap}"


def _run_python_pipeline(nodes: list[int], edges: list[tuple[int, int]], time_limit: float):
    trace: list[dict] = []
    orig_min_opt = minimize_wraps.optimize
    orig_diff_opt = diff_balance.optimize

    def run_and_record(model, callback=None) -> None:
        from gurobipy import GRB

        model.Params.Threads = 1
        model.Params.Seed = 0
        model.Params.TimeLimit = time_limit
        if callback is None:
            model.optimize()
        else:
            model.optimize(callback)
        sc = int(model.SolCount)
        obj = float(model.ObjVal) if sc > 0 else None
        bnd = (
            float(model.ObjBound)
            if model.Status in (GRB.OPTIMAL, GRB.TIME_LIMIT, GRB.SUBOPTIMAL, GRB.USER_OBJ_LIMIT)
            else None
        )
        trace.append(
            {
                "model": model.ModelName,
                "status": int(model.Status),
                "sol_count": sc,
                "objective": obj,
                "bound": bnd,
            }
        )

    minimize_wraps.optimize = run_and_record
    diff_balance.optimize = run_and_record
    try:
        res = run_pipeline(Graph(tuple(nodes), tuple(edges)), PipelineConfig())
    finally:
        minimize_wraps.optimize = orig_min_opt
        diff_balance.optimize = orig_diff_opt

    assert res is not None
    cert = check_layering_certificates(trace, res.search.layer_count, res.search.torus_count)
    return res, cert


def _check_real_cyl_and_radial(real_cases: list[tuple[str, dict]]) -> None:
    cli_bin = ROOT / "rust/target/release/layout-cli"
    if not cli_bin.exists():
        print("Skipping real cylindrical/radial CLI check (release binary missing)")
        return

    target_ids = {"elk-11a3961e89", "dutch_classrooms-school13-w2"}
    for case_id, raw in real_cases:
        if case_id not in target_ids:
            continue
        nodes, edges = _normalize_indexed(raw)

        # Cylindrical
        py_lvl = cyl_layers(nodes, edges, method="se-mst")
        py_sub = cyl_sub(nodes, edges, py_lvl)
        py_ord = cyl_cross(py_sub, rounds=5)
        py_cc = cyl_coords(py_sub, py_ord.order)
        proc = subprocess.run(
            [str(cli_bin), "cylindrical"],
            input=json.dumps({"nodes": nodes, "edges": [list(e) for e in edges]}),
            text=True,
            capture_output=True,
            check=True,
        )
        rs_c = json.loads(proc.stdout)
        assert rs_c["layer_count"] == py_lvl.layer_count, f"{case_id} cyl layer_count"
        assert rs_c["total_span"] == py_lvl.total_span, f"{case_id} cyl total_span"
        assert rs_c["crossings"] == py_ord.crossings, f"{case_id} cyl crossings"
        max_c_err = max(
            max(abs(py_cc.positions[i][0] - rs_c["positions"][i][0]), abs(py_cc.positions[i][1] - rs_c["positions"][i][1]))
            for i in nodes
        )
        assert max_c_err <= 1e-9, f"{case_id} cyl pos err {max_c_err}"

        # Radial
        acyclic = remove_cycles(nodes, edges)
        layout_edges = tuple(dict.fromkeys(acyclic.edges))
        ranks = rad_layers(acyclic.nodes, layout_edges)
        proper = rad_sub(acyclic.nodes, layout_edges, ranks)
        emb = rad_cross(proper.layers, proper.edges)
        py_rc = rad_coords(emb)
        proc = subprocess.run(
            [str(cli_bin), "radial"],
            input=json.dumps({"nodes": nodes, "edges": [list(e) for e in edges]}),
            text=True,
            capture_output=True,
            check=True,
        )
        rs_r = json.loads(proc.stdout)
        assert rs_r["layer_count"] == len(proper.layers), f"{case_id} rad layer_count"
        assert rs_r["dummy_count"] == len(proper.dummy_nodes), f"{case_id} rad dummy_count"
        assert rs_r["crossings"] == emb.crossings, f"{case_id} rad crossings"
        max_r_err = max(
            max(abs(py_rc.cartesian[i][0] - rs_r["positions"][i][0]), abs(py_rc.cartesian[i][1] - rs_r["positions"][i][1]))
            for i in nodes
        )
        assert max_r_err <= 1e-9, f"{case_id} rad pos err {max_r_err}"
        print(f"  [REAL OK] {case_id}: cyl_err={max_c_err:.2e} rad_err={max_r_err:.2e}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="Run all 40 ablation + 5 real graphs")
    parser.add_argument("--time-limit", type=float, default=15.0)
    args = parser.parse_args()

    rust_bin = ROOT / "rust/target/debug/examples/dump_toroidal"
    if not rust_bin.exists():
        print(f"Missing binary: {rust_bin}", file=sys.stderr)
        return 1

    cases, real_cases = _load_cases(run_all=args.all)
    max_l1_err = 0.0
    max_bend_err = 0.0
    optimal_cases = 0
    non_optimal_cases: list[str] = []

    for case_id, raw in cases:
        nodes, edges = _normalize_indexed(raw)
        if not edges:
            continue

        payload = {
            "graph": {"nodes": nodes, "edges": [list(e) for e in edges]},
            "time_limit": args.time_limit,
            "local_license": False,
            "test_lp_coords": True,
        }
        proc = subprocess.run(
            [str(rust_bin)],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            check=True,
        )
        rs = json.loads(proc.stdout)

        # Verify Rust feasibility
        rs_ranks = rs["ranks"]
        rs_flags = rs["torus_flags"]
        rs_l = rs["layer_count"]
        rs_t = rs["torus_count"]
        for (u, v), wraps in zip(edges, rs_flags):
            diff = rs_ranks[u] - rs_ranks[v] if wraps else rs_ranks[v] - rs_ranks[u]
            assert 1 <= diff <= rs_l - 1, f"{case_id}: Rust rank violation on {(u, v)}"
        assert sum(rs_flags) == rs_t, f"{case_id}: Rust wrap count mismatch"

        rs_cert = rs["certificate"]
        rs_all_ok = rs_cert["first_ok"] and rs_cert["search_all_ok"] and rs_cert["step2_ok"]

        # Run Python full pipeline
        py_res, py_cert = _run_python_pipeline(nodes, edges, args.time_limit)
        py_t = py_res.search.torus_count
        py_l = py_res.search.layer_count
        py_span = _total_span(edges, py_res.assignment.node_to_layer, py_res.assignment.torus_flags, py_l)
        py_all_ok = all(py_cert)

        if rs_all_ok and py_all_ok:
            optimal_cases += 1
            assert rs_t == py_t, f"{case_id}: T* mismatch rs={rs_t} vs py={py_t}"
            assert rs_l == py_l, f"{case_id}: L* mismatch rs={rs_l} vs py={py_l}"
            assert rs["total_span"] == py_span, f"{case_id}: total_span mismatch rs={rs['total_span']} vs py={py_span}"
            tag = "OK"
        else:
            non_optimal_cases.append(
                f"{case_id} (rs={rs_t}/{rs_l}/{rs['total_span']} cert={rs_cert}, "
                f"py={py_t}/{py_l}/{py_span} cert={py_cert})"
            )
            tag = "TIME_LIMIT"

        # Compare L1 LP and Bend LP objectives on Rust's exact (subdivided, crossing)
        sub_edges = [tuple(e) for e in rs["sub_edges"]]
        sub_layers = {i: list(b) for i, b in enumerate(rs["sub_layers"])}
        sub_flags = {e: bool(f) for e, f in zip(sub_edges, rs["sub_torus_flags"])}
        sub_weights = {e: 1.0 for e in sub_edges}
        sub_obj = SubdividedGraph(
            Graph(tuple(range(rs["sub_node_count"])), tuple(sub_edges)),
            sub_layers,
            sub_flags,
            sub_weights,
            tuple(nodes),
            tuple([1] * len(edges)),
        )
        cross_obj = CrossingResult(
            {i: list(b) for i, b in enumerate(rs["crossing_order"])},
            {e: int(w) for e, w in zip(sub_edges, rs["crossing_winding"])},
        )

        _verify_periodic_gaps(rs["crossing_order"], rs["l1_lp"]["positions"], rs["l1_lp"]["period"])
        py_l1 = assign_coordinates(sub_obj, cross_obj, method="torus_lp", bend_weight=0.0)
        py_l1_obj = _lp_objective(
            sub_edges, len(nodes), rs["sub_node_count"], rs["crossing_winding"], py_l1.positions, py_l1.period, 0.0
        )
        l1_err = abs(rs["l1_lp"]["objective"] - py_l1_obj)
        assert l1_err <= LP_TOL, f"{case_id}: l1_lp obj diff {l1_err}"
        max_l1_err = max(max_l1_err, l1_err)

        _verify_periodic_gaps(rs["crossing_order"], rs["bend_lp"]["positions"], rs["bend_lp"]["period"])
        py_bend = assign_coordinates(sub_obj, cross_obj, method="torus_lp", bend_weight=1.0)
        py_bend_obj = _lp_objective(
            sub_edges, len(nodes), rs["sub_node_count"], rs["crossing_winding"], py_bend.positions, py_bend.period, 1.0
        )
        bend_err = abs(rs["bend_lp"]["objective"] - py_bend_obj)
        assert bend_err <= LP_TOL, f"{case_id}: bend_lp obj diff {bend_err}"
        max_bend_err = max(max_bend_err, bend_err)

        print(
            f"  [{tag}] {case_id}: T*={rs_t} L*={rs_l} span={rs['total_span']} "
            f"l1_err={l1_err:.2e} bend_err={bend_err:.2e} py_cert={py_cert}",
            flush=True,
        )

    if real_cases:
        _check_real_cyl_and_radial(real_cases)

    print(
        f"OK: {len(cases)} full-pipeline cases checked "
        f"(optimal_exact={optimal_cases}, non_optimal={len(non_optimal_cases)}, "
        f"max_l1_err={max_l1_err:.2e}, max_bend_err={max_bend_err:.2e})"
    )
    for note in non_optimal_cases:
        print(f"  NON_OPTIMAL: {note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

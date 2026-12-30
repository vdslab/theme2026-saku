#!/usr/bin/env python3
"""Verify 100% parity between Python `torus_layout` non-ILP downstream stages and Rust `toroidal`."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "experiments"))

from collections import defaultdict

from cylindrical_layout.layer_assignment import assign_layers as assign_cyl_layers
from torus_layout.coordinates import assign_coordinates
from torus_layout.coordinates.blocks import (
    UnsplitBlockOrderError,
    place_dummy_blocks,
    prepare_dummy_blocks,
)
from torus_layout.coordinates.periodic import center_in_period, drawing_period
from torus_layout.coordinates.preparation import complete_order
from torus_layout.crossing.api import _process_boundaries, count_crossings
from torus_layout.crossing.initialization import initial_orders
from torus_layout.crossing.joint_seam import optimize_joint_seam_with_stats
from torus_layout.crossing.paper_sifting import sift_blocks_paper_54
from torus_layout.crossing.seam import seam_score
from torus_layout.models import (
    CoordinateResult,
    CrossingResult,
    Graph,
    LayerAssignmentResult,
)
from torus_layout.subdivision import insert_dummy_nodes
from torus_study.geometry import crossing_metrics, route_metrics, torus_routes
from torus_study.stages import subdivision_metrics

COORD_TOL = 1e-11
ROUNDS = 5


def _load_cases() -> list[tuple[str, dict]]:
    cases: list[tuple[str, dict]] = [
        (
            "edge_l2_cycle",
            {"nodes": [0, 1], "edges": [[0, 1], [1, 0]]},
        ),
        (
            "edge_l3_cycle",
            {"nodes": [0, 1, 2], "edges": [[0, 1], [1, 2], [2, 0], [0, 2]]},
        ),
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
            "edge_multi_comp",
            {
                "nodes": [0, 1, 2, 3, 4, 5],
                "edges": [[0, 1], [1, 2], [2, 0], [3, 4], [4, 5]],
            },
        ),
        (
            "edge_isolated",
            {
                "nodes": [0, 1, 2, 3, 4],
                "edges": [[0, 1], [1, 2], [2, 0]],
            },
        ),
    ]

    for candidate in (
        ROOT / "experiments/paper_ablation_inputs.jsonl",
        ROOT.parent / "pacificvis2027-visnotes-saku/data/stage-inputs.jsonl",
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
        if pair[0] != pair[1] and pair not in seen:
            seen.add(pair)
            edges.append(pair)
    return list(range(len(nodes))), edges


def _make_cyclic_layering(
    nodes: list[int], edges: list[tuple[int, int]], case_id: str
) -> tuple[list[list[int]], list[bool]]:
    if case_id == "edge_l2_cycle":
        return [[0], [1]], [False, True]
    if case_id == "edge_l3_cycle":
        return [[0], [1], [2]], [False, False, True, False]
    if case_id == "edge_6_cycle_chords":
        layers = [[0, 3], [1, 4], [2, 5]]
    else:
        cyl = assign_cyl_layers(nodes, edges, method="se-mst")
        k = cyl.layer_count
        if k < 3:
            k = 3
        layers = [[] for _ in range(k)]
        for u in nodes:
            if cyl.layer_count >= 3:
                layers[cyl.node_to_layer[u]].append(u)
            else:
                layers[u % k].append(u)
        layers = [bucket for bucket in layers if bucket]

    # Ensure strictly unit-span valid cyclic flags for every edge:
    # torus flag is True iff edge goes backward (layer_v < layer_u) or wraps across last->first.
    node_layer = {u: li for li, bucket in enumerate(layers) for u in bucket}
    m = len(layers)
    torus_flags = []
    # Avoid forward_steps == 0 (same-layer edges) by shifting target layer when needed.
    # For parity testing of downstream stages we only need proper cyclic edges.
    for u, v in edges:
        lu, lv = node_layer[u], node_layer[v]
        if lu == lv:
            # Spread into distinct layer so edges are strictly forward cyclic.
            m = len(layers)
            new_l = (lu + 1) % m
            layers[lu].remove(v)
            layers[new_l].append(v)
            node_layer[v] = new_l
    # Recompute strictly after any spread, dropping any empty layers.
    layers = [bucket for bucket in layers if bucket]
    node_layer = {u: li for li, bucket in enumerate(layers) for u in bucket}
    m = len(layers)
    # Remove any rare remaining same-layer edges from caller copy separately if any.
    for u, v in edges:
        lu, lv = node_layer[u], node_layer[v]
        torus_flags.append(lv < lu)
    return layers, torus_flags


def _filter_proper_edges(
    nodes: list[int], edges: list[tuple[int, int]], layers: list[list[int]]
) -> tuple[list[tuple[int, int]], list[bool]]:
    node_layer = {u: li for li, bucket in enumerate(layers) for u in bucket}
    kept_edges = []
    flags = []
    for u, v in edges:
        lu, lv = node_layer[u], node_layer[v]
        if lu != lv:
            kept_edges.append((u, v))
            flags.append(lv < lu)
    return kept_edges, flags


def _order_list(order_dict: dict[int, list[int]], m: int) -> list[list[int]]:
    return [list(order_dict[i]) for i in range(m)]


def _winding_list(winding_dict: dict[tuple[int, int], int], edges: list[tuple[int, int]]) -> list[int]:
    return [int(winding_dict[e]) for e in edges]


def _uniform_coordinates(sub, crossing) -> CoordinateResult:
    layers = sorted(sub.layers)
    period = drawing_period(sub.layers, 1.0)
    y_by_node = {}
    for layer in layers:
        for j, node in enumerate(crossing.order[layer]):
            y_by_node[node] = float(j)
    y_by_node = center_in_period(y_by_node, period, 1.0)
    pos = {}
    for i, layer in enumerate(layers):
        for node in crossing.order[layer]:
            pos[node] = (float(i), y_by_node[node])
    return CoordinateResult(pos, period)


def _midpoint_coordinates(sub, crossing, min_gap: float = 1.0) -> CoordinateResult:
    layers = sorted(sub.layers)
    order = complete_order(crossing.order, sub.layers, layers)
    block_of, constraints = prepare_dummy_blocks(
        sub, order, crossing.winding_numbers, split=False
    )
    succs: dict = defaultdict(list)
    for b, preds in constraints.predecessors.items():
        for p in preds:
            succs[p].append(b)
    earliest = dict(constraints.lower)
    for b in constraints.order:
        for s in succs.get(b, ()):
            earliest[s] = max(earliest[s], earliest[b] + 1)
    layer_x = {layer: float(i) for i, layer in enumerate(layers)}
    node_layer = {node: layer for layer, nodes in order.items() for node in nodes}
    neutral_initial = {
        node: (
            layer_x[node_layer[node]],
            ((earliest[block_of[node]] + constraints.latest[block_of[node]]) / 2.0)
            * min_gap,
        )
        for node in sub.graph.nodes
    }
    pos = place_dummy_blocks(sub, neutral_initial, min_gap, block_of, constraints)
    return CoordinateResult(pos, constraints.period * min_gap)


def _geom_metrics(graph: Graph, sub, crossing, coords: CoordinateResult) -> dict:
    paths, _ = subdivision_metrics(graph, sub)
    routes, bounds = torus_routes(paths, sub, crossing, coords)
    geom = crossing_metrics(routes, bounds)
    rm = route_metrics(routes, bounds)
    return {
        "geometric_crossings": geom["geometric_crossings"],
        "overlapping_edge_pairs": geom.get("overlapping_edge_pairs", 0),
        "bends": rm["bends"],
        "total_edge_length": rm["total_edge_length"],
    }


def _max_pos_diff(py_pos: dict[int, tuple[float, float]], rs_pos: list[list[float]]) -> float:
    return max(
        max(abs(py_pos[i][0] - rs_pos[i][0]), abs(py_pos[i][1] - rs_pos[i][1]))
        for i in range(len(rs_pos))
    )


def main() -> int:
    rust_bin = ROOT / "rust/target/debug/examples/dump_toroidal_downstream"
    if not rust_bin.exists():
        print(f"Missing binary: {rust_bin}", file=sys.stderr)
        return 1

    cases = _load_cases()
    max_bk_err = 0.0
    max_mid_err = 0.0
    max_std_err = 0.0
    max_eq_err = 0.0
    max_len_err = 0.0
    joint_ok_count = 0
    joint_infeas_count = 0
    astar_count = 0
    unsplit_cycle_count = 0

    for case_id, raw in cases:
        nodes, raw_edges = _normalize_indexed(raw)
        layers, _ = _make_cyclic_layering(nodes, raw_edges, case_id)
        edges, torus_flags = _filter_proper_edges(nodes, raw_edges, layers)
        if not edges or len(layers) < 2:
            continue

        # Run Rust
        payload = {
            "graph": {"nodes": nodes, "edges": [list(e) for e in edges]},
            "layers": layers,
            "torus_flags": torus_flags,
            "rounds": ROUNDS,
        }
        proc = subprocess.run(
            [str(rust_bin)],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            check=True,
        )
        rs = json.loads(proc.stdout)

        # Run Python
        g = Graph(tuple(nodes), tuple(edges))
        layer_dict = {i: list(bucket) for i, bucket in enumerate(layers)}
        flag_dict = {e: f for e, f in zip(edges, torus_flags)}
        sub = insert_dummy_nodes(
            g,
            LayerAssignmentResult(
                node_to_layer={u: i for i, b in enumerate(layers) for u in b},
                torus_flags=flag_dict,
                runtime=0.0,
            ),
            layers=layer_dict,
        )
        sub_edges = list(sub.graph.edges)
        sorted_layers = sorted(sub.layers)
        m = len(sorted_layers)

        # 1. Subdivision parity
        assert rs["subdivision"]["node_count"] == len(sub.graph.nodes), f"{case_id}: node_count"
        assert [tuple(e) for e in rs["subdivision"]["edges"]] == sub_edges, f"{case_id}: edges"
        assert rs["subdivision"]["layers"] == _order_list(sub.layers, m), f"{case_id}: layers"
        assert rs["subdivision"]["torus_flags"] == [
            bool(sub.torus_flags[e]) for e in sub_edges
        ], f"{case_id}: torus_flags"
        assert rs["subdivision"]["segment_counts"] == list(sub.segment_counts), f"{case_id}: seg_counts"

        # 2. Initial order parity
        py_init = initial_orders(sub.layers, sorted_layers, sub_edges)[0]
        assert rs["initial_order"] == _order_list(py_init, m), f"{case_id}: initial_order"

        # 3. paper-54 + joint seam parity
        py_order, py_wind, py_sift = sift_blocks_paper_54(
            sub, py_init, sorted_layers, ROUNDS, optimize_work=True
        )
        py_emb = CrossingResult(py_order, py_wind)
        py_joint, py_jstats = optimize_joint_seam_with_stats(sub, py_emb)
        rs_j = rs["paper54_joint"]

        if py_joint is None:
            assert not rs_j["ok"], f"{case_id}: expected joint infeasible"
            joint_infeas_count += 1
        else:
            assert rs_j["ok"], f"{case_id}: unexpected joint infeasible"
            joint_ok_count += 1
            if py_jstats.used_astar:
                astar_count += 1
            assert rs_j["order"] == _order_list(py_joint.order, m), f"{case_id}: joint order"
            assert rs_j["winding"] == _winding_list(py_joint.winding_numbers, sub_edges), f"{case_id}: joint winding"
            assert rs_j["crossings"] == count_crossings(sub, py_joint), f"{case_id}: joint crossings"
            rs_ss = rs_j["sifting_stats"]
            for field in (
                "rounds_completed",
                "swap_steps",
                "wrap_steps",
                "parting_tests",
                "parting_advances",
                "edge_pair_evals",
                "round_crossings",
            ):
                assert rs_ss[field] == getattr(py_sift, field), (
                    f"{case_id}: paper54 stats.{field}: rs={rs_ss[field]} vs py={getattr(py_sift, field)}"
                )
            rs_js = rs_j["seam_stats"]
            assert rs_js["used_astar"] == py_jstats.used_astar, f"{case_id}: used_astar"
            assert rs_js["exact_optimal"] == py_jstats.exact_optimal, f"{case_id}: exact_optimal"
            assert rs_js["expansions"] == py_jstats.expansions, f"{case_id}: expansions"
            assert rs_js["hit_expansion_limit"] == py_jstats.hit_expansion_limit, f"{case_id}: hit_limit"
            assert rs_js["relaxed_cost"] == (
                None if py_jstats.relaxed_cost == float("inf") else py_jstats.relaxed_cost
            ), f"{case_id}: relaxed_cost"
            assert rs_js["final_cost"] == (
                None if py_jstats.final_cost == float("inf") else py_jstats.final_cost
            ), f"{case_id}: final_cost"
            assert rs_js["uniform_upper_bound"] == py_jstats.uniform_upper_bound, f"{case_id}: uniform_ub"

            # Coordinates parity (including midpoint guide ablation and geometric metrics)
            try:
                py_pbk = assign_coordinates(sub, py_joint, method="brandes_koepf_blocks_unsplit")
                assert rs_j["periodic_bk"] is not None, f"{case_id}: missing rs periodic_bk"
                assert abs(py_pbk.period - rs_j["periodic_bk"]["period"]) <= COORD_TOL, f"{case_id}: pbk period"
                err = _max_pos_diff(py_pbk.positions, rs_j["periodic_bk"]["positions"])
                assert err <= COORD_TOL, f"{case_id}: periodic_bk diff {err}"
                max_bk_err = max(max_bk_err, err)

                # Geometric metric parity via torus_study evaluator
                rs_pbk_coords = CoordinateResult(
                    {i: (p[0], p[1]) for i, p in enumerate(rs_j["periodic_bk"]["positions"])},
                    rs_j["periodic_bk"]["period"],
                )
                m_py = _geom_metrics(g, sub, py_joint, py_pbk)
                m_rs = _geom_metrics(g, sub, py_joint, rs_pbk_coords)
                assert m_py["geometric_crossings"] == m_rs["geometric_crossings"], f"{case_id}: geom_crossings"
                assert m_py["overlapping_edge_pairs"] == m_rs["overlapping_edge_pairs"], f"{case_id}: overlap_pairs"
                assert m_py["bends"] == m_rs["bends"], f"{case_id}: bends"
                len_err = abs(m_py["total_edge_length"] - m_rs["total_edge_length"])
                assert len_err <= 1e-9, f"{case_id}: total_edge_length diff {len_err}"
                max_len_err = max(max_len_err, len_err)

                py_mid = _midpoint_coordinates(sub, py_joint)
                assert rs_j["periodic_bk_midpoint"] is not None, f"{case_id}: missing rs periodic_bk_midpoint"
                assert abs(py_mid.period - rs_j["periodic_bk_midpoint"]["period"]) <= COORD_TOL, f"{case_id}: mid period"
                err_mid = _max_pos_diff(py_mid.positions, rs_j["periodic_bk_midpoint"]["positions"])
                assert err_mid <= COORD_TOL, f"{case_id}: periodic_bk_midpoint diff {err_mid}"
                max_mid_err = max(max_mid_err, err_mid)
            except UnsplitBlockOrderError:
                assert rs_j["periodic_bk_error"] == "unsplit_cycle", f"{case_id}: expected unsplit_cycle"
                unsplit_cycle_count += 1

            py_std = assign_coordinates(sub, py_joint, method="brandes_koepf")
            assert abs(py_std.period - rs_j["standard_bk"]["period"]) <= COORD_TOL, f"{case_id}: std period"
            err = _max_pos_diff(py_std.positions, rs_j["standard_bk"]["positions"])
            assert err <= COORD_TOL, f"{case_id}: standard_bk diff {err}"
            max_std_err = max(max_std_err, err)

            py_eq = _uniform_coordinates(sub, py_joint)
            assert abs(py_eq.period - rs_j["equal_spacing"]["period"]) <= COORD_TOL, f"{case_id}: eq period"
            err = _max_pos_diff(py_eq.positions, rs_j["equal_spacing"]["positions"])
            assert err <= COORD_TOL, f"{case_id}: equal_spacing diff {err}"
            max_eq_err = max(max_eq_err, err)

        # 4. sequential seam parity
        py_seq = _process_boundaries(
            sub, py_emb, unwind=True, optimize_seams=True, prioritize_internal_seams=True, seam_method="legacy"
        )
        rs_seq = rs["paper54_sequential"]
        assert rs_seq["order"] == _order_list(py_seq.order, m), f"{case_id}: seq order"
        assert rs_seq["winding"] == _winding_list(py_seq.winding_numbers, sub_edges), f"{case_id}: seq winding"
        assert rs_seq["crossings"] == count_crossings(sub, py_seq), f"{case_id}: seq crossings"
        assert tuple(rs_seq["seam_score"]) == seam_score(sub, py_seq, True), f"{case_id}: seq seam_score"

        # 5. paper-54-no-ywrap parity
        py_nw_order, py_nw_wind, py_nw_stats = sift_blocks_paper_54(
            sub, py_init, sorted_layers, ROUNDS, optimize_work=True, allow_y_wrap=False
        )
        py_nw = CrossingResult(py_nw_order, py_nw_wind)
        rs_nw = rs["paper54_no_ywrap"]
        assert rs_nw["order"] == _order_list(py_nw_order, m), f"{case_id}: nowr order"
        assert rs_nw["winding"] == _winding_list(py_nw_wind, sub_edges), f"{case_id}: nowr winding"
        assert rs_nw["crossings"] == count_crossings(sub, py_nw), f"{case_id}: nowr crossings"
        for field in (
            "rounds_completed",
            "swap_steps",
            "wrap_steps",
            "parting_tests",
            "parting_advances",
            "edge_pair_evals",
            "round_crossings",
        ):
            assert rs_nw["sifting_stats"][field] == getattr(py_nw_stats, field), (
                f"{case_id}: nowr stats.{field}: rs={rs_nw['sifting_stats'][field]} vs py={getattr(py_nw_stats, field)}"
            )

    print(
        f"OK: {len(cases)} cases checked "
        f"(joint_ok={joint_ok_count}, joint_infeas={joint_infeas_count}, astar={astar_count}, unsplit_cycle={unsplit_cycle_count}) "
        f"max_err: periodic_bk={max_bk_err:.2e}, midpoint={max_mid_err:.2e}, "
        f"standard_bk={max_std_err:.2e}, equal_spacing={max_eq_err:.2e}, edge_len={max_len_err:.2e}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

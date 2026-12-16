"""Unit tests for the n <= 300 graph suitability experiment."""

from __future__ import annotations

from pathlib import Path
import sys

import networkx as nx

ROOT = Path(__file__).resolve().parents[2]
EXP_DIR = ROOT / "experiments"
for _p in (str(ROOT / "src"), str(EXP_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import analyze_graph_suitability_300 as analyzer  # noqa: E402
import run_graph_suitability_300 as runner  # noqa: E402


def test_smoke_case_generation_contracts() -> None:
    cases = runner.generate_cases({"A", "B", "C"}, smoke=True)
    assert len(cases) == 15
    ws_skels: dict[str, set[tuple[int, int]]] = {}
    for c in cases:
        nodes = c["nodes"]
        edges = [tuple(e) for e in c["edges"]]
        assert len(nodes) <= 300
        assert len(edges) == len(set(edges))
        assert all(u != v for u, v in edges)
        g = nx.DiGraph()
        g.add_nodes_from(nodes)
        g.add_edges_from(edges)
        assert nx.is_weakly_connected(g), c["case_id"]
        if c["family"] == "dag":
            assert nx.is_directed_acyclic_graph(g)
        else:
            assert not nx.is_directed_acyclic_graph(g), c["case_id"]
        if c["family"] in ("ws_ring", "ws_random"):
            ws_skels.setdefault(c["skeleton_id"], set()).add((len(nodes), len(edges)))
    # ws_ring and ws_random share skeleton_id and node/edge counts
    for skel_id, pairs in ws_skels.items():
        if "n24" in skel_id:
            assert len(pairs) == 1


def test_all_13_families_contract() -> None:
    for family in runner.FAMILIES:
        for variant in ("low", "mid"):
            if family in ("ws_ring", "ws_random"):
                skel = runner._make_ws_skeleton(20, 4 if variant == "low" else 6, 1001)
                edges = (
                    [
                        (u, v) if (v - u) % 20 <= (u - v) % 20 else (v, u)
                        for u, v in skel
                    ]
                    if family == "ws_ring"
                    else runner._orient_ws_random(20, skel, 1001)
                )
            else:
                edges, _ = runner._build_family_graph(family, 20, variant, 1001)
            g = nx.DiGraph()
            g.add_nodes_from(range(20))
            g.add_edges_from(edges)
            assert nx.is_weakly_connected(g), (family, variant)
            assert len(edges) == len(set(edges)), (family, variant)
            assert all(u != v for u, v in edges), (family, variant)
            if family == "dag":
                assert nx.is_directed_acyclic_graph(g)
            else:
                assert not nx.is_directed_acyclic_graph(g), (family, variant)


def test_single_case_evaluation_and_analysis(tmp_path: Path) -> None:
    cases = runner.generate_cases({"A"}, smoke=True)[:2]
    rows_all = []
    for c in cases:
        rows, trace = runner.evaluate_case(
            c,
            dot_exe="dot",
            solve_seconds=5.0,
            large_solve_seconds=8.0,
            case_seconds=30.0,
            radial_max_n=30,
            local_license=True,
        )
        assert len(rows) == 3
        torus_row = next(r for r in rows if r["method"] == "torus")
        assert torus_row["status"] == "ok"
        assert torus_row["reverse_direction_edges"] == 0
        assert torus_row["assignment_violations"] == 0
        assert torus_row["unit_span_violations"] == 0
        assert len(trace) >= 2
        rows_all.extend(rows)

    import json

    (tmp_path / "inputs.jsonl").write_text(
        "\n".join(json.dumps(c) for c in cases) + "\n", encoding="utf-8"
    )
    (tmp_path / "rows.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows_all) + "\n", encoding="utf-8"
    )
    analyzer.analyze(tmp_path)
    assert (tmp_path / "completion_summary.csv").exists()
    assert (tmp_path / "paired_by_family.csv").exists()
    assert (tmp_path / "report_summary.md").exists()

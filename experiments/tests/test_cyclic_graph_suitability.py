"""Check the experiment's proof conditions and matched input design."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from gurobipy import GRB
import pytest

from experiments.torus_study.cyclic_inputs import build_cases
from torus_layout.models import Graph, Node, LayerSearchResult


@pytest.fixture
def trial(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from torus_study import cyclic_trial

    return cyclic_trial


def fixed(layers, status, objective, bound):
    return {
        "kind": "search",
        "final": True,
        "layers": layers,
        "status": status,
        "objective": objective,
        "bound": bound,
    }


def test_search_does_not_treat_missing_incumbent_as_infeasible(trial):
    selected = LayerSearchResult(5, 8, 0)
    upper = fixed(20, GRB.OPTIMAL, 8, 8)
    cut = fixed(4, GRB.TIME_LIMIT, None, 7)
    found = fixed(5, GRB.TIME_LIMIT, 8, 6)
    audit = trial.search_audit([upper, cut, found], 20, selected)
    assert not audit["search_certified"]
    assert audit["uncertain_layers"] == [4]
    assert trial.search_audit(
        [upper, fixed(4, GRB.TIME_LIMIT, None, 9), found], 20, selected
    )["search_certified"]


def test_integer_bound_must_exclude_next_better_value(trial):
    assert not trial.exact_objective(fixed(20, GRB.OPTIMAL, 10_000, 9_999))
    assert trial.exact_objective(fixed(20, GRB.TIME_LIMIT, 10_000, 9_999.5))
    assert not trial.search_audit(
        [
            fixed(20, GRB.TIME_LIMIT, 9, 8),
            fixed(4, GRB.INFEASIBLE, None, None),
            fixed(5, GRB.OPTIMAL, 9, 9),
        ],
        20,
        LayerSearchResult(5, 9, 0),
    )["search_certified"]


def test_bk_ablation_reports_when_the_full_layout_is_unavailable(trial, monkeypatch):
    graph = Graph((0, 1), ((0, 1),))
    assignment = SimpleNamespace()
    full = SimpleNamespace(search=LayerSearchResult(2, 0, 0), assignment=assignment)
    trace = SimpleNamespace(candidates={2: SimpleNamespace(assignment=assignment)})
    timings = {"assign_layers_seconds": 0, "find_minimum_configuration_seconds": 0}
    compare_bk = Mock()
    emitted = {}
    monkeypatch.setattr(trial, "bk_comparison", compare_bk)
    monkeypatch.setattr(trial, "measure", lambda *_: ({"status": "no_layout"}, None))

    trial.run_ablation(graph, full, trace, timings, emitted.__setitem__)

    compare_bk.assert_not_called()
    assert emitted["full"]["status"] == "no_layout"
    assert emitted["bk"]["error_type"] == "RuntimeError"


def test_all_families_are_cyclic_and_ws_keeps_the_same_labeled_skeleton():
    cases = list(build_cases(["smoke"]))
    assert cases == list(build_cases(["smoke"]))
    for case in cases:
        assert case["nodes"] == 12 and case["edges"] == 24
        assert 2 <= case["witness_length"] <= max(case["scc_sizes"])
        edges = set(case["graph"]["edges"])
        cycle = case["witness_cycle"]
        assert set(zip(cycle, cycle[1:] + cycle[:1], strict=True)) <= edges
    ws = [case for case in cases if case["family"].startswith("ws_")]
    one, other = [set(map(frozenset, case["graph"]["edges"])) for case in ws]
    assert one == other
    assert set(ws[0]["graph"]["edges"]) != set(ws[1]["graph"]["edges"])


def test_witness_wrap_count_adjustment_respects_the_fixed_constraints(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from diagnose_cyclic_graph_infeasibility import raise_wrap_count, validate

    graph = Graph((0, 1, 2, 3, 4), ((0, 3), (1, 4), (2, 3), (3, 4), (4, 2)))
    ranks: dict[Node, int] = {0: 0, 1: 0, 2: 1, 3: 2, 4: 3}
    flags = {edge: int(ranks[edge[0]] > ranks[edge[1]]) for edge in graph.edges}
    assert validate(graph, ranks, flags, 4, 1)
    adjusted = raise_wrap_count(graph, (ranks, flags), 4, 2)
    assert adjusted is not None and validate(graph, *adjusted, 4, 2)

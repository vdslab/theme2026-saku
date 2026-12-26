"""Regression tests for the benchmark layering certificates."""

from importlib import import_module
from pathlib import Path

import pytest
from gurobipy import GRB


@pytest.mark.parametrize(
    "module_name", ["run_paper_synthetic_benchmark", "run_real_graph_four_methods"]
)
@pytest.mark.parametrize(
    ("candidate", "certified"),
    [
        ({"status": GRB.TIME_LIMIT, "sol_count": 1, "objective": 5, "bound": 4}, False),
        ({"status": GRB.TIME_LIMIT, "sol_count": 1, "objective": 4, "bound": 3}, True),
        ({"status": GRB.TIME_LIMIT, "sol_count": 0, "bound": 5}, True),
        ({"status": GRB.INFEASIBLE}, True),
        ({"status": GRB.OPTIMAL, "objective": 5}, True),
    ],
)
def test_binary_search_requires_a_certificate(
    monkeypatch, module_name, candidate, certified
):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    benchmark = import_module(module_name)
    search = "Torus_Minimize_Torus_Edges"
    trace = [
        {"model": search, "status": GRB.TIME_LIMIT, "objective": 4, "bound": 4},
        {"model": search, **candidate},
        {"model": "Torus_Balance_Diff", "status": GRB.OPTIMAL},
    ]
    assert benchmark.check_layering_certificates(trace, 3, 4) == (
        True,
        certified,
        True,
    )
    args = (trace, 3, 4)
    if module_name == "run_paper_synthetic_benchmark":
        args += (10,)
    assert benchmark._check_optimality(*args) == (certified, True)

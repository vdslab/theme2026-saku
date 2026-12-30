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


@pytest.mark.parametrize(
    ("fas_calls", "probes", "torus_count", "expected_fn", "expected_s1"),
    [
        # Single SCC proved via OPTIMAL; probes certified by USER_OBJ_LIMIT & CUTOFF.
        (
            [{"status": GRB.OPTIMAL, "sol_count": 1, "objective": 3, "bound": 3}],
            [
                {"status": GRB.USER_OBJ_LIMIT, "sol_count": 0, "bound": 4},
                {
                    "status": GRB.USER_OBJ_LIMIT,
                    "sol_count": 1,
                    "objective": 3,
                    "bound": 2,
                },
                {"status": GRB.CUTOFF, "sol_count": 0},
            ],
            3,
            True,
            True,
        ),
        # Multiple SCCs summing to torus_count.
        (
            [
                {"status": GRB.OPTIMAL, "sol_count": 1, "objective": 2, "bound": 2},
                {
                    "status": GRB.TIME_LIMIT,
                    "sol_count": 1,
                    "objective": 1,
                    "bound": 0.1,
                },
            ],
            [{"status": GRB.INFEASIBLE}],
            3,
            True,
            True,
        ),
        # Step 1a timeout without closing integrality gap.
        (
            [
                {"status": GRB.OPTIMAL, "sol_count": 1, "objective": 2, "bound": 2},
                {
                    "status": GRB.TIME_LIMIT,
                    "sol_count": 1,
                    "objective": 2,
                    "bound": 1.0,
                },
            ],
            [{"status": GRB.INFEASIBLE}],
            4,
            False,
            False,
        ),
        # Sum of SCC objectives does not match reported torus_count.
        (
            [{"status": GRB.OPTIMAL, "sol_count": 1, "objective": 2, "bound": 2}],
            [{"status": GRB.INFEASIBLE}],
            3,
            False,
            False,
        ),
        # DAG case with no LazyCut calls (f(n) = 0 trivial).
        (
            [],
            [
                {
                    "status": GRB.USER_OBJ_LIMIT,
                    "sol_count": 1,
                    "objective": 0,
                    "bound": 0,
                }
            ],
            0,
            True,
            True,
        ),
    ],
)
def test_lazy_cut_and_early_stop_certificates(
    monkeypatch, fas_calls, probes, torus_count, expected_fn, expected_s1
):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    certs = import_module("layering_certificates")
    trace = [
        *({"model": "Torus_MinFAS_LazyCut", **c} for c in fas_calls),
        *({"model": "Torus_Minimize_Torus_Edges", **c} for c in probes),
        {"model": "Torus_Balance_Diff", "status": GRB.OPTIMAL},
    ]
    assert certs.check_layering_certificates(trace, 4, torus_count) == (
        expected_fn,
        expected_s1,
        True,
    )

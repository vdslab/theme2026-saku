"""Verify the executable and directed routes used by the planar baseline."""

from collections import Counter
from pathlib import Path
import shutil
import sys

import pytest

from experiments import run_torus_study as study
from experiments.torus_study.framework import graphviz
from torus_layout import Graph


@pytest.mark.parametrize(
    "edges",
    [
        ((0, 1), (1, 2), (0, 2)),
        ((0, 1), (1, 2), (2, 0), (1, 0), (0, 1)),
    ],
)
def test_dot_keeps_original_directed_edges_and_parallel_occurrences(edges):
    executable = shutil.which("dot")
    if executable is None:
        pytest.skip("Graphviz dot is not installed")
    metrics, (routes, bounds) = graphviz(
        Graph((0, 1, 2, "isolated"), edges), executable, 8
    )
    assert metrics["engine"] == "dot"
    assert "-Grankdir=LR" in metrics["tool_options"]
    assert bounds is None
    assert Counter(route.edge for route in routes) == Counter(edges)
    positions = {}
    for route in routes:
        for node, point in zip(
            route.edge, (route.points[0], route.points[-1]), strict=True
        ):
            assert positions.setdefault(node, point) == point
    assert metrics["reverse_direction_edges"] == sum(
        positions[v][0] < positions[u][0] for u, v in edges
    )


def test_framework_resolves_dot_by_default_and_rejects_missing_executable(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(
        sys, "argv", ["study", "framework", "--output", str(tmp_path / "run")]
    )
    executable = shutil.which("dot")
    if executable is not None:
        args = study.parse_args()
        assert Path(args.dot).samefile(executable)
    monkeypatch.setattr(study.shutil, "which", lambda _: None)
    with pytest.raises(SystemExit) as error:
        study.parse_args()
    assert error.value.code == 2


def test_framework_paired_summary_uses_dot_as_control():
    common = {
        "experiment": "framework",
        "family": "dag",
        "cycle_scope": "acyclic",
        "case": "dag-3",
        "nodes": 3,
        "edges": 3,
        "status": "ok",
        "baseline": "dot",
    }
    rows = [
        {**common, "variant": "torus", "geometric_crossings": 7},
        {**common, "variant": "dot", "geometric_crossings": 3},
    ]
    summary = list(study.paired_summary(rows, 10))
    comparison = next(
        row
        for row in summary
        if row["scope"] == "all"
        and row["variant"] == "torus"
        and row["baseline"] == "dot"
        and row["metric"] == "geometric_crossings"
    )
    assert comparison["pairs"] == 1
    assert comparison["delta_mean"] == 4

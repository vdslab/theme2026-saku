"""Verify experiment conditions, baselines, and subdivision metrics."""

from types import SimpleNamespace

from experiments.torus_study import stages, validation_stages
from experiments.torus_study.wrap_bounds import improve_wrap_assignment
from torus_layout import Graph
from torus_layout.layering.lib.solver import use_local_license
from torus_layout.models import LayerAssignmentResult, LayerSearchResult
from torus_layout.subdivision import insert_dummy_nodes


def prepared_case():
    graph = Graph((0, 1, 2), ((0, 1), (1, 2), (2, 0), (0, 2)))
    assignment = LayerAssignmentResult(
        {0: 0, 1: 1, 2: 2},
        {edge: edge == (2, 0) for edge in graph.edges},
        0,
    )
    sub = insert_dummy_nodes(graph, assignment)
    paths, _ = stages.subdivision_metrics(graph, sub)
    return graph, (LayerSearchResult(3, 1, 0), assignment, sub, paths)


def test_wrap_refinement_ranks_the_forward_dag():
    graph, (_, assignment, _, _) = prepared_case()
    refined = improve_wrap_assignment(graph, assignment)

    assert refined.node_to_layer == {0: 0, 1: 1, 2: 2}
    assert refined.torus_flags == assignment.torus_flags


def test_coordinate_study_records_methods_and_baseline(monkeypatch):
    graph, prepared = prepared_case()
    monkeypatch.setattr(stages, "prepared", lambda _: prepared)
    rows = []

    def record(experiment, variant, baseline, evaluate):
        metrics, value = evaluate()
        if experiment == "coordinates":
            rows.append((variant, baseline, metrics))
        return value

    with use_local_license(True):
        stages.coordinate_study(graph, record)
    assert {variant for variant, _, _ in rows} == {
        "uniform",
        "bk_no_smooth",
        "bk_blocks",
        "bk_blocks_unsplit",
        "qp",
        "qp_bend_1",
        "lp",
        "lp_bend_1",
    }
    assert all(baseline == "bk_blocks_unsplit" for _, baseline, _ in rows)


def test_coordinate_validation_records_period_and_bend_conditions(monkeypatch):
    graph, prepared = prepared_case()
    monkeypatch.setattr(validation_stages, "setup", lambda *_: prepared)
    rows = {}

    def record(variant, evaluate):
        metrics, value = evaluate()
        rows[variant] = metrics
        return value

    trial = SimpleNamespace(case=SimpleNamespace(graph=graph))
    with use_local_license(True):
        validation_stages.coordinates(trial, record)
    assert set(rows) == {"setup_embedding"} | {
        f"{method}_p{factor:g}"
        for method in (
            "bk_k0",
            "bk_blocks_unsplit",
            "lp_w0",
            "lp_w025",
            "lp_w1",
            "lp_w4",
        )
        for factor in (1.0, 1.25, 1.6)
    }
    for variant, metrics in rows.items():
        if variant != "setup_embedding":
            assert metrics["order_violations"] == 0
            assert metrics["gap_violations"] == 0
            assert metrics["domain_violations"] == 0


def test_coordinate_metrics_measure_lifted_displacement_and_dummy_bend():
    from math import sqrt
    import pytest
    from torus_layout.models import CoordinateResult, CrossingResult, SubdividedGraph

    sub = SubdividedGraph(
        Graph((0, 1, 2), ((0, 1), (1, 2))),
        {0: [0], 1: [1], 2: [2]},
        {},
        {},
        (0, 2),
    )
    crossing = CrossingResult(sub.layers, {(1, 2): 1})
    coords = CoordinateResult({0: (0.0, 0.0), 1: (1.0, 1.0), 2: (2.0, 0.0)}, 4.0)
    metrics = stages.coordinate_metrics(sub, crossing, coords)
    assert metrics["coordinate_l1"] == 4
    assert metrics["coordinate_l2"] == 10
    assert metrics["coordinate_bend2"] == 4
    assert metrics["coordinate_max_displacement"] == 3
    assert metrics["coordinate_lifted_length"] == pytest.approx(sqrt(2) + sqrt(10))

    from dataclasses import replace

    repeated = replace(sub, graph=Graph((0, 1, 2), ((0, 1), (0, 1), (1, 2))))
    metrics = stages.coordinate_metrics(repeated, crossing, coords)
    assert metrics["coordinate_l1"] == 5
    assert metrics["coordinate_l2"] == 11
    assert metrics["coordinate_bend2"] == 0
    assert metrics["coordinate_lifted_length"] == pytest.approx(2 * sqrt(2) + sqrt(10))


def test_comparison_of_unequal_panels_keeps_white_padding(tmp_path):
    from PIL import Image

    from experiments.torus_study.drawing import load_panel, save_comparison

    source = tmp_path / "transparent.png"
    Image.new("RGBA", (90, 60), (0, 0, 0, 0)).save(source)
    panels = [(Image.new("RGB", (450, 110), "red"), ""), (load_panel(source), "")]
    path = tmp_path / "comparison.png"
    save_comparison(path, panels)
    with Image.open(path) as result:
        colors = result.convert("RGB").getcolors()
    assert colors is not None
    assert set(color for _, color in colors) == {(255, 255, 255), (255, 0, 0)}
    assert dict((color, count) for count, color in colors)[(255, 0, 0)] == 450 * 110

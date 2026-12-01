"""Current experiment conditions must remain distinct from archived comparisons."""

from types import SimpleNamespace

from experiments.torus_study import stages, validation_stages
from torus_layout import Graph
from torus_layout.layering.lib.solver import use_local_license
from torus_layout.models import LayerAssignmentResult, LayerSearchResult
from torus_layout.subdivision import insert_dummy_nodes


def prepared_case():
    graph = Graph((0, 1, 2), ((0, 1), (1, 2), (2, 0), (0, 2)))
    assignment = LayerAssignmentResult(
        {0: 0, 1: 1, 2: 2}, {edge: edge == (2, 0) for edge in graph.edges}, 0,
    )
    sub = insert_dummy_nodes(graph, assignment)
    paths, _ = stages.subdivision_metrics(graph, sub)
    return graph, (LayerSearchResult(3, 1, 0), assignment, sub, paths)


def test_coordinate_study_uses_current_baseline_without_retired_smoothing(monkeypatch):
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
        "uniform", "bk_no_smooth", "bk_blocks", "bk_blocks_unsplit",
        "qp", "lp", "lp_bend_1", "bk_3x3",
    }
    assert all(baseline == "bk_blocks_unsplit" for _, baseline, _ in rows)


def test_subdivision_study_validates_current_paths_without_old_reference(monkeypatch):
    graph, prepared = prepared_case()
    monkeypatch.setattr(stages, "prepared", lambda _: prepared)
    checks = []

    def record(experiment, variant, baseline, evaluate):
        metrics, value = evaluate()
        if experiment == "subdivision_checks":
            checks.append((variant, metrics))
        return value

    stages.subdivision_study(graph, record)
    assert {variant for variant, _ in checks} == {"current_lookup", "explicit_empty_layers"}
    for _, metrics in checks:
        assert metrics["dummy_count_matches_rank_span"]
        assert metrics["unit_span_violations"] == 0
        assert "matches_legacy" not in metrics


def test_subdivision_validation_records_current_variants():
    graph, _ = prepared_case()
    trial = SimpleNamespace(case=SimpleNamespace(graph=graph), extra={"height": 3})
    rows = {}

    def record(variant, evaluate):
        metrics, value = evaluate()
        rows[variant] = metrics
        return value

    validation_stages.subdivision(trial, record)
    assert set(rows) == {"indexed_current", "explicit_empty_layers"}
    for metrics in rows.values():
        assert metrics["repetitions"] == len(metrics["per_trial_seconds"]) == 9
        assert metrics["unit_span_violations"] == 0

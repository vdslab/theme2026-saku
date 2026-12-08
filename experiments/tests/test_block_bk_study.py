"""Keep the full-edge angle metric and fallback contrast interpretable."""

from pathlib import Path

import pytest


@pytest.fixture
def experiment_path(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))


def test_endpoint_and_inner_angles_are_measured_on_the_lift(experiment_path):
    from torus_study.block_bk import turn_metrics
    from torus_study.geometry import planar_route

    long_edge = planar_route((0, 1), [(0, 0), (1, 1), (2, 1), (3, 2), (4, 1)])
    short_edge = planar_route((1, 2), [(0, 0), (1, 1)])
    result = turn_metrics([long_edge, short_edge])
    assert result["long_edges"] == 1
    assert result["mean_long_edge_turn_deg"] == pytest.approx(180.0)
    assert result["endpoint_turn_deg"] == pytest.approx(135.0)
    assert result["internal_turn_deg"] == pytest.approx(45.0)
    assert result["p90_long_edge_peak_deg"] == pytest.approx(90.0)
    assert result["sharp_bends"] == 3
    assert result["mean_long_edge_stretch"] > 1
    assert turn_metrics([short_edge])["mean_long_edge_turn_deg"] is None


def test_fixed_and_pipeline_comparisons_use_different_bk_inputs_after_fallback(
    experiment_path,
):
    from summarize_block_bk_study import conditions

    record = {"outcomes": {"joint_block": {"status": "block_order_cycle"}}}
    assert conditions(record) == {
        "joint": ("joint_bk", "joint_block"),
        "fixed": ("legacy_bk", "legacy_block"),
        "pipeline": ("joint_bk", "legacy_block"),
        "split": ("joint_bk", "joint_split"),
    }
    shared = conditions({"outcomes": {"joint_block": {"status": "ok"}}})
    assert set(shared.values()) == {("joint_bk", "joint_block")}

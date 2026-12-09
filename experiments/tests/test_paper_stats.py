"""Unit tests for paper statistical analysis helpers."""

from __future__ import annotations

import math

import numpy as np

from analyze_paper_stats import (
    cliffs_delta,
    fit_power_law,
    holm_bonferroni,
    paired_wilcoxon,
    summarize_distribution,
    summarize_reverse_vs_seam_pairs,
)


def test_summarize_distribution_deterministic() -> None:
    vals = [1.0, 2.0, 3.0, 4.0, 10.0]
    a = summarize_distribution(vals, seed=42, n_boot=500)
    b = summarize_distribution(vals, seed=42, n_boot=500)
    assert a == b
    assert a["n"] == 5
    assert a["median"] == 3.0
    assert a["q1"] == 2.0
    assert a["q3"] == 4.0
    assert a["iqr"] == 2.0
    assert float(a["ci95_low"]) <= float(a["median"]) <= float(a["ci95_high"])


def test_holm_bonferroni_monotonic_and_bounded() -> None:
    p_vals = [0.005, 0.04, 0.01, 0.5]
    adj = holm_bonferroni(p_vals)
    assert len(adj) == 4
    assert math.isclose(adj[0], 0.02)
    assert math.isclose(adj[2], 0.03)
    assert math.isclose(adj[1], 0.08)
    assert math.isclose(adj[3], 0.5)
    assert all(0.0 <= p <= 1.0 for p in adj)


def test_cliffs_delta_range_and_direction() -> None:
    assert cliffs_delta([1.0, 2.0], [3.0, 4.0]) == -1.0
    assert cliffs_delta([5.0, 6.0], [1.0, 2.0]) == 1.0
    assert cliffs_delta([1.0, 2.0], [1.0, 2.0]) == 0.0


def test_paired_wilcoxon_variants() -> None:
    same = paired_wilcoxon([1.0, 2.0, 3.0], [1.0, 2.0, 3.0])
    assert same["n_nonzero"] == 0
    assert same["p_raw"] == 1.0
    assert same["effect_r"] == 0.0

    x = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
    y = [2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0]
    res = paired_wilcoxon(x, y)
    assert res["wins_left_smaller"] == 8
    assert res["losses_left_larger"] == 0
    assert float(res["p_raw"]) < 0.02
    assert -1.0 <= float(res["effect_r"]) < 0.0
    assert res["rank_biserial_r"] == -1.0


def test_fit_power_law_exact() -> None:
    xs = [10.0, 20.0, 50.0, 100.0, 200.0, 500.0]
    ys = [2.0 * (x**2.5) for x in xs]
    fit = fit_power_law(xs, ys)
    assert fit["n"] == 6
    assert math.isclose(float(fit["slope_alpha"]), 2.5, rel_tol=1e-6)
    assert math.isclose(float(fit["r_squared"]), 1.0, rel_tol=1e-6)
    assert math.isclose(float(fit["spearman_rho"]), 1.0, rel_tol=1e-6)


def test_summarize_reverse_vs_seam_pairs_separates_zero_rev() -> None:
    pairs = [
        {
            "dataset": "synthetic",
            "subset": "test",
            "rev_dot": 4,
            "x_seam": 2,
            "y_seam": 2,
            "xy_seam": 4,
            "x_per_rev_dot": 0.5,
            "y_per_rev_dot": 0.5,
            "xy_per_rev_dot": 1.0,
            "xy_minus_rev_dot": 0,
        },
        {
            "dataset": "synthetic",
            "subset": "test",
            "rev_dot": 0,
            "x_seam": 0,
            "y_seam": 1,
            "xy_seam": 1,
            "x_per_rev_dot": None,
            "y_per_rev_dot": None,
            "xy_per_rev_dot": None,
            "xy_minus_rev_dot": None,
        },
    ]
    summary = summarize_reverse_vs_seam_pairs(pairs)
    assert len(summary) == 1
    row = summary[0]
    assert row["n_total"] == 2
    assert row["n_pos_rev_dot"] == 1
    assert row["n_zero_rev_dot"] == 1
    assert np.isclose(float(row["xy_per_rev_median"]), 1.0)
    assert np.isclose(float(row["zero_rev_xy_seam_median"]), 1.0)

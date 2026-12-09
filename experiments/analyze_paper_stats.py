"""Additional statistical tests, tradeoff ratios, fallback diagnostics, and scaling analysis for the paper."""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import defaultdict
from collections.abc import Callable, Sequence
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from unittest.mock import patch

import matplotlib
import numpy as np
from scipy import stats

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from paper_figures.style import apply_ieee_style

DEFAULT_OUTPUT = Path("output/paper_stats_and_diagnostics_20261210")

SYNTH_CSV = Path("output/paper_synthetic_benchmark_20261208/results.csv")
SYNTH_INPUTS = Path("output/paper_synthetic_benchmark_20261208/inputs.jsonl")
REAL_CSV = Path("output/real_graph_benchmarks_20261208/results.csv")
ABLATION_CSV = Path("output/paper_pipeline_ablation_20261208/results.csv")
BALANCE_CSV = Path("output/paper_layering_supplement_20261209/balance_results.csv")
POSTPROC_CSV = Path("output/paper_crossing_ablation_20261209/postproc_results.csv")
COORDS_CSV = Path("output/paper_coordinates_comparison_20261209/results.csv")
SCALING_MERGED_CSV = Path("output/paper_scaling_supplement_20261209/merged_results.csv")
SCALING_SPARSE_CSV = Path(
    "output/paper_scaling_supplement_20261209/sparse_large_results.csv"
)


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _write_csv(
    path: Path, fieldnames: Sequence[str], rows: Sequence[dict[str, Any]]
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _to_float(val: str | float | int | None) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        fval = float(val)
        return None if math.isnan(fval) else fval
    s = val.strip()
    if not s:
        return None
    fval = float(s)
    return None if math.isnan(fval) else fval


def summarize_distribution(
    values: Sequence[float],
    *,
    seed: int = 42,
    n_boot: int = 2000,
) -> dict[str, float | int]:
    """Compute n, median, Q1, Q3, IQR, mean, min, max, and bootstrap 95% CI for median."""
    arr = np.asarray(values, dtype=float)
    n = int(arr.size)
    if n == 0:
        return {
            "n": 0,
            "median": math.nan,
            "q1": math.nan,
            "q3": math.nan,
            "iqr": math.nan,
            "mean": math.nan,
            "min": math.nan,
            "max": math.nan,
            "ci95_low": math.nan,
            "ci95_high": math.nan,
        }
    q1, med, q3 = np.percentile(arr, [25.0, 50.0, 75.0])
    if n == 1 or np.all(arr == arr[0]):
        ci_low = float(med)
        ci_high = float(med)
    else:
        rng = np.random.default_rng(seed)
        idx = rng.integers(0, n, size=(n_boot, n))
        boot_medians = np.median(arr[idx], axis=1)
        ci_low, ci_high = (
            float(np.percentile(boot_medians, 2.5)),
            float(np.percentile(boot_medians, 97.5)),
        )
    return {
        "n": n,
        "median": float(med),
        "q1": float(q1),
        "q3": float(q3),
        "iqr": float(q3 - q1),
        "mean": float(np.mean(arr)),
        "min": float(np.min(arr)),
        "max": float(np.max(arr)),
        "ci95_low": ci_low,
        "ci95_high": ci_high,
    }


def cliffs_delta(x: Sequence[float], y: Sequence[float]) -> float:
    """Compute Cliff's delta in [-1, 1] where negative means x tends smaller than y."""
    ax = np.asarray(x, dtype=float)
    ay = np.asarray(y, dtype=float)
    if ax.size == 0 or ay.size == 0:
        return math.nan
    diff = ax[:, None] - ay[None, :]
    greater = int(np.sum(diff > 0))
    less = int(np.sum(diff < 0))
    return float((greater - less) / (ax.size * ay.size))


def paired_wilcoxon(x: Sequence[float], y: Sequence[float]) -> dict[str, float | int]:
    """Run two-sided paired Wilcoxon signed-rank test and compute effect sizes."""
    ax = np.asarray(x, dtype=float)
    ay = np.asarray(y, dtype=float)
    if ax.size != ay.size:
        raise ValueError("Paired arrays must have the same length")
    n_total = int(ax.size)
    diff = ax - ay
    wins = int(np.sum(diff < 0))
    ties = int(np.sum(diff == 0))
    losses = int(np.sum(diff > 0))
    nonzero = diff[diff != 0]
    n_nonzero = int(nonzero.size)

    diff_stats = summarize_distribution(diff.tolist())
    delta = cliffs_delta(ax.tolist(), ay.tolist())

    if n_nonzero == 0:
        return {
            "n_total": n_total,
            "n_nonzero": 0,
            "wins_left_smaller": wins,
            "ties": ties,
            "losses_left_larger": losses,
            "median_diff": float(diff_stats["median"]),
            "iqr_diff": float(diff_stats["iqr"]),
            "wilcoxon_stat": 0.0,
            "p_raw": 1.0,
            "effect_r": 0.0,
            "rank_biserial_r": 0.0,
            "cliffs_delta": delta,
        }

    res = stats.wilcoxon(
        diff, zero_method="wilcox", alternative="two-sided", method="auto"
    )
    stat_val = float(res.statistic)  # type: ignore[attr-defined]
    p_raw = min(1.0, max(0.0, float(res.pvalue)))  # type: ignore[attr-defined]

    ranks = stats.rankdata(np.abs(nonzero))
    w_plus = float(np.sum(ranks[nonzero > 0]))
    w_minus = float(np.sum(ranks[nonzero < 0]))
    w_total = w_plus + w_minus
    rank_biserial = (w_plus - w_minus) / w_total if w_total > 0 else 0.0

    # Tie-corrected normal approximation Z = (W+ - mu_W) / sigma_W, so |r| = |Z|/sqrt(N) < 1.
    mu_w = n_nonzero * (n_nonzero + 1) / 4.0
    _, tie_counts = np.unique(np.abs(nonzero), return_counts=True)
    tie_correction = float(np.sum(tie_counts**3 - tie_counts)) / 48.0
    var_w = (n_nonzero * (n_nonzero + 1) * (2 * n_nonzero + 1)) / 24.0 - tie_correction
    if var_w > 0.0:
        z_val = (w_plus - mu_w) / math.sqrt(var_w)
        effect_r = float(z_val / math.sqrt(n_nonzero))
    else:
        effect_r = 0.0

    return {
        "n_total": n_total,
        "n_nonzero": n_nonzero,
        "wins_left_smaller": wins,
        "ties": ties,
        "losses_left_larger": losses,
        "median_diff": float(diff_stats["median"]),
        "iqr_diff": float(diff_stats["iqr"]),
        "wilcoxon_stat": stat_val,
        "p_raw": p_raw,
        "effect_r": effect_r,
        "rank_biserial_r": float(rank_biserial),
        "cliffs_delta": delta,
    }


def holm_bonferroni(p_values: Sequence[float]) -> list[float]:
    """Apply step-down Holm-Bonferroni correction preserving original order."""
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(enumerate(p_values), key=lambda item: item[1])
    adjusted = [0.0] * m
    running_max = 0.0
    for rank, (orig_idx, p_val) in enumerate(indexed):
        scaled = min(1.0, p_val * (m - rank))
        running_max = max(running_max, scaled)
        adjusted[orig_idx] = running_max
    return adjusted


def fit_power_law(x: Sequence[float], y: Sequence[float]) -> dict[str, float | int]:
    """Fit log10(y) = alpha * log10(x) + beta and compute Pearson/Spearman correlations."""
    ax = np.asarray(x, dtype=float)
    ay = np.asarray(y, dtype=float)
    mask = (ax > 0) & (ay > 0) & np.isfinite(ax) & np.isfinite(ay)
    ax = ax[mask]
    ay = ay[mask]
    n = int(ax.size)
    if n < 3:
        return {
            "n": n,
            "pearson_r": math.nan,
            "pearson_p": math.nan,
            "spearman_rho": math.nan,
            "spearman_p": math.nan,
            "slope_alpha": math.nan,
            "slope_se": math.nan,
            "slope_ci95_low": math.nan,
            "slope_ci95_high": math.nan,
            "intercept_log10": math.nan,
            "r_squared": math.nan,
        }
    pr = stats.pearsonr(ax, ay)
    sr = stats.spearmanr(ax, ay)
    lx = np.log10(ax)
    ly = np.log10(ay)
    lr = stats.linregress(lx, ly)
    slope = float(lr.slope)  # type: ignore[attr-defined]
    intercept = float(lr.intercept)  # type: ignore[attr-defined]
    rvalue = float(lr.rvalue)  # type: ignore[attr-defined]
    stderr = float(lr.stderr)  # type: ignore[attr-defined]
    t_crit = float(stats.t.ppf(0.975, df=n - 2))
    return {
        "n": n,
        "pearson_r": float(pr.statistic),  # type: ignore[attr-defined]
        "pearson_p": float(pr.pvalue),  # type: ignore[attr-defined]
        "spearman_rho": float(sr.statistic),  # type: ignore[attr-defined]
        "spearman_p": float(sr.pvalue),  # type: ignore[attr-defined]
        "slope_alpha": slope,
        "slope_se": stderr,
        "slope_ci95_low": slope - t_crit * stderr,
        "slope_ci95_high": slope + t_crit * stderr,
        "intercept_log10": intercept,
        "r_squared": rvalue * rvalue,
    }


def compute_distributions_and_wilcoxon() -> tuple[
    list[dict[str, Any]], list[dict[str, Any]]
]:
    """Compute distribution summaries and Holm-corrected Wilcoxon tests across datasets."""
    dist_rows: list[dict[str, Any]] = []
    test_rows: list[dict[str, Any]] = []

    def add_dist(
        dataset: str,
        subset: str,
        group_col: str,
        group_val: str,
        metric: str,
        vals: list[float],
    ) -> None:
        s = summarize_distribution(vals)
        dist_rows.append(
            {
                "dataset": dataset,
                "subset": subset,
                "group_col": group_col,
                "group_val": group_val,
                "metric": metric,
                **s,
            }
        )

    def run_paired_family(
        dataset: str,
        subset: str,
        metric: str,
        pairs: list[tuple[str, str, list[float], list[float]]],
    ) -> None:
        raw_entries: list[dict[str, Any]] = []
        for left_label, right_label, x_vals, y_vals in pairs:
            if not x_vals:
                continue
            res = paired_wilcoxon(x_vals, y_vals)
            raw_entries.append(
                {
                    "dataset": dataset,
                    "subset": subset,
                    "metric": metric,
                    "left_group": left_label,
                    "right_group": right_label,
                    **res,
                }
            )
        if not raw_entries:
            return
        adj = holm_bonferroni([float(e["p_raw"]) for e in raw_entries])
        m = len(raw_entries)
        for entry, p_adj in zip(raw_entries, adj):
            entry["holm_family_size"] = m
            entry["p_holm"] = p_adj
            entry["significant_05"] = p_adj < 0.05
            test_rows.append(entry)

    # 1. Synthetic benchmark (100 main + 32 cycle_control)
    synth_rows = _read_csv(SYNTH_CSV)
    synth_metrics = [
        "geometric_crossings",
        "bends",
        "reverse_direction_edges",
        "reverse_direction_fraction",
        "total_edge_length",
        "length_per_frame_diagonal",
        "x_seam_edges",
        "y_seam_edges",
        "y_seam_events",
        "fundamental_area",
        "layout_seconds",
    ]
    synth_by_subset: dict[str, list[dict[str, str]]] = defaultdict(list)
    for r in synth_rows:
        if r["cohort"] == "main":
            synth_by_subset["all_main"].append(r)
            synth_by_subset[r["family"]].append(r)
        elif r["cohort"] == "cycle_control":
            synth_by_subset["all_cycle_control"].append(r)
            synth_by_subset[r["family"]].append(r)

    for subset, rows in synth_by_subset.items():
        by_case: dict[str, dict[str, dict[str, str]]] = defaultdict(dict)
        for r in rows:
            by_case[r["case_id"]][r["method"]] = r
        for method in ("torus", "cylinder", "dot", "radial"):
            for metric in synth_metrics:
                vals = [
                    v
                    for c in by_case.values()
                    if method in c
                    and (v := _to_float(c[method].get(metric))) is not None
                ]
                if vals:
                    add_dist("synthetic", subset, "method", method, metric, vals)
        for metric in synth_metrics:
            pairs: list[tuple[str, str, list[float], list[float]]] = []
            for baseline in ("cylinder", "dot", "radial"):
                xs: list[float] = []
                ys: list[float] = []
                for c in by_case.values():
                    if "torus" in c and baseline in c:
                        xv = _to_float(c["torus"].get(metric))
                        yv = _to_float(c[baseline].get(metric))
                        if xv is not None and yv is not None:
                            xs.append(xv)
                            ys.append(yv)
                if xs:
                    pairs.append(("torus", baseline, xs, ys))
            run_paired_family("synthetic", subset, metric, pairs)

    # Cycle control paired skeleton comparison: cycle_ring vs cycle_random
    cc_rows = [r for r in synth_rows if r["cohort"] == "cycle_control"]
    by_skel: dict[str, dict[str, dict[str, dict[str, str]]]] = defaultdict(
        lambda: defaultdict(dict)
    )
    for r in cc_rows:
        by_skel[r["skeleton_id"]][r["family"]][r["method"]] = r
    for metric in synth_metrics:
        xs_ring: list[float] = []
        ys_rand: list[float] = []
        for skel_data in by_skel.values():
            if (
                "torus" in skel_data["cycle_ring"]
                and "torus" in skel_data["cycle_random"]
            ):
                xv = _to_float(skel_data["cycle_ring"]["torus"].get(metric))
                yv = _to_float(skel_data["cycle_random"]["torus"].get(metric))
                if xv is not None and yv is not None:
                    xs_ring.append(xv)
                    ys_rand.append(yv)
        run_paired_family(
            "synthetic_cycle_pair",
            "cycle_ring_vs_cycle_random_torus",
            metric,
            [("cycle_ring_torus", "cycle_random_torus", xs_ring, ys_rand)],
        )
    # Also test (torus - dot) geometric_crossings between cycle_ring and cycle_random
    diff_ring: list[float] = []
    diff_rand: list[float] = []
    for skel_data in by_skel.values():
        r_m = skel_data["cycle_ring"]
        d_m = skel_data["cycle_random"]
        if "torus" in r_m and "dot" in r_m and "torus" in d_m and "dot" in d_m:
            rt = _to_float(r_m["torus"].get("geometric_crossings"))
            rd = _to_float(r_m["dot"].get("geometric_crossings"))
            dt = _to_float(d_m["torus"].get("geometric_crossings"))
            dd = _to_float(d_m["dot"].get("geometric_crossings"))
            if rt is not None and rd is not None and dt is not None and dd is not None:
                diff_ring.append(rt - rd)
                diff_rand.append(dt - dd)
    add_dist(
        "synthetic_cycle_pair",
        "torus_minus_dot",
        "family",
        "cycle_ring",
        "crossings_diff",
        diff_ring,
    )
    add_dist(
        "synthetic_cycle_pair",
        "torus_minus_dot",
        "family",
        "cycle_random",
        "crossings_diff",
        diff_rand,
    )
    run_paired_family(
        "synthetic_cycle_pair",
        "torus_minus_dot",
        "crossings_diff",
        [("cycle_ring", "cycle_random", diff_ring, diff_rand)],
    )

    # 2. Real graph benchmarks (83 graphs: 44 cyclic + 39 dag)
    real_rows = _read_csv(REAL_CSV)
    real_by_subset: dict[str, list[dict[str, str]]] = defaultdict(list)
    for r in real_rows:
        real_by_subset["all"].append(r)
        real_by_subset[r["category"]].append(r)
    for subset, rows in real_by_subset.items():
        by_case = defaultdict(dict)
        for r in rows:
            by_case[r["case_id"]][r["method"]] = r
        for method in ("torus", "cylinder", "dot", "radial"):
            for metric in synth_metrics:
                vals = [
                    v
                    for c in by_case.values()
                    if method in c
                    and (v := _to_float(c[method].get(metric))) is not None
                ]
                if vals:
                    add_dist("real", subset, "method", method, metric, vals)
        for metric in synth_metrics:
            pairs = []
            for baseline in ("cylinder", "dot", "radial"):
                xs, ys = [], []
                for c in by_case.values():
                    if "torus" in c and baseline in c:
                        xv = _to_float(c["torus"].get(metric))
                        yv = _to_float(c[baseline].get(metric))
                        if xv is not None and yv is not None:
                            xs.append(xv)
                            ys.append(yv)
                if xs:
                    pairs.append(("torus", baseline, xs, ys))
            run_paired_family("real", subset, metric, pairs)

    # 3. Pipeline ablation (40 graphs)
    abl_rows = _read_csv(ABLATION_CSV)
    abl_metrics = [
        "geometric_crossings",
        "y_seam_edges",
        "y_seam_events",
        "x_seam_edges",
        "bends",
        "dummy_nodes",
        "total_edge_length",
        "fundamental_area",
        "layout_seconds",
    ]
    abl_by_case: dict[str, dict[str, dict[str, str]]] = defaultdict(dict)
    abl_variants: list[str] = []
    for r in abl_rows:
        abl_by_case[r["case_id"]][r["variant"]] = r
        if r["variant"] not in abl_variants:
            abl_variants.append(r["variant"])
    for variant in abl_variants:
        for metric in abl_metrics:
            vals = [
                v
                for c in abl_by_case.values()
                if variant in c and (v := _to_float(c[variant].get(metric))) is not None
            ]
            if vals:
                add_dist("ablation", "all", "variant", variant, metric, vals)
    for metric in abl_metrics:
        pairs = []
        for variant in abl_variants:
            if variant == "full":
                continue
            xs, ys = [], []
            for c in abl_by_case.values():
                if "full" in c and variant in c:
                    xv = _to_float(c["full"].get(metric))
                    yv = _to_float(c[variant].get(metric))
                    if xv is not None and yv is not None:
                        xs.append(xv)
                        ys.append(yv)
            if xs:
                pairs.append(("full", variant, xs, ys))
        run_paired_family("ablation", "all", metric, pairs)

    # 4. Supplement B: Layer balance 5 variants (40 graphs)
    if BALANCE_CSV.exists():
        bal_rows = _read_csv(BALANCE_CSV)
        bal_metrics = [
            "dummy_nodes",
            "span_sum",
            "geometric_crossings",
            "bends",
            "fundamental_area",
            "balance_seconds",
        ]
        bal_by_case: dict[str, dict[str, dict[str, str]]] = defaultdict(dict)
        bal_variants: list[str] = []
        for r in bal_rows:
            bal_by_case[r["case_id"]][r["variant"]] = r
            if r["variant"] not in bal_variants:
                bal_variants.append(r["variant"])
        for variant in bal_variants:
            for metric in bal_metrics:
                vals = [
                    v
                    for c in bal_by_case.values()
                    if variant in c
                    and (v := _to_float(c[variant].get(metric))) is not None
                ]
                if vals:
                    add_dist(
                        "balance_supplement", "all", "variant", variant, metric, vals
                    )
        for metric in bal_metrics:
            pairs = []
            for variant in bal_variants:
                if variant == "diff":
                    continue
                xs, ys = [], []
                for c in bal_by_case.values():
                    if "diff" in c and variant in c:
                        xv = _to_float(c["diff"].get(metric))
                        yv = _to_float(c[variant].get(metric))
                        if xv is not None and yv is not None:
                            xs.append(xv)
                            ys.append(yv)
                if xs:
                    pairs.append(("diff", variant, xs, ys))
            run_paired_family("balance_supplement", "all", metric, pairs)

    # 5. Supplement C: Postproc 5 variants (40 graphs)
    if POSTPROC_CSV.exists():
        post_rows = _read_csv(POSTPROC_CSV)
        post_metrics = [
            "total_seam_segments",
            "inner_seam_segments",
            "y_seam_edges",
            "y_seam_events",
            "bends",
            "postproc_ms",
        ]
        post_by_case: dict[str, dict[str, dict[str, str]]] = defaultdict(dict)
        post_variants: list[str] = []
        for r in post_rows:
            post_by_case[r["case_id"]][r["variant"]] = r
            if r["variant"] not in post_variants:
                post_variants.append(r["variant"])
        for variant in post_variants:
            for metric in post_metrics:
                vals = [
                    v
                    for c in post_by_case.values()
                    if variant in c
                    and (v := _to_float(c[variant].get(metric))) is not None
                ]
                if vals:
                    add_dist(
                        "postproc_supplement", "all", "variant", variant, metric, vals
                    )
        for metric in post_metrics:
            pairs = []
            for variant in post_variants:
                if variant == "plus_joint_dp":
                    continue
                xs, ys = [], []
                for c in post_by_case.values():
                    if "plus_joint_dp" in c and variant in c:
                        xv = _to_float(c["plus_joint_dp"].get(metric))
                        yv = _to_float(c[variant].get(metric))
                        if xv is not None and yv is not None:
                            xs.append(xv)
                            ys.append(yv)
                if xs:
                    pairs.append(("plus_joint_dp", variant, xs, ys))
            run_paired_family("postproc_supplement", "all", metric, pairs)

    # 6. Supplement D: Coordinates 7 methods (40 graphs)
    if COORDS_CSV.exists():
        coord_rows = _read_csv(COORDS_CSV)
        coord_metrics = [
            "bends",
            "sharp_bends_45",
            "inner_horizontal_ratio",
            "total_edge_length",
            "fundamental_area",
            "period",
            "coord_ms",
        ]
        coord_by_case: dict[str, dict[str, dict[str, str]]] = defaultdict(dict)
        coord_methods: list[str] = []
        for r in coord_rows:
            coord_by_case[r["case_id"]][r["method"]] = r
            if r["method"] not in coord_methods:
                coord_methods.append(r["method"])
        ref_coord = "brandes_koepf_blocks_unsplit"
        for method in coord_methods:
            for metric in coord_metrics:
                vals = [
                    v
                    for c in coord_by_case.values()
                    if method in c
                    and (v := _to_float(c[method].get(metric))) is not None
                ]
                if vals:
                    add_dist("coords_supplement", "all", "method", method, metric, vals)
        for metric in coord_metrics:
            pairs = []
            for method in coord_methods:
                if method == ref_coord:
                    continue
                xs, ys = [], []
                for c in coord_by_case.values():
                    if ref_coord in c and method in c:
                        xv = _to_float(c[ref_coord].get(metric))
                        yv = _to_float(c[method].get(metric))
                        if xv is not None and yv is not None:
                            xs.append(xv)
                            ys.append(yv)
                if xs:
                    pairs.append((ref_coord, method, xs, ys))
            run_paired_family("coords_supplement", "all", metric, pairs)

    return dist_rows, test_rows


def summarize_reverse_vs_seam_pairs(
    pair_rows: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Aggregate paired dot-reverse vs torus-seam tradeoff statistics by (dataset, subset)."""
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in pair_rows:
        grouped[(str(row["dataset"]), str(row["subset"]))].append(dict(row))

    summary_rows: list[dict[str, Any]] = []
    for (dataset, subset), rows in grouped.items():
        pos_rows = [r for r in rows if float(r["rev_dot"]) > 0]
        zero_rows = [r for r in rows if float(r["rev_dot"]) == 0]

        def _stats_for(key: str, src: list[dict[str, Any]]) -> dict[str, float | int]:
            vals = [float(r[key]) for r in src if r.get(key) is not None]
            return summarize_distribution(vals)

        rev_s = _stats_for("rev_dot", pos_rows)
        x_s = _stats_for("x_seam", pos_rows)
        y_s = _stats_for("y_seam", pos_rows)
        xy_s = _stats_for("xy_seam", pos_rows)
        rx_s = _stats_for("x_per_rev_dot", pos_rows)
        ry_s = _stats_for("y_per_rev_dot", pos_rows)
        rxy_s = _stats_for("xy_per_rev_dot", pos_rows)
        diff_s = _stats_for("xy_minus_rev_dot", pos_rows)

        sum_rev = sum(float(r["rev_dot"]) for r in pos_rows)
        sum_x = sum(float(r["x_seam"]) for r in pos_rows)
        sum_y = sum(float(r["y_seam"]) for r in pos_rows)
        sum_xy = sum(float(r["xy_seam"]) for r in pos_rows)

        zero_x_s = _stats_for("x_seam", zero_rows)
        zero_y_s = _stats_for("y_seam", zero_rows)
        zero_xy_s = _stats_for("xy_seam", zero_rows)

        summary_rows.append(
            {
                "dataset": dataset,
                "subset": subset,
                "n_total": len(rows),
                "n_pos_rev_dot": len(pos_rows),
                "n_zero_rev_dot": len(zero_rows),
                "rev_dot_median": rev_s["median"],
                "rev_dot_iqr": rev_s["iqr"],
                "x_seam_median_pos": x_s["median"],
                "x_seam_iqr_pos": x_s["iqr"],
                "y_seam_median_pos": y_s["median"],
                "y_seam_iqr_pos": y_s["iqr"],
                "xy_seam_median_pos": xy_s["median"],
                "xy_seam_iqr_pos": xy_s["iqr"],
                "x_per_rev_median": rx_s["median"],
                "x_per_rev_iqr": rx_s["iqr"],
                "x_per_rev_ci95_low": rx_s["ci95_low"],
                "x_per_rev_ci95_high": rx_s["ci95_high"],
                "y_per_rev_median": ry_s["median"],
                "y_per_rev_iqr": ry_s["iqr"],
                "y_per_rev_ci95_low": ry_s["ci95_low"],
                "y_per_rev_ci95_high": ry_s["ci95_high"],
                "xy_per_rev_median": rxy_s["median"],
                "xy_per_rev_iqr": rxy_s["iqr"],
                "xy_per_rev_ci95_low": rxy_s["ci95_low"],
                "xy_per_rev_ci95_high": rxy_s["ci95_high"],
                "xy_per_rev_mean": rxy_s["mean"],
                "xy_per_rev_min": rxy_s["min"],
                "xy_per_rev_max": rxy_s["max"],
                "xy_minus_rev_median": diff_s["median"],
                "xy_minus_rev_iqr": diff_s["iqr"],
                "sum_rev_dot": sum_rev,
                "sum_x_seam_pos": sum_x,
                "sum_y_seam_pos": sum_y,
                "sum_xy_seam_pos": sum_xy,
                "pooled_x_per_rev": (sum_x / sum_rev) if sum_rev > 0 else math.nan,
                "pooled_y_per_rev": (sum_y / sum_rev) if sum_rev > 0 else math.nan,
                "pooled_xy_per_rev": (sum_xy / sum_rev) if sum_rev > 0 else math.nan,
                "zero_rev_x_seam_median": zero_x_s["median"],
                "zero_rev_y_seam_median": zero_y_s["median"],
                "zero_rev_xy_seam_median": zero_xy_s["median"],
                "zero_rev_xy_seam_max": zero_xy_s["max"],
            }
        )
    return summary_rows


def compute_reverse_vs_seam() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Pair dot reverse edges against torus X-seam + Y-seam crossings."""
    pair_rows: list[dict[str, Any]] = []

    def collect(
        dataset: str,
        subset_fn: Callable[[dict[str, str]], list[str]],
        rows: list[dict[str, str]],
    ) -> None:
        by_case: dict[str, dict[str, dict[str, str]]] = defaultdict(dict)
        for r in rows:
            by_case[r["case_id"]][r["method"]] = r
        for cid, methods in by_case.items():
            if "torus" not in methods or "dot" not in methods:
                continue
            t = methods["torus"]
            d = methods["dot"]
            rev_dot = _to_float(d.get("reverse_direction_edges"))
            rev_frac_dot = _to_float(d.get("reverse_direction_fraction"))
            x_seam = _to_float(t.get("x_seam_edges"))
            y_seam = _to_float(t.get("y_seam_edges"))
            y_events = _to_float(t.get("y_seam_events"))
            edges = _to_float(t.get("edges"))
            if rev_dot is None or x_seam is None or y_seam is None or edges is None:
                continue
            xy_seam = x_seam + y_seam
            for subset in subset_fn(t):
                pair_rows.append(
                    {
                        "dataset": dataset,
                        "subset": subset,
                        "case_id": cid,
                        "family": t.get("family", ""),
                        "nodes": int(float(t["nodes"])),
                        "edges": int(edges),
                        "rev_dot": int(rev_dot),
                        "rev_frac_dot": rev_frac_dot,
                        "x_seam": int(x_seam),
                        "y_seam": int(y_seam),
                        "xy_seam": int(xy_seam),
                        "y_events": int(y_events) if y_events is not None else "",
                        "x_per_rev_dot": (x_seam / rev_dot) if rev_dot > 0 else None,
                        "y_per_rev_dot": (y_seam / rev_dot) if rev_dot > 0 else None,
                        "xy_per_rev_dot": (xy_seam / rev_dot) if rev_dot > 0 else None,
                        "xy_minus_rev_dot": (xy_seam - rev_dot)
                        if rev_dot > 0
                        else None,
                    }
                )

    synth_rows = _read_csv(SYNTH_CSV)
    collect(
        "synthetic",
        lambda r: (
            ["all_main", r["family"]]
            if r["cohort"] == "main"
            else ["all_cycle_control", r["family"]]
        ),
        synth_rows,
    )
    real_rows = _read_csv(REAL_CSV)
    collect("real", lambda r: ["all", r["category"]], real_rows)

    summary_rows = summarize_reverse_vs_seam_pairs(pair_rows)
    return summary_rows, pair_rows


def compute_fallback_and_non_optimal() -> tuple[
    list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]
]:
    """Summarize joint->legacy fallback rates and extract non-optimal solver cases."""
    summary_rows: list[dict[str, Any]] = []
    fallback_cases: list[dict[str, Any]] = []
    non_optimal_csv_cases: list[dict[str, Any]] = []

    def add_group(
        dataset: str,
        subset: str,
        rows: list[dict[str, str]],
        status_col: str = "status",
    ) -> None:
        ok_rows = [r for r in rows if r.get(status_col, "ok") == "ok"]
        fb_rows = [
            r
            for r in ok_rows
            if r.get("seam_method_used", "").strip() not in ("", "joint")
        ]
        n_ok = len(ok_rows)
        n_fb = len(fb_rows)
        summary_rows.append(
            {
                "dataset": dataset,
                "subset": subset,
                "n_completed": n_ok,
                "n_fallback_legacy": n_fb,
                "fallback_rate_pct": (100.0 * n_fb / n_ok) if n_ok else 0.0,
            }
        )
        if subset in (
            "all_synthetic_132",
            "all_real_83",
            "ablation_full_40",
            "scaling_merged_ok",
            "scaling_sparse_ok",
        ):
            for r in fb_rows:
                fallback_cases.append(
                    {
                        "dataset": dataset,
                        "case_id": r["case_id"],
                        "family": r.get("family", ""),
                        "nodes": r.get("nodes", ""),
                        "edges": r.get("edges", ""),
                        "seam_method_used": r.get("seam_method_used", ""),
                        "geometric_crossings": r.get("geometric_crossings", ""),
                        "x_seam_edges": r.get("x_seam_edges", ""),
                        "y_seam_edges": r.get("y_seam_edges", ""),
                    }
                )

    # Synthetic 132
    synth_torus = [r for r in _read_csv(SYNTH_CSV) if r["method"] == "torus"]
    add_group("synthetic", "all_synthetic_132", synth_torus)
    add_group(
        "synthetic",
        "main_100",
        [r for r in synth_torus if r["cohort"] == "main"],
    )
    add_group(
        "synthetic",
        "cycle_control_32",
        [r for r in synth_torus if r["cohort"] == "cycle_control"],
    )
    for fam in sorted({r["family"] for r in synth_torus}):
        add_group(
            "synthetic",
            f"family_{fam}",
            [r for r in synth_torus if r["family"] == fam],
        )

    for r in synth_torus:
        if r.get("solver_optimal") != "True":
            non_optimal_csv_cases.append({"dataset": "synthetic", **r})

    # Real 83
    real_torus = [r for r in _read_csv(REAL_CSV) if r["method"] == "torus"]
    add_group("real", "all_real_83", real_torus)
    for cat in ("cyclic", "dag"):
        add_group(
            "real", f"category_{cat}", [r for r in real_torus if r["category"] == cat]
        )
    for r in real_torus:
        if r.get("solver_optimal") != "True":
            non_optimal_csv_cases.append({"dataset": "real", **r})

    # Ablation 40
    abl_rows = _read_csv(ABLATION_CSV)
    add_group(
        "ablation", "ablation_full_40", [r for r in abl_rows if r["variant"] == "full"]
    )
    for var in sorted({r["variant"] for r in abl_rows}):
        if var == "full":
            continue
        add_group(
            "ablation", f"variant_{var}", [r for r in abl_rows if r["variant"] == var]
        )

    # Supplements B, D, Scaling
    if BALANCE_CSV.exists():
        bal_diff = [r for r in _read_csv(BALANCE_CSV) if r["variant"] == "diff"]
        add_group("balance_supplement", "diff_40", bal_diff)
    if COORDS_CSV.exists():
        coord_unsplit = [
            r
            for r in _read_csv(COORDS_CSV)
            if r["method"] == "brandes_koepf_blocks_unsplit"
        ]
        add_group("coords_supplement", "unsplit_bbk_40", coord_unsplit)
    if SCALING_MERGED_CSV.exists():
        add_group(
            "scaling_merged",
            "scaling_merged_ok",
            _read_csv(SCALING_MERGED_CSV),
            status_col="torus_status",
        )
    if SCALING_SPARSE_CSV.exists():
        add_group(
            "scaling_sparse",
            "scaling_sparse_ok",
            _read_csv(SCALING_SPARSE_CSV),
            status_col="torus_status",
        )

    return summary_rows, fallback_cases, non_optimal_csv_cases


def diagnose_non_optimal_case(
    case_id: str,
    *,
    local_license: bool = False,
) -> dict[str, Any]:
    """Re-solve Step 1 and Step 2 for a non-optimal synthetic case to capture MIP gap and status."""
    from gurobipy import GRB
    from torus_layout.layering import minimize_wraps, router as layering_router
    from torus_layout.layering.balance.diff import optimize_diff
    from torus_layout.layering.lib import solver as solver_lib
    from torus_layout.models import Edge, Graph, Weights

    target_record: dict[str, Any] | None = None
    with SYNTH_INPUTS.open(encoding="utf-8") as f:
        for line in f:
            rec = json.loads(line)
            if rec["id"] == case_id:
                target_record = rec
                break
    if target_record is None:
        raise ValueError(f"Case {case_id!r} not found in {SYNTH_INPUTS}")

    graph = Graph(
        tuple(target_record["graph"]["nodes"]),
        tuple(map(tuple, target_record["graph"]["edges"])),
    )

    def _run_with_limit(time_limit: float) -> dict[str, Any]:
        step1_calls: list[dict[str, Any]] = []
        step2_calls: list[dict[str, Any]] = []

        def tracked_optimize(model: Any) -> None:
            model.Params.TimeLimit = time_limit
            model.Params.Threads = 1
            model.Params.Seed = 0
            model.Params.MIPGap = 0
            model.optimize()
            entry = {
                "model_name": model.ModelName,
                "status": int(model.Status),
                "status_name": {
                    GRB.OPTIMAL: "OPTIMAL",
                    GRB.TIME_LIMIT: "TIME_LIMIT",
                    GRB.SUBOPTIMAL: "SUBOPTIMAL",
                }.get(int(model.Status), str(int(model.Status))),
                "sol_count": int(model.SolCount),
                "runtime": float(model.Runtime),
                "node_count": float(model.NodeCount),
                "num_vars": int(model.NumVars),
                "num_constrs": int(model.NumConstrs),
                "num_bin_vars": int(model.NumBinVars),
                "num_int_vars": int(model.NumIntVars),
                "obj_val": float(model.ObjVal) if model.SolCount > 0 else None,
                "obj_bound": float(model.ObjBound) if model.IsMIP else None,
                "mip_gap": float(model.MIPGap)
                if (model.IsMIP and model.SolCount > 0)
                else None,
            }
            if model.ModelName.startswith("Torus_Balance_"):
                step2_calls.append(entry)
            else:
                step1_calls.append(entry)

        with ExitStack() as stack:
            if local_license:
                stack.enter_context(solver_lib.use_local_license(True))
            stack.enter_context(
                patch.object(minimize_wraps, "optimize", tracked_optimize)
            )
            import torus_layout.layering.balance.diff as diff_mod

            stack.enter_context(patch.object(diff_mod, "optimize", tracked_optimize))
            search = layering_router.find_minimum_configuration(graph)
            assert search.layer_count is not None and search.torus_count is not None
            edges = list(set(graph.edges))
            weights: Weights = {e: 1.0 for e in edges}
            spans: dict[Edge, int] = {e: 1 for e in edges}
            assignment = optimize_diff(
                list(graph.nodes),
                edges,
                search.torus_count,
                search.layer_count,
                weights,
                spans,
                initial_assignment=search.initial_assignment,
            )
        return {
            "time_limit_seconds": time_limit,
            "layer_count": search.layer_count,
            "torus_count": search.torus_count,
            "step1_calls": len(step1_calls),
            "step1_all_optimal": all(c["status"] == GRB.OPTIMAL for c in step1_calls),
            "step1_max_runtime": max((c["runtime"] for c in step1_calls), default=0.0),
            "step2_status": step2_calls[0] if step2_calls else None,
            "assignment_status": assignment.solver_status,
        }

    run_10s = _run_with_limit(10.0)
    run_60s = _run_with_limit(60.0)
    return {
        "case_id": case_id,
        "nodes": len(graph.nodes),
        "edges": len(graph.edges),
        "run_10s": run_10s,
        "run_60s": run_60s,
    }


def compute_sifting_scaling() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Analyze |V union B| vs Global Sifting runtime scaling."""
    merged = [r for r in _read_csv(SCALING_MERGED_CSV) if r.get("torus_status") == "ok"]
    sparse = [r for r in _read_csv(SCALING_SPARSE_CSV) if r.get("torus_status") == "ok"]

    def _to_records(rows: list[dict[str, str]], source: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for r in rows:
            nodes = int(float(r["nodes"]))
            dummy = int(float(r["dummy_nodes"]))
            segments = int(float(r["segments"]))
            sifting_s = float(r["sifting_seconds"])
            total_s = float(r["total_torus_seconds"])
            out.append(
                {
                    "source": source,
                    "case_id": r["case_id"],
                    "family": r["family"],
                    "nodes": nodes,
                    "edges": int(float(r["edges"])),
                    "model_layers": int(float(r["model_layers"])),
                    "dummy_nodes": dummy,
                    "v_plus_b": nodes + dummy,
                    "segments": segments,
                    "max_layer_width": int(float(r["max_layer_width"])),
                    "sifting_seconds": sifting_s,
                    "total_torus_seconds": total_s,
                    "sifting_share": sifting_s / total_s if total_s > 0 else math.nan,
                }
            )
        return out

    merged_recs = _to_records(merged, "merged_generic")
    sparse_recs = _to_records(sparse, "sparse_large")
    combined_by_id: dict[str, dict[str, Any]] = {}
    for rec in merged_recs + sparse_recs:
        combined_by_id[f"{rec['source']}:{rec['case_id']}"] = rec
    all_recs = list(combined_by_id.values())

    subsets: list[tuple[str, list[dict[str, Any]]]] = [
        ("merged_all", merged_recs),
        *[
            (f"merged_{fam}", [r for r in merged_recs if r["family"] == fam])
            for fam in ("ws_ring", "scc_chain", "random", "dag")
        ],
        ("sparse_large_all", sparse_recs),
        *[
            (f"sparse_{fam}", [r for r in sparse_recs if r["family"] == fam])
            for fam in ("ws_ring_p000", "ws_ring_p005", "ws_ring_p015")
        ],
        ("combined_all", all_recs),
    ]

    summary_rows: list[dict[str, Any]] = []
    for name, recs in subsets:
        vb = [float(r["v_plus_b"]) for r in recs]
        dum = [float(r["dummy_nodes"]) for r in recs]
        seg = [float(r["segments"]) for r in recs]
        vb_seg = [float(r["v_plus_b"]) * float(r["segments"]) for r in recs]
        st = [float(r["sifting_seconds"]) for r in recs]
        shares = [float(r["sifting_share"]) for r in recs]

        fit_vb = fit_power_law(vb, st)
        fit_dum = fit_power_law(dum, st)
        fit_seg = fit_power_law(seg, st)
        fit_vb_seg = fit_power_law(vb_seg, st)
        share_s = summarize_distribution(shares)

        summary_rows.append(
            {
                "subset": name,
                "n": fit_vb["n"],
                "v_plus_b_min": min(vb) if vb else math.nan,
                "v_plus_b_max": max(vb) if vb else math.nan,
                "sifting_min_s": min(st) if st else math.nan,
                "sifting_max_s": max(st) if st else math.nan,
                "sifting_share_median": share_s["median"],
                "sifting_share_iqr": share_s["iqr"],
                "pearson_r_vb": fit_vb["pearson_r"],
                "spearman_rho_vb": fit_vb["spearman_rho"],
                "slope_alpha_vb": fit_vb["slope_alpha"],
                "slope_ci95_low_vb": fit_vb["slope_ci95_low"],
                "slope_ci95_high_vb": fit_vb["slope_ci95_high"],
                "r_squared_vb": fit_vb["r_squared"],
                "slope_alpha_dummy": fit_dum["slope_alpha"],
                "r_squared_dummy": fit_dum["r_squared"],
                "slope_alpha_segments": fit_seg["slope_alpha"],
                "r_squared_segments": fit_seg["r_squared"],
                "slope_alpha_vb_x_seg": fit_vb_seg["slope_alpha"],
                "r_squared_vb_x_seg": fit_vb_seg["r_squared"],
            }
        )

    return all_recs, {"subsets": summary_rows}


def _plot_diagnostics(
    out_dir: Path,
    scaling_recs: list[dict[str, Any]],
    scaling_summary: dict[str, Any],
    rev_pairs: list[dict[str, Any]],
) -> None:
    apply_ieee_style()

    # 1. Sifting scaling log-log plot
    fig, ax = plt.subplots(figsize=(5.2, 3.6))
    palette = {
        "ws_ring": ("#0072B2", "o", "Generic ws_ring"),
        "scc_chain": ("#D55E00", "s", "Generic scc_chain"),
        "random": ("#CC79A7", "^", "Generic random"),
        "dag": ("#56B4E9", "D", "Generic dag"),
        "ws_ring_p000": ("#009E73", "P", "Sparse WS (p=0.0)"),
        "ws_ring_p005": ("#E69F00", "X", "Sparse WS (p=0.05)"),
        "ws_ring_p015": ("#666666", "*", "Sparse WS (p=0.15)"),
    }
    for fam, (col, marker, label) in palette.items():
        pts = [r for r in scaling_recs if r["family"] == fam]
        if not pts:
            continue
        ax.scatter(
            [r["v_plus_b"] for r in pts],
            [r["sifting_seconds"] for r in pts],
            c=col,
            marker=marker,
            s=22,
            alpha=0.85,
            label=label,
        )
    merged_fit = next(
        s for s in scaling_summary["subsets"] if s["subset"] == "merged_all"
    )
    sparse_fit = next(
        s for s in scaling_summary["subsets"] if s["subset"] == "sparse_large_all"
    )
    m_pts = [r for r in scaling_recs if r["source"] == "merged_generic"]
    s_pts = [r for r in scaling_recs if r["source"] == "sparse_large"]
    for pts, fit, col, ls, name in (
        (m_pts, merged_fit, "#111111", "--", "Generic fit"),
        (s_pts, sparse_fit, "#009E73", ":", "Sparse WS fit"),
    ):
        xs = np.array([float(r["v_plus_b"]) for r in pts])
        ys = np.array([float(r["sifting_seconds"]) for r in pts])
        lr = stats.linregress(np.log10(xs), np.log10(ys))
        x_grid = np.geomspace(xs.min(), xs.max(), 100)
        y_grid = 10 ** (float(lr.intercept) + float(lr.slope) * np.log10(x_grid))  # type: ignore[attr-defined]
        ax.plot(
            x_grid,
            y_grid,
            color=col,
            linestyle=ls,
            linewidth=1.2,
            label=f"{name}: alpha={fit['slope_alpha_vb']:.2f}, R2={fit['r_squared_vb']:.2f}",
        )
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel(r"$|V \cup B|$ (original + dummy vertices)")
    ax.set_ylabel("Step 3 Global Sifting time (s)")
    ax.set_title(r"Global Sifting Time Scaling vs. $|V \cup B|$")
    ax.legend(loc="lower right", fontsize=6.0, frameon=True, ncol=2)
    fig.tight_layout()
    fig.savefig(out_dir / "fig_sifting_scaling.png", dpi=220)
    plt.close(fig)

    # 2. Reverse edges vs Seam crossings plot
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(6.8, 3.1))
    synth_pos = [
        r
        for r in rev_pairs
        if r["dataset"] == "synthetic"
        and r["subset"] == "all_main"
        and int(r["rev_dot"]) > 0
    ]
    real_pos = [
        r
        for r in rev_pairs
        if r["dataset"] == "real" and r["subset"] == "all" and int(r["rev_dot"]) > 0
    ]
    ax1.scatter(
        [int(r["rev_dot"]) for r in synth_pos],
        [int(r["xy_seam"]) for r in synth_pos],
        c="#0072B2",
        s=18,
        alpha=0.7,
        label=f"Synthetic main (n={len(synth_pos)} rev>0)",
    )
    ax1.scatter(
        [int(r["rev_dot"]) for r in real_pos],
        [int(r["xy_seam"]) for r in real_pos],
        c="#D55E00",
        marker="^",
        s=22,
        alpha=0.8,
        label=f"Real cyclic (n={len(real_pos)} rev>0)",
    )
    max_val = max(
        [int(r["rev_dot"]) for r in synth_pos + real_pos]
        + [int(r["xy_seam"]) for r in synth_pos + real_pos],
        default=10,
    )
    ax1.plot([0, max_val], [0, max_val], "k--", linewidth=0.9, label="1:1 line")
    ax1.set_xlabel("dot reversed edges")
    ax1.set_ylabel("Torus X-seam + Y-seam edges")
    ax1.set_title("Paired Tradeoff: Reversals vs. Seam Crossings")
    ax1.legend(loc="upper left", fontsize=6.5)

    ratios_synth = [float(r["xy_per_rev_dot"]) for r in synth_pos]
    ratios_real = [float(r["xy_per_rev_dot"]) for r in real_pos]
    ax2.boxplot(
        [ratios_synth, ratios_real],
        tick_labels=["Synthetic\n(rev>0)", "Real\n(rev>0)"],
        showfliers=True,
        medianprops={"color": "#D55E00", "linewidth": 1.5},
    )
    ax2.axhline(1.0, color="#444444", linestyle="--", linewidth=0.8)
    ax2.set_ylabel("(X-seam + Y-seam) / dot reversed edges")
    ax2.set_title("Seam Crossings per Eliminated Reversal")
    fig.tight_layout()
    fig.savefig(out_dir / "fig_reverse_vs_seam.png", dpi=220)
    plt.close(fig)


def _write_summary_markdown(
    out_dir: Path,
    dist_rows: list[dict[str, Any]],
    test_rows: list[dict[str, Any]],
    rev_summary: list[dict[str, Any]],
    fb_summary: list[dict[str, Any]],
    fb_cases: list[dict[str, Any]],
    non_opt_diag: dict[str, Any] | None,
    scaling_summary: dict[str, Any],
) -> None:
    lines: list[str] = [
        "# 論文用追加統計・トレードオフ・フォールバック・スケーリング解析サマリー",
        "",
        "## 1. 主要比較の Wilcoxon 符号順位検定（Holm–Bonferroni 補正）と効果量",
        "",
        "| Dataset | Subset | Metric | Left vs Right | n | Left Med (IQR) | Right Med (IQR) | p_raw | p_holm | r | Cliff's delta |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    dist_lookup = {
        (r["dataset"], r["subset"], r["group_val"], r["metric"]): r for r in dist_rows
    }
    key_subsets = {
        ("synthetic", "all_main"),
        ("synthetic", "ws_ring"),
        ("synthetic", "ws_random"),
        ("synthetic", "scc_chain"),
        ("synthetic", "random"),
        ("synthetic", "dag"),
        ("real", "cyclic"),
        ("real", "dag"),
        ("real", "all"),
        ("ablation", "all"),
    }
    key_metrics = {
        "geometric_crossings",
        "bends",
        "reverse_direction_edges",
        "y_seam_edges",
    }
    for t in test_rows:
        if (t["dataset"], t["subset"]) not in key_subsets:
            continue
        if t["metric"] not in key_metrics:
            continue
        ld = dist_lookup.get(
            (t["dataset"], t["subset"], t["left_group"], t["metric"]), {}
        )
        rd = dist_lookup.get(
            (t["dataset"], t["subset"], t["right_group"], t["metric"]), {}
        )
        l_str = f"{ld.get('median', math.nan):.2f} ({ld.get('iqr', math.nan):.2f})"
        r_str = f"{rd.get('median', math.nan):.2f} ({rd.get('iqr', math.nan):.2f})"
        lines.append(
            f"| {t['dataset']} | {t['subset']} | {t['metric']} | "
            f"{t['left_group']} vs {t['right_group']} | {t['n_total']} | "
            f"{l_str} | {r_str} | {t['p_raw']:.3e} | {t['p_holm']:.3e} | "
            f"{t['effect_r']:.3f} | {t['cliffs_delta']:.3f} |"
        )

    lines.extend(
        [
            "",
            "## 2. 逆行辺排除 vs 境界通過の直接トレードオフ",
            "",
            "| Dataset | Subset | n_pos_rev | Rev(dot) Med | X+Y Seam Med | X/Rev Med (IQR) | Y/Rev Med (IQR) | (X+Y)/Rev Med (IQR) | Pooled (X+Y)/Rev |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for r in rev_summary:
        lines.append(
            f"| {r['dataset']} | {r['subset']} | {r['n_pos_rev_dot']}/{r['n_total']} | "
            f"{r['rev_dot_median']:.1f} | {r['xy_seam_median_pos']:.1f} | "
            f"{r['x_per_rev_median']:.2f} ({r['x_per_rev_iqr']:.2f}) | "
            f"{r['y_per_rev_median']:.2f} ({r['y_per_rev_iqr']:.2f}) | "
            f"{r['xy_per_rev_median']:.2f} ({r['xy_per_rev_iqr']:.2f}) | "
            f"{r['pooled_xy_per_rev']:.3f} |"
        )

    lines.extend(
        [
            "",
            "## 3. 全データでの joint -> legacy フォールバック率",
            "",
            "| Dataset | Subset | Completed | Legacy Fallback | Rate (%) |",
            "| --- | --- | ---: | ---: | ---: |",
        ]
    )
    for r in fb_summary:
        lines.append(
            f"| {r['dataset']} | {r['subset']} | {r['n_completed']} | "
            f"{r['n_fallback_legacy']} | {r['fallback_rate_pct']:.2f}% |"
        )

    if fb_cases:
        lines.extend(["", "### フォールバック発生ケース一覧", ""])
        for c in fb_cases:
            lines.append(
                f"- `{c['dataset']}` / `{c['case_id']}` (V={c['nodes']}, E={c['edges']}): "
                f"seam={c['seam_method_used']}, cross={c['geometric_crossings']}, "
                f"X={c['x_seam_edges']}, Y={c['y_seam_edges']}"
            )

    lines.extend(["", "## 4. 合成 132 件の最適未確定 1/132 件診断", ""])
    if non_opt_diag is None:
        lines.append("- `--skip-gurobi-diagnose` 指定により未再求解。")
    else:
        r10 = non_opt_diag["run_10s"]
        r60 = non_opt_diag["run_60s"]
        s2_10 = r10["step2_status"]
        s2_60 = r60["step2_status"]
        lines.extend(
            [
                f"- 該当グラフ: `{non_opt_diag['case_id']}` (V={non_opt_diag['nodes']}, E={non_opt_diag['edges']}, L={r10['layer_count']}, T={r10['torus_count']})",
                f"- Step 1 (`find_minimum_configuration`): CSV 上 `step1_optimal=True`（採用解 `L={r10['layer_count']}, T={r10['torus_count']}` は最適確定；二分探索の途中プローブ {r10['step1_calls']} 回の中に 10s 到達あり、最大 {r10['step1_max_runtime']:.3f}s）",
                f"- Step 2 (`Torus_Balance_Diff`, 10s 上限): CSV 上 `step2_optimal=False`。status={s2_10['status_name']}, runtime={s2_10['runtime']:.3f}s, ObjVal={s2_10['obj_val']:.2f}, ObjBound={s2_10['obj_bound']:.2f}, MIPGap={s2_10['mip_gap'] * 100:.2f}%, nodes={int(s2_10['node_count'])}",
                f"- Step 2 (参考 60s 上限): status={s2_60['status_name']}, runtime={s2_60['runtime']:.3f}s, ObjVal={s2_60['obj_val']:.2f}, ObjBound={s2_60['obj_bound']:.2f}, MIPGap={s2_60['mip_gap'] * 100:.2f}%, nodes={int(s2_60['node_count'])}（10s 時点で既に最適目的値 {s2_10['obj_val']:.0f} に到達済み）",
            ]
        )

    lines.extend(
        [
            "",
            "## 5. |V ∪ B| 対 Global Sifting 計算時間のスケーリング",
            "",
            "| Subset | n | |V ∪ B| range | Sifting (s) range | Share Med (IQR) | Pearson r | Spearman rho | alpha (95% CI) | R^2 (|V∪B|) | R^2 (|V∪B|*seg) |",
            "| --- | ---: | --- | --- | --- | ---: | ---: | --- | ---: | ---: |",
        ]
    )
    for s in scaling_summary["subsets"]:
        lines.append(
            f"| {s['subset']} | {s['n']} | {int(s['v_plus_b_min'])}..{int(s['v_plus_b_max'])} | "
            f"{s['sifting_min_s']:.4f}..{s['sifting_max_s']:.2f} | "
            f"{s['sifting_share_median']:.3f} ({s['sifting_share_iqr']:.3f}) | "
            f"{s['pearson_r_vb']:.3f} | {s['spearman_rho_vb']:.3f} | "
            f"{s['slope_alpha_vb']:.2f} [{s['slope_ci95_low_vb']:.2f}, {s['slope_ci95_high_vb']:.2f}] | "
            f"{s['r_squared_vb']:.3f} | {s['r_squared_vb_x_seg']:.3f} |"
        )

    (out_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--skip-gurobi-diagnose",
        action="store_true",
        help="Skip re-solving random-50-4-1003 with Gurobi",
    )
    parser.add_argument(
        "--reuse-diagnosis",
        action="store_true",
        help="Reuse existing non_optimal_diagnosis.json if present",
    )
    parser.add_argument("--local-license", action="store_true")
    args = parser.parse_args()

    out_dir: Path = args.output
    out_dir.mkdir(parents=True, exist_ok=True)

    dist_rows, test_rows = compute_distributions_and_wilcoxon()
    if dist_rows:
        _write_csv(out_dir / "distributions.csv", list(dist_rows[0].keys()), dist_rows)
    if test_rows:
        _write_csv(out_dir / "wilcoxon_tests.csv", list(test_rows[0].keys()), test_rows)

    rev_summary, rev_pairs = compute_reverse_vs_seam()
    if rev_summary:
        _write_csv(
            out_dir / "reverse_vs_seam_tradeoff.csv",
            list(rev_summary[0].keys()),
            rev_summary,
        )
    if rev_pairs:
        _write_csv(
            out_dir / "reverse_vs_seam_pairs.csv",
            list(rev_pairs[0].keys()),
            rev_pairs,
        )

    fb_summary, fb_cases, non_opt_csv = compute_fallback_and_non_optimal()
    if fb_summary:
        _write_csv(
            out_dir / "fallback_summary.csv",
            list(fb_summary[0].keys()),
            fb_summary,
        )
    if fb_cases:
        _write_csv(
            out_dir / "fallback_cases.csv",
            list(fb_cases[0].keys()),
            fb_cases,
        )

    non_opt_diag: dict[str, Any] | None = None
    diag_path = out_dir / "non_optimal_diagnosis.json"
    if args.reuse_diagnosis and diag_path.exists():
        non_opt_diag = json.loads(diag_path.read_text(encoding="utf-8"))["diagnosis"]
    elif not args.skip_gurobi_diagnose and non_opt_csv:
        non_opt_diag = diagnose_non_optimal_case(
            non_opt_csv[0]["case_id"], local_license=args.local_license
        )
        diag_path.write_text(
            json.dumps(
                {"csv_non_optimal": non_opt_csv, "diagnosis": non_opt_diag},
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

    scaling_recs, scaling_summary = compute_sifting_scaling()
    if scaling_recs:
        _write_csv(
            out_dir / "sifting_scaling_points.csv",
            list(scaling_recs[0].keys()),
            scaling_recs,
        )
    _write_csv(
        out_dir / "sifting_scaling_analysis.csv",
        list(scaling_summary["subsets"][0].keys()),
        scaling_summary["subsets"],
    )
    (out_dir / "sifting_scaling_summary.json").write_text(
        json.dumps(scaling_summary, indent=2) + "\n", encoding="utf-8"
    )

    _plot_diagnostics(out_dir, scaling_recs, scaling_summary, rev_pairs)
    _write_summary_markdown(
        out_dir,
        dist_rows,
        test_rows,
        rev_summary,
        fb_summary,
        fb_cases,
        non_opt_diag,
        scaling_summary,
    )
    print(f"Wrote paper statistics and diagnostics to {out_dir}")


if __name__ == "__main__":
    main()

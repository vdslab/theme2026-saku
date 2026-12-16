"""Statistical analysis for the n <= 300 graph suitability experiment."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
from random import Random
from statistics import median
from typing import Any, cast

from scipy.stats import spearmanr


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _bootstrap_median_ci(
    values: list[float], *, n_boot: int = 400, seed: int = 42
) -> tuple[float | None, float | None, float | None]:
    if not values:
        return None, None, None
    med = float(median(values))
    if len(values) == 1:
        return med, med, med
    rng = Random(seed)
    n = len(values)
    boots = sorted(
        float(median([values[rng.randrange(n)] for _ in range(n)]))
        for _ in range(n_boot)
    )
    lo = boots[int(0.025 * n_boot)]
    hi = boots[min(n_boot - 1, int(0.975 * n_boot))]
    return med, lo, hi


def _percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    pos = q * (len(s) - 1)
    lo = int(pos)
    hi = min(len(s) - 1, lo + 1)
    frac = pos - lo
    return s[lo] * (1.0 - frac) + s[hi] * frac


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fieldnames: list[str] = []
    seen: set[str] = set()
    for r in rows:
        for k in r:
            if k not in seen:
                seen.add(k)
                fieldnames.append(k)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _fmt(val: float | None, digits: int = 4) -> str:
    if val is None:
        return ""
    return f"{val:.{digits}f}"


def _wtl(torus_vals: list[float], base_vals: list[float]) -> tuple[int, int, int]:
    win = sum(1 for a, b in zip(torus_vals, base_vals) if a < b - 1e-9)
    tie = sum(1 for a, b in zip(torus_vals, base_vals) if abs(a - b) <= 1e-9)
    loss = sum(1 for a, b in zip(torus_vals, base_vals) if a > b + 1e-9)
    return win, tie, loss


def analyze(out_dir: Path) -> None:
    inputs = {c["case_id"]: c for c in _load_jsonl(out_dir / "inputs.jsonl")}
    rows = _load_jsonl(out_dir / "rows.jsonl")

    by_case_method: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for r in rows:
        by_case_method[r["case_id"]][r["method"]] = r

    # 1. completion_summary.csv
    comp_groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        comp_groups[(r["tier"], r["family"], r["method"])].append(r)
    comp_rows: list[dict[str, Any]] = []
    for (tier, family, method), grp in sorted(comp_groups.items()):
        st = Counter(r["status"] for r in grp)
        opt_cnt = sum(1 for r in grp if r["status"] == "ok" and r.get("solver_optimal"))
        comp_rows.append(
            {
                "tier": tier,
                "family": family,
                "method": method,
                "total": len(grp),
                "ok": st.get("ok", 0),
                "ok_rate": round(st.get("ok", 0) / len(grp), 4) if grp else 0.0,
                "solver_optimal": opt_cnt,
                "timeout": st.get("timeout", 0),
                "no_solution": st.get("no_solution", 0),
                "error": st.get("error", 0),
                "skipped_large_n": st.get("skipped_large_n", 0),
            }
        )
    _write_csv(out_dir / "completion_summary.csv", comp_rows)

    # 2. paired_by_family.csv
    paired_metrics = [
        "used_layers",
        "mean_length_in_layer_pitch",
        "max_length_in_layer_pitch",
        "mean_length_per_frame_diagonal",
        "edge_length_cv",
        "edge_length_max_over_median",
        "bends_per_edge",
        "geometric_crossings",
        "crossings_per_edge",
    ]
    families_all = sorted({c["family"] for c in inputs.values()})
    paired_rows: list[dict[str, Any]] = []
    for subset_name, only_opt in (("all_ok", False), ("optimal_only", True)):
        for baseline in ("dot", "radial"):
            for family in families_all:
                pairs = []
                for cid, methods in by_case_method.items():
                    if inputs[cid]["family"] != family:
                        continue
                    t = methods.get("torus")
                    b = methods.get(baseline)
                    if not t or not b or t["status"] != "ok" or b["status"] != "ok":
                        continue
                    if only_opt and not t.get("solver_optimal"):
                        continue
                    pairs.append((cid, t, b))
                if not pairs:
                    continue
                rec: dict[str, Any] = {
                    "subset": subset_name,
                    "baseline": baseline,
                    "family": family,
                    "n_pairs": len(pairs),
                    "torus_rev_zero_rate": round(
                        sum(1 for _, t, _ in pairs if t["reverse_direction_edges"] == 0)
                        / len(pairs),
                        4,
                    ),
                    "baseline_median_rev_frac": round(
                        median([b["reverse_direction_fraction"] for _, _, b in pairs]),
                        4,
                    ),
                    "torus_median_x_seam_frac": round(
                        median([t["x_seam_fraction"] for _, t, _ in pairs]), 4
                    ),
                    "torus_median_y_seam_frac": round(
                        median([t["y_seam_fraction"] for _, t, _ in pairs]), 4
                    ),
                }
                for m_name in paired_metrics:
                    t_vals = [
                        float(t[m_name])
                        for _, t, b in pairs
                        if t.get(m_name) is not None and b.get(m_name) is not None
                    ]
                    b_vals = [
                        float(b[m_name])
                        for _, t, b in pairs
                        if t.get(m_name) is not None and b.get(m_name) is not None
                    ]
                    ratios = [tv / bv for tv, bv in zip(t_vals, b_vals) if bv > 0]
                    diffs = [tv - bv for tv, bv in zip(t_vals, b_vals)]
                    rmed, rlo, rhi = _bootstrap_median_ci(ratios)
                    dmed, _, _ = _bootstrap_median_ci(diffs)
                    w, tie, loss = _wtl(t_vals, b_vals)
                    rec[f"{m_name}_torus_med"] = _fmt(
                        float(median(t_vals)) if t_vals else None
                    )
                    rec[f"{m_name}_base_med"] = _fmt(
                        float(median(b_vals)) if b_vals else None
                    )
                    rec[f"{m_name}_ratio_med"] = _fmt(rmed)
                    rec[f"{m_name}_ratio_ci95"] = (
                        f"[{_fmt(rlo, 3)},{_fmt(rhi, 3)}]" if rmed is not None else ""
                    )
                    rec[f"{m_name}_diff_med"] = _fmt(dmed)
                    rec[f"{m_name}_wtl"] = f"{w}/{tie}/{loss}"
                paired_rows.append(rec)
    _write_csv(out_dir / "paired_by_family.csv", paired_rows)

    # 3. scaling_by_size.csv
    sizes = sorted({c["n"] for c in inputs.values()})
    scaling_rows: list[dict[str, Any]] = []
    for n_val in sizes:
        cids = [cid for cid, c in inputs.items() if c["n"] == n_val]
        t_ok = [
            by_case_method[cid]["torus"]
            for cid in cids
            if by_case_method.get(cid, {}).get("torus", {}).get("status") == "ok"
        ]
        d_ok = [
            by_case_method[cid]["dot"]
            for cid in cids
            if by_case_method.get(cid, {}).get("dot", {}).get("status") == "ok"
        ]
        r_ok = [
            by_case_method[cid]["radial"]
            for cid in cids
            if by_case_method.get(cid, {}).get("radial", {}).get("status") == "ok"
        ]
        t_opt = [r for r in t_ok if r.get("solver_optimal")]
        td_pairs = [
            (by_case_method[cid]["torus"], by_case_method[cid]["dot"])
            for cid in cids
            if by_case_method.get(cid, {}).get("torus", {}).get("status") == "ok"
            and by_case_method.get(cid, {}).get("dot", {}).get("status") == "ok"
        ]
        scaling_rows.append(
            {
                "n": n_val,
                "total": len(cids),
                "torus_ok": len(t_ok),
                "torus_optimal": len(t_opt),
                "dot_ok": len(d_ok),
                "radial_ok": len(r_ok),
                "torus_layout_med_s": _fmt(
                    float(median([r["layout_seconds"] for r in t_ok])) if t_ok else None
                ),
                "torus_layout_p90_s": _fmt(
                    _percentile([r["layout_seconds"] for r in t_ok], 0.90)
                ),
                "search_med_s": _fmt(
                    float(median([r["search_seconds"] for r in t_ok])) if t_ok else None
                ),
                "balance_med_s": _fmt(
                    float(median([r["balance_seconds"] for r in t_ok]))
                    if t_ok
                    else None
                ),
                "crossing_med_s": _fmt(
                    float(median([r["crossing_seconds"] for r in t_ok]))
                    if t_ok
                    else None
                ),
                "coord_med_s": _fmt(
                    float(median([r["coordinate_seconds"] for r in t_ok]))
                    if t_ok
                    else None
                ),
                "dot_med_s": _fmt(
                    float(median([r["layout_seconds"] for r in d_ok])) if d_ok else None
                ),
                "layer_ratio_med": _fmt(
                    float(
                        median(
                            [
                                t["used_layers"] / d["used_layers"]
                                for t, d in td_pairs
                                if d["used_layers"] > 0
                            ]
                        )
                    )
                    if td_pairs
                    else None
                ),
                "pitch_len_ratio_med": _fmt(
                    float(
                        median(
                            [
                                t["mean_length_in_layer_pitch"]
                                / d["mean_length_in_layer_pitch"]
                                for t, d in td_pairs
                                if d["mean_length_in_layer_pitch"] > 0
                            ]
                        )
                    )
                    if td_pairs
                    else None
                ),
                "crossings_ratio_med": _fmt(
                    float(
                        median(
                            [
                                t["geometric_crossings"] / d["geometric_crossings"]
                                for t, d in td_pairs
                                if d["geometric_crossings"] > 0
                            ]
                        )
                    )
                    if any(d["geometric_crossings"] > 0 for _, d in td_pairs)
                    else None
                ),
            }
        )
    _write_csv(out_dir / "scaling_by_size.csv", scaling_rows)

    # 4. hypothesis_layer_folding.csv (RQ1)
    fold_rows: list[dict[str, Any]] = []
    # Sweep fold feedback
    fb_groups: dict[int, list[tuple[dict, dict]]] = defaultdict(list)
    chain_groups: dict[int, list[tuple[dict, dict]]] = defaultdict(list)
    for cid, c in inputs.items():
        t = by_case_method.get(cid, {}).get("torus")
        d = by_case_method.get(cid, {}).get("dot")
        if not t or not d or t["status"] != "ok" or d["status"] != "ok":
            continue
        if c["family"] == "sweep_fold_feedback":
            fb_groups[c["meta"]["fb_count"]].append((t, d))
        elif c["family"] == "sweep_chain_count":
            chain_groups[c["meta"]["chain_k"]].append((t, d))

    for fb_cnt, grp in sorted(fb_groups.items()):
        fold_rows.append(
            {
                "experiment": "sweep_fold_feedback",
                "param": fb_cnt,
                "n_pairs": len(grp),
                "torus_layers_med": median([t["used_layers"] for t, _ in grp]),
                "dot_layers_med": median([d["used_layers"] for _, d in grp]),
                "layer_ratio_med": round(
                    median([t["used_layers"] / d["used_layers"] for t, d in grp]), 4
                ),
                "max_cycle_wraps_med": median(
                    [t["max_planted_cycle_wraps"] for t, _ in grp]
                ),
                "rank_wraps_med": median([t["rank_wrap_edges"] for t, _ in grp]),
                "torus_max_width_med": median([t["max_layer_width"] for t, _ in grp]),
                "pitch_len_ratio_med": round(
                    median(
                        [
                            t["mean_length_in_layer_pitch"]
                            / d["mean_length_in_layer_pitch"]
                            for t, d in grp
                        ]
                    ),
                    4,
                ),
            }
        )
    for k_cnt, grp in sorted(chain_groups.items()):
        fold_rows.append(
            {
                "experiment": "sweep_chain_count",
                "param": k_cnt,
                "n_pairs": len(grp),
                "torus_layers_med": median([t["used_layers"] for t, _ in grp]),
                "dot_layers_med": median([d["used_layers"] for _, d in grp]),
                "layer_ratio_med": round(
                    median([t["used_layers"] / d["used_layers"] for t, d in grp]), 4
                ),
                "max_cycle_wraps_med": median(
                    [t["max_planted_cycle_wraps"] for t, _ in grp]
                ),
                "rank_wraps_med": median([t["rank_wrap_edges"] for t, _ in grp]),
                "torus_max_width_med": median([t["max_layer_width"] for t, _ in grp]),
                "pitch_len_ratio_med": round(
                    median(
                        [
                            t["mean_length_in_layer_pitch"]
                            / d["mean_length_in_layer_pitch"]
                            for t, d in grp
                        ]
                    ),
                    4,
                ),
            }
        )
    _write_csv(out_dir / "hypothesis_layer_folding.csv", fold_rows)

    # 5. hypothesis_edge_straightening.csv (RQ2)
    pm_groups: dict[tuple[str, str], list[tuple[dict, dict]]] = defaultdict(list)
    for cid, c in inputs.items():
        if c["family"] != "sweep_period_mismatch":
            continue
        t = by_case_method.get(cid, {}).get("torus")
        d = by_case_method.get(cid, {}).get("dot")
        if t and d and t["status"] == "ok" and d["status"] == "ok":
            pm_groups[(c["meta"]["topology"], c["meta"]["pattern"])].append((t, d))
    pm_rows: list[dict[str, Any]] = []
    for (topo, pat), grp in sorted(pm_groups.items()):
        pm_rows.append(
            {
                "topology": topo,
                "pattern": pat,
                "n_pairs": len(grp),
                "torus_layers_med": median([t["used_layers"] for t, _ in grp]),
                "dot_layers_med": median([d["used_layers"] for _, d in grp]),
                "torus_pitch_len_med": round(
                    median([t["mean_length_in_layer_pitch"] for t, _ in grp]), 4
                ),
                "dot_pitch_len_med": round(
                    median([d["mean_length_in_layer_pitch"] for _, d in grp]), 4
                ),
                "pitch_len_ratio_med": round(
                    median(
                        [
                            t["mean_length_in_layer_pitch"]
                            / d["mean_length_in_layer_pitch"]
                            for t, d in grp
                        ]
                    ),
                    4,
                ),
                "torus_max_pitch_len_med": round(
                    median([t["max_length_in_layer_pitch"] for t, _ in grp]), 4
                ),
                "dot_max_pitch_len_med": round(
                    median([d["max_length_in_layer_pitch"] for _, d in grp]), 4
                ),
                "torus_cv_med": round(median([t["edge_length_cv"] for t, _ in grp]), 4),
                "dot_cv_med": round(median([d["edge_length_cv"] for _, d in grp]), 4),
                "torus_bends_per_edge_med": round(
                    median([t["bends_per_edge"] for t, _ in grp]), 4
                ),
                "dot_bends_per_edge_med": round(
                    median([d["bends_per_edge"] for _, d in grp]), 4
                ),
                "torus_straight_frac_med": round(
                    median([t["straight_edge_fraction"] for t, _ in grp]), 4
                ),
                "dot_straight_frac_med": round(
                    median([d["straight_edge_fraction"] for _, d in grp]), 4
                ),
                "crossings_ratio_med": round(
                    median(
                        [
                            t["geometric_crossings"] / max(1, d["geometric_crossings"])
                            for t, d in grp
                        ]
                    ),
                    4,
                ),
            }
        )
    _write_csv(out_dir / "hypothesis_edge_straightening.csv", pm_rows)

    # 6. ws_orientation_paired.csv
    ws_by_skel: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for cid, c in inputs.items():
        if c["family"] in ("ws_ring", "ws_random"):
            ws_by_skel[c["skeleton_id"]][c["family"]] = c
    ws_rows: list[dict[str, Any]] = []
    for skel_id, fam_map in sorted(ws_by_skel.items()):
        if "ws_ring" not in fam_map or "ws_random" not in fam_map:
            continue
        ring_cid = fam_map["ws_ring"]["case_id"]
        rand_cid = fam_map["ws_random"]["case_id"]
        tr = by_case_method.get(ring_cid, {}).get("torus")
        dr = by_case_method.get(ring_cid, {}).get("dot")
        ta = by_case_method.get(rand_cid, {}).get("torus")
        da = by_case_method.get(rand_cid, {}).get("dot")
        if (
            tr is not None
            and dr is not None
            and ta is not None
            and da is not None
            and all(x["status"] == "ok" for x in (tr, dr, ta, da))
        ):
            ws_rows.append(
                {
                    "skeleton_id": skel_id,
                    "n": fam_map["ws_ring"]["n"],
                    "ring_torus_crossings": tr["geometric_crossings"],
                    "ring_dot_crossings": dr["geometric_crossings"],
                    "rand_torus_crossings": ta["geometric_crossings"],
                    "rand_dot_crossings": da["geometric_crossings"],
                    "ring_cross_ratio": round(
                        tr["geometric_crossings"] / max(1, dr["geometric_crossings"]), 4
                    ),
                    "rand_cross_ratio": round(
                        ta["geometric_crossings"] / max(1, da["geometric_crossings"]), 4
                    ),
                    "ring_layer_ratio": round(tr["used_layers"] / dr["used_layers"], 4),
                    "rand_layer_ratio": round(ta["used_layers"] / da["used_layers"], 4),
                    "ring_pitch_len_ratio": round(
                        tr["mean_length_in_layer_pitch"]
                        / dr["mean_length_in_layer_pitch"],
                        4,
                    ),
                    "rand_pitch_len_ratio": round(
                        ta["mean_length_in_layer_pitch"]
                        / da["mean_length_in_layer_pitch"],
                        4,
                    ),
                }
            )
    _write_csv(out_dir / "ws_orientation_paired.csv", ws_rows)

    # 7. feature_correlations.csv
    feat_names = [
        "n",
        "edge_ratio",
        "largest_scc_fraction",
        "cyclic_node_fraction",
        "condensation_dag_depth",
        "reciprocal_edge_fraction",
        "undirected_clustering",
        "mfas_fraction",
    ]
    target_names = [
        "layer_ratio",
        "pitch_len_ratio",
        "cv_ratio",
        "bends_ratio",
        "crossings_ratio",
    ]
    samples: list[dict[str, float]] = []
    for cid, c in inputs.items():
        if c["family"] == "dag":
            continue
        t = by_case_method.get(cid, {}).get("torus")
        d = by_case_method.get(cid, {}).get("dot")
        if not t or not d or t["status"] != "ok" or d["status"] != "ok":
            continue
        if d["used_layers"] <= 0 or d["mean_length_in_layer_pitch"] <= 0:
            continue
        feats = c["features"]
        samples.append(
            {
                "n": float(c["n"]),
                "edge_ratio": float(feats["edge_ratio"]),
                "largest_scc_fraction": float(feats["largest_scc_fraction"]),
                "cyclic_node_fraction": float(feats["cyclic_node_fraction"]),
                "condensation_dag_depth": float(feats["condensation_dag_depth"]),
                "reciprocal_edge_fraction": float(feats["reciprocal_edge_fraction"]),
                "undirected_clustering": float(feats["undirected_clustering"]),
                "mfas_fraction": float(t["mfas_fraction"]),
                "layer_ratio": t["used_layers"] / d["used_layers"],
                "pitch_len_ratio": t["mean_length_in_layer_pitch"]
                / d["mean_length_in_layer_pitch"],
                "cv_ratio": (
                    t["edge_length_cv"] / d["edge_length_cv"]
                    if d["edge_length_cv"] > 0
                    else 1.0
                ),
                "bends_ratio": (t["bends"] / d["bends"] if d["bends"] > 0 else 1.0),
                "crossings_ratio": (
                    t["geometric_crossings"] / d["geometric_crossings"]
                    if d["geometric_crossings"] > 0
                    else 1.0
                ),
            }
        )
    corr_rows: list[dict[str, Any]] = []
    if len(samples) >= 5:
        for fn in feat_names:
            xs = [s[fn] for s in samples]
            for tn in target_names:
                ys = [s[tn] for s in samples]
                res = cast(Any, spearmanr(xs, ys))
                rho = float(res[0])
                pval = float(res[1])
                corr_rows.append(
                    {
                        "feature": fn,
                        "target": tn,
                        "n_samples": len(samples),
                        "spearman_rho": round(rho, 4) if rho == rho else None,
                        "p_value": f"{pval:.3e}" if pval == pval else "",
                    }
                )
    _write_csv(out_dir / "feature_correlations.csv", corr_rows)

    # 8. report_summary.md
    total_cases = len(inputs)
    torus_ok_all = sum(
        1
        for cid in inputs
        if by_case_method.get(cid, {}).get("torus", {}).get("status") == "ok"
    )
    torus_opt_all = sum(
        1
        for cid in inputs
        if by_case_method.get(cid, {}).get("torus", {}).get("solver_optimal")
    )
    lines = [
        "# Graph Suitability Experiment Summary (n <= 300)",
        "",
        f"- Total cases: {total_cases}",
        f"- Torus completed (`status == ok`): {torus_ok_all}/{total_cases}",
        f"- Torus solver-proven optimal: {torus_opt_all}/{total_cases}",
        "",
        "## Family Comparison vs Graphviz dot (`all_ok`)",
        "",
        "| Family | Pairs | Layer Ratio (T/D) | Pitch Length Ratio (T/D) | CV Ratio (T/D) | Bends Ratio (T/D) | Crossings Ratio (T/D) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in paired_rows:
        if r["subset"] == "all_ok" and r["baseline"] == "dot":
            lines.append(
                f"| {r['family']} | {r['n_pairs']} | {r['used_layers_ratio_med']} | "
                f"{r['mean_length_in_layer_pitch_ratio_med']} | {r['edge_length_cv_ratio_med']} | "
                f"{r['bends_per_edge_ratio_med']} | {r['geometric_crossings_ratio_med']} |"
            )
    (out_dir / "report_summary.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    analyze(args.output_dir)


if __name__ == "__main__":
    main()

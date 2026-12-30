#!/usr/bin/env python3
"""Stage 1 OFAT screening of individual Gurobi A-2 #8 and #9 factors.

Reuses already-saved `baseline`, `a2_8_branch_hint`, and `a2_9_varbranch3` slices from
`output/gurobi_a2_ablation/results.json` for zero redundant baseline runs.
"""

from __future__ import annotations

import json
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

WORKTREE = Path("/Users/mitch/develop/worktrees/theme2026-gurobi-a2")
sys.path.insert(0, str(WORKTREE / "scripts"))
import benchmark_gurobi_a2 as bench

FULL_JSON = WORKTREE / "output/gurobi_a2_ablation/results.json"
SCREEN_JSON = WORKTREE / "output/gurobi_a2_ablation/screen_results.json"

OFAT_FACTORS: list[tuple[str, int, dict[str, Any]]] = [
    ("f1_branch_only", 1, {"branch_priority_t": 10}),
    ("f2_hint_only", 1, {"var_hint_from_warmstart": True}),
    ("f3_mipgapabs", 1, {"mip_gap_abs": 0.5}),
    (
        "f4_step2_focus2",
        1,
        {"mip_focus_step2": 2, "no_rel_heur_time_step2": 0.0},
    ),
    ("f5_step1b_focus2", 1, {"mip_focus_step1b": 2}),
    (
        "f6_targeted_cuts",
        1,
        {"zero_half_cuts": 2, "implied_cuts": 2, "presolve": 2},
    ),
    ("f7_symmetry2", 1, {"symmetry": 2}),
]


def _pick_first_k_per_family(cases: list[dict[str, Any]], k: int = 3) -> list[dict[str, Any]]:
    by_fam: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in cases:
        by_fam[c["family"]].append(c)
    picked: list[dict[str, Any]] = []
    for fam in sorted(by_fam):
        picked.extend(by_fam[fam][:k])
    return picked


def main() -> int:
    all_suites = bench._load_cases()
    screen_d2 = _pick_first_k_per_family(all_suites["scaling_d2_n200"], 3)
    screen_d4 = _pick_first_k_per_family(all_suites["scaling_d4_n60"], 3)
    d2_ids = {c["id"] for c in screen_d2}
    d4_ids = {c["id"] for c in screen_d4}

    screen_suites = {
        "layering_100": all_suites["layering_100"],
        "random_50_4_1003": all_suites["random_50_4_1003"],
        "screen_d2_n200": screen_d2,
        "screen_d4_n60": screen_d4,
    }

    full_results = json.loads(FULL_JSON.read_text()) if FULL_JSON.exists() else {}
    screen_results: dict[str, Any] = json.loads(SCREEN_JSON.read_text()) if SCREEN_JSON.exists() else {}

    # Seed baseline and already-run full configs sliced to the exact 12+12 screening IDs.
    base_by_suite: dict[str, dict[str, dict[str, Any]]] = {}
    for cfg_name in ("baseline", "a2_8_branch_hint", "a2_9_varbranch3"):
        if cfg_name not in full_results:
            continue
        fd = full_results[cfg_name]
        entry: dict[str, Any] = {
            "threads": fd["threads"],
            "tuning": fd["tuning"],
            "source": "sliced_from_full",
            "suites": {},
        }
        for sname, src_key, id_filter in (
            ("layering_100", "layering_100", None),
            ("random_50_4_1003", "random_50_4_1003", None),
            ("screen_d2_n200", "scaling_d2_n200", d2_ids),
            ("screen_d4_n60", "scaling_d4_n60", d4_ids),
        ):
            rows = fd["suites"][src_key]["rows"]
            if id_filter is not None:
                rows = [r for r in rows if r["id"] in id_filter]
            if cfg_name == "baseline":
                base_by_suite[sname] = {r["id"]: r for r in rows}
            summ = bench._summarize(rows, base_by_suite.get(sname) if cfg_name != "baseline" else None)
            entry["suites"][sname] = {"summary": summ, "rows": rows}
        screen_results[cfg_name] = entry

    SCREEN_JSON.parent.mkdir(parents=True, exist_ok=True)
    SCREEN_JSON.write_text(json.dumps(screen_results, indent=2) + "\n", encoding="utf-8")

    print("=== REFERENCE SLICES (12+12 graphs) ===", flush=True)
    for cfg_name in ("baseline", "a2_8_branch_hint", "a2_9_varbranch3"):
        if cfg_name not in screen_results:
            continue
        for sname in ("screen_d2_n200", "screen_d4_n60"):
            sm = screen_results[cfg_name]["suites"][sname]["summary"]
            spd = f" spd_mean={sm['mean_speedup']}x" if "mean_speedup" in sm else ""
            print(
                f"  {cfg_name:20s} [{sname}] mean={sm['mean_total_s']:.3f}s med={sm['med_total_s']:.3f}s "
                f"s1={sm['mean_s1_s']:.3f}s s2={sm['mean_s2_s']:.3f}s "
                f"cert=({sm['fn_cert']},{sm['s1_cert']},{sm['s2_cert']})/{sm['n']}{spd}",
                flush=True,
            )

    for name, threads, tuning in OFAT_FACTORS:
        if name in screen_results:
            print(f"\n=== SKIPPING already completed: {name} ===", flush=True)
            continue
        t0 = time.monotonic()
        print(f"\n=== SCREEN: {name} (tuning={tuning}) ===", flush=True)
        entry = {"threads": threads, "tuning": tuning, "source": "screen", "suites": {}}
        with bench.RustRunner() as runner:
            for sname, tl in (
                ("layering_100", None),
                ("random_50_4_1003", 10.0),
                ("screen_d2_n200", 10.0),
                ("screen_d4_n60", 10.0),
            ):
                rows = bench._run_suite(
                    runner, screen_suites[sname], time_limit=tl, threads=threads, tuning=tuning
                )
                summ = bench._summarize(rows, base_by_suite.get(sname))
                entry["suites"][sname] = {"summary": summ, "rows": rows}
                print(
                    f"  [{sname}] mean={summ['mean_total_s']:.4f}s med={summ['med_total_s']:.4f}s "
                    f"s1={summ['mean_s1_s']:.3f}s s2={summ['mean_s2_s']:.3f}s "
                    f"cert=({summ['fn_cert']},{summ['s1_cert']},{summ['s2_cert']})/{summ['n']} "
                    f"spd_mean={summ['mean_speedup']}x spd_med={summ['med_speedup']}x "
                    f"exact={summ['exact_vs_base']}",
                    flush=True,
                )
        entry["wall_s"] = round(time.monotonic() - t0, 2)
        screen_results[name] = entry
        SCREEN_JSON.write_text(json.dumps(screen_results, indent=2) + "\n", encoding="utf-8")
        print(f"  done in {entry['wall_s']}s", flush=True)

    print("\n=== UNIFIED STAGE-1 SUMMARY ===", flush=True)
    for name, entry in screen_results.items():
        d2 = entry["suites"]["screen_d2_n200"]["summary"]
        d4 = entry["suites"]["screen_d4_n60"]["summary"]
        l1 = entry["suites"]["layering_100"]["summary"]
        r50 = entry["suites"]["random_50_4_1003"]["summary"]
        base_d2 = screen_results["baseline"]["suites"]["screen_d2_n200"]["summary"]
        base_d4 = screen_results["baseline"]["suites"]["screen_d4_n60"]["summary"]
        comb_base = base_d2["mean_total_s"] + base_d4["mean_total_s"]
        comb_cur = d2["mean_total_s"] + d4["mean_total_s"]
        print(
            f"{name:20s} | L100={l1.get('exact_vs_base',{}).get('span',100)}/100 "
            f"| r50={r50['mean_total_s']:5.2f}s(s1={r50['s1_cert']}) "
            f"| d2={d2['mean_total_s']:5.2f}s({d2.get('mean_speedup',1.0):.2f}x,c={d2['all_cert']}/12,s1={d2['mean_s1_s']:.2f},s2={d2['mean_s2_s']:.2f}) "
            f"| d4={d4['mean_total_s']:5.2f}s({d4.get('mean_speedup',1.0):.2f}x,c={d4['all_cert']}/12,s1={d4['mean_s1_s']:.2f},s2={d4['mean_s2_s']:.2f}) "
            f"| comb={comb_base/comb_cur:.2f}x",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Collect full 260-graph Toroidal scaling data for `recommended() + Threads=0`."""

from __future__ import annotations

import csv
import json
import sys
import time
from pathlib import Path

WORKTREE = Path("/Users/mitch/develop/worktrees/theme2026-gurobi-a2")
PAPER_DATA = Path("/Users/mitch/develop/vdslab/pacificvis2027-visnotes-saku/data")
OUT_CSV = WORKTREE / "output/gurobi_a2_ablation/fastest_scaling_260.csv"

sys.path.insert(0, str(WORKTREE / "scripts"))
import benchmark_gurobi_a2 as bench

RECOMMENDED_TUNING = {
    "mip_focus_step1b": 2,
    "mip_focus_step2": 2,
    "no_rel_heur_time_step2": 0.0,
    "zero_half_cuts": 2,
    "implied_cuts": 2,
    "presolve": 2,
}

FIELDS = [
    "case_id",
    "family",
    "density",
    "nodes",
    "search_seconds",
    "balance_seconds",
    "subdivision_seconds",
    "sifting_seconds",
    "seam_dp_seconds",
    "coordinate_seconds",
    "total_torus_seconds",
    "torus_count",
    "layer_count",
    "total_span",
    "fn_ok",
    "s1_ok",
    "s2_ok",
]


def main() -> int:
    cases = [
        json.loads(line)
        for line in (PAPER_DATA / "scaling/inputs.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(cases) == 260, f"Expected 260 cases, got {len(cases)}"

    t0 = time.monotonic()
    rows = []
    with bench.RustRunner() as runner:
        for i, c in enumerate(cases, 1):
            g_json = bench._norm_graph(c["graph"]["nodes"], c["graph"]["edges"])
            rs = runner.call(
                {
                    "op": "toroidal_pair",
                    "graph": g_json,
                    "time_limit": 10.0,
                    "run_no_ywrap": False,
                    "rounds": 5,
                    "threads": 0,
                    "tuning": RECOMMENDED_TUNING,
                }
            )
            tm = rs["timings_sec"]
            cert = rs["certificate"]
            rows.append(
                {
                    "case_id": c["id"],
                    "family": c["family"],
                    "density": c["density"],
                    "nodes": c["nodes"],
                    "search_seconds": round(tm["search"], 6),
                    "balance_seconds": round(tm["balance"], 6),
                    "subdivision_seconds": round(tm["subdivision"], 6),
                    "sifting_seconds": round(tm["sifting"], 6),
                    "seam_dp_seconds": round(tm["seam_dp"], 6),
                    "coordinate_seconds": round(tm["coordinates"], 6),
                    "total_torus_seconds": round(tm["total"], 6),
                    "torus_count": rs["torus_count"],
                    "layer_count": rs["layer_count"],
                    "total_span": rs["total_span"],
                    "fn_ok": bool(cert["first_ok"]),
                    "s1_ok": bool(cert["first_ok"] and cert["search_all_ok"]),
                    "s2_ok": bool(cert["step2_ok"]),
                }
            )
            if i % 25 == 0 or i == len(cases):
                elapsed = time.monotonic() - t0
                print(
                    f"[fastest] {i}/260 {c['id']} tot={tm['total']:.4f}s "
                    f"(s1={tm['search']:.3f}s s2={tm['balance']:.3f}s) elapsed={elapsed:.1f}s",
                    flush=True,
                )

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    print(f"[fastest] DONE {len(rows)} rows in {time.monotonic() - t0:.1f}s -> {OUT_CSV}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

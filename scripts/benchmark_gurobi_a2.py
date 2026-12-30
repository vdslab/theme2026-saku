#!/usr/bin/env python3
"""Structured ablation benchmark for Gurobi A-2 #8, #9, and Threads=0.

Runs sequentially against the isolated worktree's release `experiment_runner`
without modifying `dev/rust-pipelines` or `pacificvis2027-visnotes-saku`.
"""

from __future__ import annotations

import argparse
import json
import statistics as st
import subprocess
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Self

WORKTREE = Path("/Users/mitch/develop/worktrees/theme2026-gurobi-a2")
PAPER_DATA = Path("/Users/mitch/develop/vdslab/pacificvis2027-visnotes-saku/data")
RUNNER_BIN = WORKTREE / "rust/target/release/experiment_runner"
OUT_JSON = WORKTREE / "output/gurobi_a2_ablation/results.json"

DEFAULT_CONFIGS: list[tuple[str, int, dict[str, Any]]] = [
    ("baseline", 1, {}),
    (
        "a2_8_branch_hint",
        1,
        {"branch_priority_t": 10, "var_hint_from_warmstart": True},
    ),
    ("a2_9_mipgapabs", 1, {"mip_gap_abs": 0.5}),
    (
        "a2_9_mipfocus",
        1,
        {
            "mip_focus_step1a": 2,
            "mip_focus_step1b": 1,
            "mip_focus_step2": 2,
            "no_rel_heur_time_step2": 0.0,
        },
    ),
    ("a2_9_cuts_presolve", 1, {"cuts": 2, "presolve": 2}),
    (
        "a2_9_targeted_cuts",
        1,
        {"zero_half_cuts": 2, "implied_cuts": 2, "presolve": 2},
    ),
    ("a2_9_varbranch3", 1, {"var_branch": 3}),
    ("a2_9_symmetry2", 1, {"symmetry": 2}),
    (
        "a2_8_9_combined",
        1,
        {
            "branch_priority_t": 10,
            "var_hint_from_warmstart": True,
            "mip_gap_abs": 0.5,
            "mip_focus_step1a": 2,
            "mip_focus_step1b": 1,
            "mip_focus_step2": 2,
            "no_rel_heur_time_step2": 0.0,
            "zero_half_cuts": 2,
            "implied_cuts": 2,
            "presolve": 2,
            "symmetry": 2,
        },
    ),
    ("a2_7_threads0", 0, {}),
]


class RustRunner:
    def __init__(self) -> None:
        self.proc = subprocess.Popen(
            [str(RUNNER_BIN)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            cwd=str(WORKTREE),
        )

    def call(self, payload: dict[str, Any]) -> dict[str, Any]:
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write(json.dumps(payload) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            err = self.proc.stderr.read() if self.proc.stderr else ""
            raise RuntimeError(f"Rust runner exited unexpectedly: {err}")
        resp = json.loads(line)
        if not resp.get("ok", False):
            raise RuntimeError(f"Rust runner error: {resp.get('error')}")
        return resp

    def close(self) -> None:
        if self.proc.stdin:
            self.proc.stdin.close()
        self.proc.wait(timeout=30)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def _norm_graph(raw_nodes: list[Any], raw_edges: list[Any]) -> dict[str, Any]:
    nodes = list(dict.fromkeys(raw_nodes))
    idx = {v: i for i, v in enumerate(nodes)}
    seen: set[tuple[int, int]] = set()
    edges: list[list[int]] = []
    for u, v in raw_edges:
        pair = (idx[u], idx[v])
        if pair[0] != pair[1] and pair not in seen:
            seen.add(pair)
            edges.append([pair[0], pair[1]])
    return {"nodes": list(range(len(nodes))), "edges": edges}


def _load_cases() -> dict[str, list[dict[str, Any]]]:
    layer100 = [
        json.loads(l)
        for l in (PAPER_DATA / "layering/cyclic100-inputs.jsonl").read_text().splitlines()
        if l.strip()
    ]
    syn = [
        json.loads(l)
        for l in (PAPER_DATA / "synthetic/inputs.jsonl").read_text().splitlines()
        if l.strip()
    ]
    r50 = [c for c in syn if c["id"] == "random-50-4-1003"]
    assert len(r50) == 1
    scaling = [
        json.loads(l)
        for l in (PAPER_DATA / "scaling/inputs.jsonl").read_text().splitlines()
        if l.strip()
    ]
    d2_200 = [c for c in scaling if c["density"] == 2 and c["nodes"] == 200]
    d4_60 = [c for c in scaling if c["density"] == 4 and c["nodes"] == 60]
    assert len(layer100) == 100 and len(d2_200) == 20 and len(d4_60) == 20
    return {
        "layering_100": layer100,
        "random_50_4_1003": r50,
        "scaling_d2_n200": d2_200,
        "scaling_d4_n60": d4_60,
    }


def _run_suite(
    runner: RustRunner,
    cases: list[dict[str, Any]],
    *,
    time_limit: float | None,
    threads: int,
    tuning: dict[str, Any],
) -> list[dict[str, Any]]:
    rows = []
    for c in cases:
        g_json = _norm_graph(c["graph"]["nodes"], c["graph"]["edges"])
        payload: dict[str, Any] = {
            "op": "toroidal_pair",
            "graph": g_json,
            "time_limit": time_limit,
            "run_no_ywrap": False,
            "rounds": 5,
            "threads": threads,
        }
        if tuning:
            payload["tuning"] = tuning
        rs = runner.call(payload)
        tm = rs["timings_sec"]
        cert = rs["certificate"]
        rows.append(
            {
                "id": c["id"],
                "family": c["family"],
                "nodes": c["nodes"],
                "T": rs["torus_count"],
                "L": rs["layer_count"],
                "span": rs["total_span"],
                "search_s": round(tm["search"], 5),
                "balance_s": round(tm["balance"], 5),
                "ilp_s": round(tm["search"] + tm["balance"], 5),
                "total_s": round(tm["total"], 5),
                "fn_ok": bool(cert["first_ok"]),
                "s1_ok": bool(cert["first_ok"] and cert["search_all_ok"]),
                "s2_ok": bool(cert["step2_ok"]),
            }
        )
    return rows


def _summarize(rows: list[dict[str, Any]], base_by_id: dict[str, dict[str, Any]] | None) -> dict[str, Any]:
    s1 = [r["search_s"] for r in rows]
    s2 = [r["balance_s"] for r in rows]
    ilp = [r["ilp_s"] for r in rows]
    tot = [r["total_s"] for r in rows]
    by_fam: dict[str, Any] = {}
    grp: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        grp[r["family"]].append(r)
    for fam, rs in sorted(grp.items()):
        by_fam[fam] = {
            "med_s": round(st.median(x["total_s"] for x in rs), 4),
            "mean_s": round(st.mean(x["total_s"] for x in rs), 4),
            "s1_mean": round(st.mean(x["search_s"] for x in rs), 4),
            "s2_mean": round(st.mean(x["balance_s"] for x in rs), 4),
            "s1_ge10": sum(x["search_s"] >= 10.0 for x in rs),
            "s2_ge10": sum(x["balance_s"] >= 10.0 for x in rs),
            "all_cert": sum(x["fn_ok"] and x["s1_ok"] and x["s2_ok"] for x in rs),
        }
    out: dict[str, Any] = {
        "n": len(rows),
        "med_total_s": round(st.median(tot), 4),
        "mean_total_s": round(st.mean(tot), 4),
        "mean_ilp_s": round(st.mean(ilp), 4),
        "mean_s1_s": round(st.mean(s1), 4),
        "mean_s2_s": round(st.mean(s2), 4),
        "med_ilp_ms": round(st.median(ilp) * 1000.0, 2),
        "s1_ge10": sum(x >= 10.0 for x in s1),
        "s2_ge10": sum(x >= 10.0 for x in s2),
        "fn_cert": sum(r["fn_ok"] for r in rows),
        "s1_cert": sum(r["s1_ok"] for r in rows),
        "s2_cert": sum(r["s2_ok"] for r in rows),
        "all_cert": sum(r["fn_ok"] and r["s1_ok"] and r["s2_ok"] for r in rows),
        "by_family": by_fam,
    }
    if base_by_id is not None:
        exact_T = sum(r["T"] == base_by_id[r["id"]]["T"] for r in rows)
        exact_L = sum(r["L"] == base_by_id[r["id"]]["L"] for r in rows)
        exact_span = sum(r["span"] == base_by_id[r["id"]]["span"] for r in rows)
        out["exact_vs_base"] = {"T": exact_T, "L": exact_L, "span": exact_span}
        out["paired_speedup_med"] = round(
            st.median(base_by_id[r["id"]]["total_s"] / r["total_s"] for r in rows if r["total_s"] > 0),
            3,
        )
        out["mean_speedup"] = round(
            st.mean(base_by_id[r["id"]]["total_s"] for r in rows) / st.mean(tot),
            3,
        )
        out["med_speedup"] = round(
            st.median(base_by_id[r["id"]]["total_s"] for r in rows) / st.median(tot),
            3,
        )
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--extra-config", action="append", default=[], help="name:threads:json")
    parser.add_argument("--only", action="append", default=[], help="run only specified config names")
    args = parser.parse_args()

    configs = list(DEFAULT_CONFIGS)
    for spec in args.extra_config:
        name, th_s, js = spec.split(":", 2)
        configs.append((name, int(th_s), json.loads(js)))
    if args.only:
        allowed = set(args.only)
        configs = [c for c in configs if c[0] in allowed]

    suites = _load_cases()
    results: dict[str, Any] = {}
    if OUT_JSON.exists():
        results = json.loads(OUT_JSON.read_text())

    base_rows: dict[str, dict[str, dict[str, Any]]] = {}
    if "baseline" in results:
        for sname, sdata in results["baseline"]["suites"].items():
            base_rows[sname] = {r["id"]: r for r in sdata["rows"]}

    for name, threads, tuning in configs:
        if name in results:
            print(f"\n=== SKIPPING already completed CONFIG: {name} ===", flush=True)
            continue
        t0 = time.monotonic()
        print(f"\n=== CONFIG: {name} (threads={threads}, tuning={tuning}) ===", flush=True)
        cfg_out: dict[str, Any] = {"threads": threads, "tuning": tuning, "suites": {}}
        with RustRunner() as runner:
            for sname, tl in (
                ("layering_100", None),
                ("random_50_4_1003", 10.0),
                ("scaling_d2_n200", 10.0),
                ("scaling_d4_n60", 10.0),
            ):
                rows = _run_suite(runner, suites[sname], time_limit=tl, threads=threads, tuning=tuning)
                if name == "baseline":
                    base_rows[sname] = {r["id"]: r for r in rows}
                summ = _summarize(rows, base_rows.get(sname) if name != "baseline" else None)
                cfg_out["suites"][sname] = {"summary": summ, "rows": rows}
                print(
                    f"  [{sname}] med={summ['med_total_s']:.4f}s mean={summ['mean_total_s']:.4f}s "
                    f"s1={summ['mean_s1_s']:.3f}s s2={summ['mean_s2_s']:.3f}s "
                    f"cert=({summ['fn_cert']},{summ['s1_cert']},{summ['s2_cert']})/{summ['n']} "
                    f"ge10=({summ['s1_ge10']},{summ['s2_ge10']})"
                    + (
                        f" spd_mean={summ['mean_speedup']}x spd_med={summ['med_speedup']}x exact={summ['exact_vs_base']}"
                        if "mean_speedup" in summ
                        else ""
                    ),
                    flush=True,
                )
        cfg_out["wall_s"] = round(time.monotonic() - t0, 2)
        results[name] = cfg_out
        OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
        OUT_JSON.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        print(f"  done in {cfg_out['wall_s']}s", flush=True)

    print(f"\nSaved all results to {OUT_JSON}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Plot 3-pattern Toroidal comparison: Python (before Rust), Rust default, Rust fastest.

Patterns:
  1. Before Rust: Python (`eaf3411`, Gurobi 13.0, Threads=1)
  2. After Rust: Rust default (`957f548b`, Gurobi 14.0, Threads=1)
  3. Fastest: Rust + `SolverTuning::recommended()` + Threads=0 (Gurobi 14.0)
"""

from __future__ import annotations

import csv
import io
import shutil
import statistics as st
import subprocess
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

WORKTREE = Path("/Users/mitch/develop/worktrees/theme2026-gurobi-a2")
PAPER_REPO = Path("/Users/mitch/develop/vdslab/pacificvis2027-visnotes-saku")
FASTEST_CSV = WORKTREE / "output/gurobi_a2_ablation/fastest_scaling_260.csv"
OUT_PNG = WORKTREE / "output/gurobi_a2_ablation/toroidal_three_pattern_comparison.png"
OUT_PDF = WORKTREE / "output/gurobi_a2_ablation/toroidal_three_pattern_comparison.pdf"
ARTIFACT_PNG = Path(
    "/Users/mitch/.gemini/antigravity/brain/01e71832-3a2f-4535-938a-4636a2037173/"
    "toroidal_three_pattern_comparison.png"
)

# Okabe-Ito colorblind-safe palette
C_PY = "#666666"
C_RS = "#0072B2"
C_FAST = "#009E73"
C_S1 = "#0072B2"
C_S2 = "#56B4E9"
C_DOWN = "#E69F00"
C_GRID = "#E5E7EB"
C_INK = "#1F2937"


def _load_python_rows() -> list[dict[str, str]]:
    text = subprocess.run(
        ["git", "-C", str(PAPER_REPO), "show", "eaf3411:data/scaling/results.csv"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return list(csv.DictReader(io.StringIO(text)))


def _load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _group(rows: list[dict[str, str]]) -> dict[tuple[int, int], list[dict[str, str]]]:
    grp: dict[tuple[int, int], list[dict[str, str]]] = defaultdict(list)
    for r in rows:
        grp[(int(r["density"]), int(r["nodes"]))].append(r)
    return grp


def _style() -> None:
    plt.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
            "font.size": 9.5,
            "axes.titlesize": 10.5,
            "axes.titleweight": "bold",
            "axes.labelsize": 9.5,
            "axes.edgecolor": "#9CA3AF",
            "axes.linewidth": 0.8,
            "xtick.color": C_INK,
            "ytick.color": C_INK,
            "axes.labelcolor": C_INK,
            "text.color": C_INK,
            "axes.spines.top": False,
            "axes.spines.right": False,
        }
    )


def main() -> int:
    _style()
    py_rows = _load_python_rows()
    rs_rows = _load_csv(PAPER_REPO / "data/scaling/results.csv")
    fast_rows = _load_csv(FASTEST_CSV)

    g_py, g_rs, g_fast = _group(py_rows), _group(rs_rows), _group(fast_rows)

    series = [
        ("Before Rust (Python, Gurobi 13, T=1)", g_py, C_PY, "s", "--"),
        ("After Rust (Default, Gurobi 14, T=1)", g_rs, C_RS, "o", "-"),
        ("Fastest (Rust + recommended, T=0)", g_fast, C_FAST, "^", "-"),
    ]

    fig, axes = plt.subplots(2, 2, figsize=(11.8, 8.0))
    fig.patch.set_facecolor("white")
    fig.subplots_adjust(left=0.075, right=0.975, top=0.865, bottom=0.085, wspace=0.22, hspace=0.33)

    # Panel (a): d=2 scaling curve (n=20..200)
    ax = axes[0, 0]
    nodes_d2 = sorted(n for d, n in g_py if d == 2)
    for label, grp, color, marker, ls in series:
        meds, q25s, q75s = [], [], []
        for n in nodes_d2:
            vals = [float(r["total_torus_seconds"]) for r in grp[(2, n)]]
            q25, med, q75 = np.percentile(vals, [25, 50, 75])
            q25s.append(q25)
            meds.append(med)
            q75s.append(q75)
        ax.fill_between(nodes_d2, q25s, q75s, color=color, alpha=0.13, lw=0, zorder=2)
        ax.plot(
            nodes_d2,
            meds,
            label=label,
            color=color,
            marker=marker,
            linestyle=ls,
            lw=2.0,
            ms=5.2,
            zorder=4,
        )
    py200 = st.median(float(r["total_torus_seconds"]) for r in g_py[(2, 200)])
    rs200 = st.median(float(r["total_torus_seconds"]) for r in g_rs[(2, 200)])
    fa200 = st.median(float(r["total_torus_seconds"]) for r in g_fast[(2, 200)])
    ax.text(
        204,
        py200,
        f"{py200:.2f} s",
        ha="left",
        va="center",
        fontsize=8.0,
        color=C_PY,
        fontweight="bold",
    )
    ax.text(
        204,
        rs200,
        f"{rs200:.2f} s ({py200/rs200:.2f}×)",
        ha="left",
        va="center",
        fontsize=8.0,
        color=C_RS,
        fontweight="bold",
    )
    ax.text(
        204,
        fa200,
        f"{fa200:.2f} s ({py200/fa200:.2f}×)",
        ha="left",
        va="center",
        fontsize=8.0,
        color=C_FAST,
        fontweight="bold",
    )
    ax.set_yscale("log")
    ax.set_ylim(0.004, 55)
    ax.set_yticks([0.01, 0.1, 1, 10], labels=["0.01", "0.1", "1", "10"])
    ax.set_xlim(14, 272)
    ax.set_xticks(nodes_d2)
    ax.set_xlabel("Vertices (n)")
    ax.set_ylabel("Total runtime (s, log scale)")
    ax.set_title("(a) Scaling at d = 2 (median with IQR, 20 graphs/size)")
    ax.grid(axis="y", color=C_GRID, lw=0.8)
    ax.grid(axis="x", color=C_GRID, lw=0.5, alpha=0.7)
    ax.minorticks_off()

    # Panel (b): d=4 scaling curve (n=20, 40, 60)
    ax = axes[0, 1]
    nodes_d4 = sorted(n for d, n in g_py if d == 4)
    x_pos = np.arange(len(nodes_d4))
    bar_w = 0.25
    for idx, (label, grp, color, _marker, _ls) in enumerate(series):
        meds = [st.median(float(r["total_torus_seconds"]) for r in grp[(4, n)]) for n in nodes_d4]
        offset = (idx - 1) * bar_w
        bars = ax.bar(
            x_pos + offset,
            meds,
            width=bar_w * 0.92,
            color=color,
            alpha=0.90,
            edgecolor="white",
            linewidth=0.6,
            zorder=3,
        )
        for b, val in zip(bars, meds, strict=True):
            ax.text(
                b.get_x() + b.get_width() / 2,
                val + 0.22,
                f"{val:.2f}",
                ha="center",
                va="bottom",
                fontsize=7.8,
                color=color,
                fontweight="bold",
            )
    py60 = st.median(float(r["total_torus_seconds"]) for r in g_py[(4, 60)])
    fa60 = st.median(float(r["total_torus_seconds"]) for r in g_fast[(4, 60)])
    ax.text(
        0.04,
        0.93,
        f"n = 60: {py60/fa60:.2f}× faster\n({py60:.2f} s → {fa60:.2f} s)",
        transform=ax.transAxes,
        va="top",
        fontsize=8.5,
        color=C_FAST,
        fontweight="bold",
        bbox={"boxstyle": "round,pad=0.35", "facecolor": "#ECFDF5", "edgecolor": C_FAST, "lw": 0.8},
    )
    ax.set_xticks(x_pos, labels=[f"n = {n}" for n in nodes_d4])
    ax.set_ylim(0, max(12.2, py60 * 1.24))
    ax.set_xlabel("Vertices (density d = 4)")
    ax.set_ylabel("Median total runtime (s)")
    ax.set_title("(b) Dense scaling at d = 4 (median, 20 graphs/size)")
    ax.grid(axis="y", color=C_GRID, lw=0.8, zorder=0)

    # Panel (c): Mean stage breakdown at d=2, n=200 (stacked bar)
    ax = axes[1, 0]
    cats = ["Before Rust\n(Python, T=1)", "After Rust\n(Default, T=1)", "Fastest\n(rec. + T=0)"]
    s1_means, s2_means, down_means = [], [], []
    for _lbl, grp, _col, _m, _ls in series:
        rs = grp[(2, 200)]
        s1_means.append(st.mean(float(r["search_seconds"]) for r in rs))
        s2_means.append(st.mean(float(r["balance_seconds"]) for r in rs))
        down_means.append(
            st.mean(
                float(r["subdivision_seconds"])
                + float(r["sifting_seconds"])
                + float(r["seam_dp_seconds"])
                + float(r["coordinate_seconds"])
                for r in rs
            )
        )
    xp = np.arange(3)
    bw = 0.56
    ax.bar(xp, s1_means, width=bw, color=C_S1, label="Step 1 ILP (search)", zorder=3)
    ax.bar(xp, s2_means, width=bw, bottom=s1_means, color=C_S2, label="Step 2 ILP (span)", zorder=3)
    bot_down = [a + b for a, b in zip(s1_means, s2_means, strict=True)]
    ax.bar(
        xp,
        down_means,
        width=bw,
        bottom=bot_down,
        color=C_DOWN,
        label="Downstream (sub + sift + DP + coord)",
        zorder=3,
    )
    for i in range(3):
        tot = s1_means[i] + s2_means[i] + down_means[i]
        spd_txt = "" if i == 0 else f" ({(s1_means[0]+s2_means[0]+down_means[0])/tot:.2f}×)"
        ax.text(
            xp[i],
            tot + 0.45,
            f"{tot:.2f} s{spd_txt}",
            ha="center",
            va="bottom",
            fontsize=8.6,
            fontweight="bold",
            color=C_INK,
        )
        if s1_means[i] >= 1.8:
            ax.text(xp[i], s1_means[i] * 0.5, f"{s1_means[i]:.2f}s", ha="center", va="center", color="white", fontsize=8.0, fontweight="bold")
        if s2_means[i] >= 1.3:
            ax.text(xp[i], s1_means[i] + s2_means[i] * 0.5, f"{s2_means[i]:.2f}s", ha="center", va="center", color=C_INK, fontsize=8.0, fontweight="bold")
        if down_means[i] >= 1.5:
            ax.text(xp[i], bot_down[i] + down_means[i] * 0.5, f"{down_means[i]:.2f}s", ha="center", va="center", color=C_INK, fontsize=8.0, fontweight="bold")
        else:
            ax.text(
                xp[i] + bw * 0.52,
                bot_down[i] + down_means[i] * 0.5,
                f"{down_means[i]:.2f}s",
                ha="left",
                va="center",
                color="#B45309",
                fontsize=7.6,
                fontweight="bold",
            )
    ax.set_xticks(xp, labels=cats)
    ax.set_xlim(-0.55, 2.72)
    ax.set_ylim(0, (s1_means[0] + s2_means[0] + down_means[0]) * 1.2)
    ax.set_ylabel("Mean runtime (s)")
    ax.set_title("(c) Stage breakdown at d = 2, n = 200 (mean)")
    ax.legend(loc="upper right", frameon=True, facecolor="white", edgecolor=C_GRID, fontsize=8.0)
    ax.grid(axis="y", color=C_GRID, lw=0.8, zorder=0)

    # Panel (d): Family breakdown at d=2, n=200 (mean)
    ax = axes[1, 1]
    fams = [("ws_ring", "WS-ring"), ("random", "Random"), ("scc_chain", "SCC chain"), ("ws_random", "WS-random")]
    xf = np.arange(len(fams))
    fw = 0.25
    ymax = 0.0
    for idx, (_lbl, grp, color, _m, _ls) in enumerate(series):
        vals = [
            st.mean(float(r["total_torus_seconds"]) for r in grp[(2, 200)] if r["family"] == fkey)
            for fkey, _ in fams
        ]
        ymax = max(ymax, max(vals))
        offset = (idx - 1) * fw
        bars = ax.bar(
            xf + offset,
            vals,
            width=fw * 0.92,
            color=color,
            alpha=0.90,
            edgecolor="white",
            linewidth=0.6,
            zorder=3,
        )
        for fi, (b, val) in enumerate(zip(bars, vals, strict=True)):
            if val >= 0.8:
                txt = f"{val:.1f}"
            else:
                txt = f"{val:.2f}"
            ax.text(
                b.get_x() + b.get_width() / 2,
                val + 0.75,
                txt,
                ha="center",
                va="bottom",
                fontsize=7.0,
                color=color,
                fontweight="bold",
            )
    ax.set_xticks(xf, labels=[flabel for _, flabel in fams])
    ax.set_ylim(0, ymax * 1.19)
    ax.set_ylabel("Mean total runtime (s)")
    ax.set_title("(d) Family breakdown at d = 2, n = 200 (mean, 5 graphs/family)")
    ax.grid(axis="y", color=C_GRID, lw=0.8, zorder=0)

    # Top shared legend + suptitle
    handles, labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="upper center",
        bbox_to_anchor=(0.52, 0.935),
        ncol=3,
        frameon=False,
        fontsize=9.4,
        handlelength=2.2,
        columnspacing=1.8,
    )
    fig.suptitle(
        "Toroidal Performance Comparison: Before Rust vs. After Rust vs. Fastest (recommended + Threads=0)",
        fontsize=12.6,
        fontweight="bold",
        y=0.978,
        color=C_INK,
    )

    OUT_PNG.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT_PNG, dpi=220)
    fig.savefig(OUT_PDF)
    shutil.copy2(OUT_PNG, ARTIFACT_PNG)
    plt.close(fig)

    print("=== HEADLINE NUMBERS ===")
    for name, grp in (("Python", g_py), ("Rust", g_rs), ("Fastest", g_fast)):
        m200 = st.median(float(r["total_torus_seconds"]) for r in grp[(2, 200)])
        mn200 = st.mean(float(r["total_torus_seconds"]) for r in grp[(2, 200)])
        m60 = st.median(float(r["total_torus_seconds"]) for r in grp[(4, 60)])
        mn60 = st.mean(float(r["total_torus_seconds"]) for r in grp[(4, 60)])
        print(f"  {name:8s}: d2_n200 med={m200:.3f}s mean={mn200:.3f}s | d4_n60 med={m60:.3f}s mean={mn60:.3f}s")
    print(f"  n=200 mean stages: py=({s1_means[0]:.2f}, {s2_means[0]:.2f}, {down_means[0]:.2f}) "
          f"rs=({s1_means[1]:.2f}, {s2_means[1]:.2f}, {down_means[1]:.3f}) "
          f"fast=({s1_means[2]:.2f}, {s2_means[2]:.2f}, {down_means[2]:.3f})")
    print(f"Saved: {OUT_PNG}\nSaved: {OUT_PDF}\nCopied: {ARTIFACT_PNG}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Lightweight smoke tests for the reusable paper_figures package."""

from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from matplotlib import pyplot as plt

from paper_figures import (
    DOUBLE_COL_WIDTH,
    SINGLE_COL_WIDTH,
    apply_ieee_style,
    save_figure,
)


def test_ieee_style_and_save_figure(tmp_path: Path) -> None:
    apply_ieee_style()
    assert SINGLE_COL_WIDTH < DOUBLE_COL_WIDTH
    fig, ax = plt.subplots(figsize=(SINGLE_COL_WIDTH, 2.0))
    ax.plot([0, 1], [0, 1])
    out = save_figure(fig, tmp_path, "smoke_fig", dpi=100)
    pdf = Path(out["pdf"])
    png = Path(out["png"])
    assert pdf.exists() and pdf.stat().st_size > 0
    assert png.exists() and png.stat().st_size > 0

"""IEEE TVCG/PacificVis visual style, colorblind-safe palettes, and figure export helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Final

import matplotlib as mpl
from matplotlib.figure import Figure

# IEEE VGTC / TVCG two-column layout widths (inches)
SINGLE_COL_WIDTH: Final[float] = 3.4
DOUBLE_COL_WIDTH: Final[float] = 7.0

# Okabe-Ito colorblind-safe palette aligned with src/torus_layout/drawing/styles.py
METHOD_COLORS: Final[dict[str, str]] = {
    "torus": "#0072B2",
    "cylinder": "#009E73",
    "dot": "#D55E00",
    "radial": "#CC79A7",
}

METHOD_LABELS: Final[dict[str, str]] = {
    "torus": "Torus (Ours)",
    "cylinder": "Cylinder",
    "dot": "Graphviz dot",
    "radial": "Radial",
}

FAMILY_COLORS: Final[dict[str, str]] = {
    "ws_ring": "#0072B2",
    "ws_random": "#E69F00",
    "scc_chain": "#D55E00",
    "random": "#CC79A7",
    "dag": "#56B4E9",
    "cycle_ring": "#009E73",
    "cycle_random": "#666666",
}

FAMILY_LABELS: Final[dict[str, str]] = {
    "ws_ring": "Ring-oriented WS",
    "ws_random": "Random-oriented WS",
    "scc_chain": "SCC chain",
    "random": "General random",
    "dag": "DAG (control)",
    "cycle_ring": "Cycle + ring chords",
    "cycle_random": "Cycle + random chords",
}


def apply_ieee_style() -> None:
    """Configure Matplotlib rcParams for crisp IEEE 2-column PDF/PNG output."""
    mpl.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
            "font.size": 8.0,
            "axes.titlesize": 8.5,
            "axes.titleweight": "bold",
            "axes.labelsize": 8.0,
            "xtick.labelsize": 7.0,
            "ytick.labelsize": 7.0,
            "legend.fontsize": 7.0,
            "figure.titlesize": 9.0,
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "axes.edgecolor": "#444444",
            "axes.linewidth": 0.6,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "grid.color": "#E5E7EB",
            "grid.linewidth": 0.5,
            "grid.alpha": 0.8,
            "lines.linewidth": 1.2,
            "lines.markersize": 4.2,
            "patch.linewidth": 0.6,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "savefig.bbox": "tight",
            "savefig.pad_inches": 0.04,
        }
    )


def save_figure(
    fig: Figure,
    out_dir: Path,
    stem: str,
    *,
    dpi: int = 300,
    close: bool = True,
) -> dict[str, str]:
    """Save both vector PDF and 300-dpi PNG for a figure."""
    pdf_dir = out_dir / "pdf"
    png_dir = out_dir / "png"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    png_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = pdf_dir / f"{stem}.pdf"
    png_path = png_dir / f"{stem}.png"
    fig.savefig(pdf_path, format="pdf", facecolor="white")
    fig.savefig(png_path, format="png", dpi=dpi, facecolor="white")
    if close:
        import matplotlib.pyplot as plt

        plt.close(fig)
    return {"pdf": str(pdf_path), "png": str(png_path)}

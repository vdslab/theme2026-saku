"""Tests for 2D unfolded cylindrical drawing and CLI."""

import subprocess
import sys
from pathlib import Path

from cylindrical_layout.drawing import draw_cylindrical_graph
from cylindrical_layout.pipeline import run_pipeline


def test_draw_with_and_without_tile_surroundings(tmp_path: Path) -> None:
    nodes = list(range(8))
    edges = [(i, (i + 1) % 8) for i in range(8)] + [(0, 3), (4, 0), (2, 2)]
    res = run_pipeline(nodes, edges, layer_count=4, capacity=2, seed=0)

    plain_path = tmp_path / "plain.png"
    tiled_path = tmp_path / "tiled.png"
    draw_cylindrical_graph(
        res.subdivided,
        res.coordinates,
        save_path=plain_path,
        show=False,
        tile_surroundings=False,
        draw_dummy_nodes=True,
    )
    draw_cylindrical_graph(
        res.subdivided,
        res.coordinates,
        save_path=tiled_path,
        show=False,
        tile_surroundings=True,
        draw_dummy_nodes=False,
    )
    assert plain_path.exists() and plain_path.stat().st_size > 1000
    assert tiled_path.exists() and tiled_path.stat().st_size > 1000


def test_draw_two_layers_with_same_layer_edge(tmp_path: Path) -> None:
    nodes = [0, 1, 2]
    edges = [(0, 1), (1, 2), (2, 0)]
    res = run_pipeline(nodes, edges, layer_count=2, capacity=2, seed=0)
    out = tmp_path / "k2.png"
    draw_cylindrical_graph(res.subdivided, res.coordinates, save_path=out, show=False)
    assert out.exists() and out.stat().st_size > 1000


def test_cli_runs_headless(tmp_path: Path) -> None:
    out = tmp_path / "cli.png"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "cylindrical_layout",
            "--graph",
            "ws",
            "--size",
            "12",
            "--seed",
            "0",
            "--tile-surroundings",
            "--save",
            str(out),
            "--no-show",
        ],
        capture_output=True,
        text=True,
        env={"PYTHONPATH": "src", "MPLBACKEND": "Agg", "MPLCONFIGDIR": "/tmp/mpl-test"},
        check=True,
    )
    assert "layers=" in proc.stdout
    assert "crossings=" in proc.stdout
    assert out.exists() and out.stat().st_size > 1000

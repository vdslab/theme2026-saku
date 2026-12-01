"""Reproduce current layouts before/after removing the retired implementation."""

import argparse
import json
from pathlib import Path

from generator import generate_graph
from torus_layout import Graph
from torus_layout.crossing import count_crossings
from torus_layout.drawing import DrawingOptions, draw_layout
from torus_layout.layering.lib.solver import use_local_license
from torus_layout.models import PipelineConfig
from torus_layout.pipeline import run_pipeline
from torus_layout.reporting import boundary_metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    args.destination.mkdir(parents=True, exist_ok=True)
    records = {}
    for seed in (3, 42):
        nodes, edges, _ = generate_graph("cyclic", 8, seed=seed, num_cycles=2, edge_prob=0.1)
        with use_local_license(True):
            result = run_pipeline(Graph(tuple(nodes), tuple(edges)), PipelineConfig(rounds=2))
        assert result is not None
        records[str(seed)] = {
            "nodes": nodes, "edges": edges,
            "ranks": list(result.assignment.node_to_layer.items()),
            "order": list(result.crossing.order.items()),
            "windings": list(result.crossing.winding_numbers.items()),
            "positions": list(result.coordinates.positions.items()),
            "layers": result.search.layer_count,
            "wraps": result.search.torus_count,
            "period": result.coordinates.period,
            "crossings": count_crossings(result.subdivided, result.crossing),
            **boundary_metrics(result.subdivided, result.crossing.winding_numbers),
        }
        draw_layout(
            result.subdivided, result.crossing, result.coordinates,
            options=DrawingOptions(tile_surroundings=True, dpi=90),
            save_path=args.destination / f"seed_{seed}.png", show=False,
        )
    (args.destination / "metrics.json").write_text(json.dumps(records, indent=2) + "\n")


if __name__ == "__main__":
    main()

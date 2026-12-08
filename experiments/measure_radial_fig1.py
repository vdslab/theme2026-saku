"""Measure the standard radial pipeline against the published illustration."""

import argparse
import json
from pathlib import Path
import runpy

from radial_layout import (
    assign_coordinates,
    assign_layers,
    insert_dummy_nodes,
    reduce_crossings,
)
from radial_layout.drawing import draw_radial_graph


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    output = parser.parse_args().output
    root = Path(__file__).resolve().parents[1]
    reference = runpy.run_path(
        str(root / "src/radial_layout/tests/test_fig1_reference.py")
    )
    nodes, edges = reference["NODES"], reference["EDGES"]
    hierarchy = insert_dummy_nodes(nodes, edges, assign_layers(nodes, edges))
    embedding = reduce_crossings(hierarchy.layers, hierarchy.edges)
    coordinates = assign_coordinates(embedding)
    measurements = {
        "embedding_crossings": embedding.crossings,
        "cut_segments": [
            (u, v, offset) for (u, v), offset in coordinates.winding.items() if offset
        ],
        **reference["reference_angle_errors"](hierarchy, coordinates),
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "figure1.json").write_text(json.dumps(measurements, indent=2) + "\n")
    draw_radial_graph(
        nodes,
        edges,
        coordinates.cartesian,
        coordinates.polar,
        coordinates.radii,
        hierarchy.chains,
        coordinates.winding,
        frozenset(),
        save_path=output / "figure1-standard.png",
        show=False,
    )


if __name__ == "__main__":
    main()

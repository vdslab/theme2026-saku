"""Compare fixed-input Torus, Radial, and Graphviz dot drawings."""

import argparse
import json
import shutil
from pathlib import Path

from matplotlib import pyplot as plt
from generator import generate_graph
from torus_layout import Graph
from torus_layout.layering.lib.solver import use_local_license
from torus_study import framework
from plot_framework_examples import draw, node_positions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    dot = shutil.which("dot")
    if dot is None:
        raise RuntimeError("Graphviz dot is required")
    records = {}
    for seed in (3, 42):
        nodes, edges, _ = generate_graph("cyclic", 8, seed=seed, num_cycles=2, edge_prob=0.1)
        graph = Graph(tuple(nodes), tuple(edges))
        with use_local_license(True):
            results = {
                "torus": framework.torus(graph),
                "radial": framework.radial_baseline(graph),
                "dot": framework.graphviz(graph, dot, 8),
            }
        records[str(seed)] = {}
        figure, axes = plt.subplots(1, 3, figsize=(13, 4.5), layout="constrained")
        for axis, (method, (metrics, (routes, bounds))) in zip(axes, results.items(), strict=True):
            records[str(seed)][method] = {
                key: value for key, value in metrics.items() if not key.endswith("seconds")
            }
            layers = (len({x for x, _ in node_positions(routes, bounds).values()})
                      if method == "dot" else metrics["layers"])
            draw(axis, "Graphviz dot" if method == "dot" else method.title(), routes, bounds,
                 metrics["geometric_crossings"], layers)
        figure.savefig(args.output / f"seed_{seed}.png", dpi=120)
        plt.close(figure)
    (args.output / "metrics.json").write_text(json.dumps(records, indent=2) + "\n")


if __name__ == "__main__":
    main()

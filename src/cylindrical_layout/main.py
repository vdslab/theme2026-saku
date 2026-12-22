"""CLI for Bachmaier et al. (2008/2011/2012) cyclic (cylindrical) layout."""

from __future__ import annotations

import argparse
from pathlib import Path

from generator.dag import generate_dag
from generator.watts_strogatz import generate_watts_strogatz_graph

from . import constants
from .crossing_reduction import CROSSING_METHODS
from .drawing import draw_cylindrical_graph
from .layer_assignment import LAYERING_METHODS
from .pipeline import run_pipeline


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--graph",
        choices=("ws", "dag"),
        default="ws",
        help="input generator (default: ws)",
    )
    parser.add_argument(
        "--size",
        "--node",
        dest="size",
        type=int,
        default=constants.DEFAULT_SIZE,
    )
    parser.add_argument("--seed", type=int, default=constants.DEFAULT_SEED)
    parser.add_argument(
        "--neighbors",
        type=int,
        default=constants.DEFAULT_NEIGHBOR_COUNT,
        help="WS ring neighbor count",
    )
    parser.add_argument(
        "--prob",
        type=float,
        help="WS rewiring probability or DAG edge probability",
    )
    parser.add_argument("--layers", type=int, default=None, help="fixed layer count k")
    parser.add_argument(
        "--capacity", type=int, default=None, help="max vertices per layer ω"
    )
    parser.add_argument(
        "--layering",
        choices=LAYERING_METHODS,
        default=constants.DEFAULT_LAYER_METHOD,
    )
    parser.add_argument(
        "--crossing",
        choices=CROSSING_METHODS,
        default=constants.DEFAULT_CROSSING_METHOD,
    )
    parser.add_argument(
        "--rounds",
        type=int,
        default=constants.DEFAULT_ROUNDS,
        help=f"crossing-reduction rounds (default: {constants.DEFAULT_ROUNDS})",
    )
    parser.add_argument("--draw-dummy-nodes", action="store_true")
    parser.add_argument("--tile-surroundings", action="store_true")
    parser.add_argument("--save", type=Path, default=None, help="optional image path")
    parser.add_argument(
        "--no-show", action="store_true", help="do not open a plot window"
    )
    return parser.parse_args()


def main() -> None:
    args = parse_arguments()
    seed = 0 if args.seed is None else args.seed
    if args.graph == "ws":
        nodes, edges = generate_watts_strogatz_graph(
            n=args.size,
            k=args.neighbors,
            p=constants.DEFAULT_REWIRING_PROBABILITY
            if args.prob is None
            else args.prob,
            seed=args.seed,
        )
    else:
        nodes, edges = generate_dag(
            n=args.size,
            seed=args.seed,
            edge_prob=constants.DEFAULT_EDGE_PROBABILITY
            if args.prob is None
            else args.prob,
        )

    result = run_pipeline(
        nodes,
        edges,
        layer_count=args.layers,
        capacity=args.capacity,
        layer_method=args.layering,
        crossing_method=args.crossing,
        rounds=args.rounds,
        seed=seed,
    )
    print(
        f"layers={result.leveling.layer_count} "
        f"capacity={result.leveling.capacity} "
        f"span={result.leveling.total_span} "
        f"wrap_edges={len(result.subdivided.wrap_edges)} "
        f"dummies={len(result.subdivided.dummy_nodes)} "
        f"crossings={result.ordering.crossings} "
        f"complex_sccs={result.coordinates.complex_scc_count} "
        f"skewed_runs={result.coordinates.skewed_runs}"
    )
    if args.save is not None or not args.no_show:
        draw_cylindrical_graph(
            result.subdivided,
            result.coordinates,
            save_path=args.save,
            show=not args.no_show,
            draw_dummy_nodes=args.draw_dummy_nodes,
            tile_surroundings=args.tile_surroundings,
        )


if __name__ == "__main__":
    main()

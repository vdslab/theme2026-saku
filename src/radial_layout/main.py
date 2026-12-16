"""Draw a random DAG or Watts–Strogatz graph with radial Sugiyama layout."""

import argparse
from pathlib import Path

from generator.dag import generate_dag

from .constants import (
    CURVE_SAMPLES_PER_TURN,
    DEFAULT_DAG_EDGE_PROBABILITY,
    DEFAULT_ROUNDS,
    DEFAULT_SEED,
    DEFAULT_SIZE,
)
from .coordinate_assignment import COORDINATE_METHODS, assign_coordinates
from .crossing_reduction import CROSSING_METHODS, count_crossings, reduce_crossings
from .cycle_removal import remove_cycles
from .drawing import draw_radial_graph
from .dummy_insertion import insert_dummy_nodes
from .layer_assignment import DEFAULT_LAYER_WIDTH, LAYERING_METHODS, assign_layers
from .random_graph import DEFAULT_REWIRING_PROBABILITY, generate_watts_strogatz_digraph


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--graph",
        choices=("dag", "ws"),
        default="dag",
        help="input generator (default: dag)",
    )
    parser.add_argument("--size", "--node", dest="size", type=int, default=DEFAULT_SIZE)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument(
        "--prob", type=float, help="DAG edge probability or WS rewiring probability"
    )
    parser.add_argument(
        "--neighbors",
        type=int,
        help="WS ring neighbor count (even and smaller than --size)",
    )
    parser.add_argument(
        "--layering", choices=LAYERING_METHODS, default=LAYERING_METHODS[0]
    )
    parser.add_argument(
        "--layer-width",
        type=int,
        default=DEFAULT_LAYER_WIDTH,
        help="inner-ring capacity W for Coffman–Graham (layer i holds up to W*i vertices)",
    )
    parser.add_argument(
        "--rounds",
        type=int,
        default=DEFAULT_ROUNDS,
        help=f"crossing-reduction rounds (default: {DEFAULT_ROUNDS})",
    )
    parser.add_argument(
        "--crossing", choices=CROSSING_METHODS, default=CROSSING_METHODS[0]
    )
    parser.add_argument(
        "--angle-difference", choices=("printed", "geometric"), default="geometric"
    )
    parser.add_argument(
        "--exclude-center-spokes",
        action="store_true",
        help="omit spokes of a singleton center from crossing reduction",
    )
    parser.add_argument(
        "--coordinates", choices=COORDINATE_METHODS, default=COORDINATE_METHODS[0]
    )
    parser.add_argument(
        "--paper-style", action="store_true", help="show the ray and ring numbers"
    )
    parser.add_argument(
        "--quality",
        type=float,
        default=CURVE_SAMPLES_PER_TURN,
        help="spiral sampling quality from Eq. (5)",
    )
    parser.add_argument("--save", type=Path, default=None, help="optional image path")
    parser.add_argument(
        "--no-show", action="store_true", help="do not open a plot window"
    )
    args = parser.parse_args()
    if args.graph == "dag" and args.neighbors is not None:
        parser.error("--neighbors requires --graph ws")
    return args


def main() -> None:
    args = parse_arguments()
    if args.graph == "ws":
        nodes, edges = generate_watts_strogatz_digraph(
            args.size,
            args.seed,
            neighbor_count=args.neighbors,
            rewiring_probability=DEFAULT_REWIRING_PROBABILITY
            if args.prob is None
            else args.prob,
        )
        acyclic = remove_cycles(nodes, edges)
        layout_edges, reversed_edges = (
            tuple(dict.fromkeys(acyclic.edges)),
            acyclic.reversed_edges,
        )
    else:
        nodes, edges = generate_dag(
            n=args.size,
            seed=args.seed,
            edge_prob=DEFAULT_DAG_EDGE_PROBABILITY if args.prob is None else args.prob,
        )
        layout_edges, reversed_edges = edges, frozenset()
    ranks = assign_layers(
        nodes, layout_edges, method=args.layering, width=args.layer_width
    )
    hierarchy = insert_dummy_nodes(nodes, layout_edges, ranks)
    crossings_before = count_crossings(hierarchy.layers, hierarchy.edges)
    embedding = reduce_crossings(
        hierarchy.layers,
        hierarchy.edges,
        rounds=args.rounds,
        method=args.crossing,
        angle_difference=args.angle_difference,
        exclude_center_spokes=args.exclude_center_spokes,
    )
    coordinates = assign_coordinates(embedding, method=args.coordinates)

    print(f"seed: {args.seed}")
    print(f"nodes: {len(nodes)}")
    print(f"edges: {len(edges)}")
    print(f"layers: {len(hierarchy.layers)}")
    print(f"crossings: {crossings_before} -> {embedding.crossings}")
    draw_radial_graph(
        nodes,
        edges,
        coordinates.cartesian,
        coordinates.polar,
        coordinates.radii,
        hierarchy.chains,
        coordinates.winding,
        reversed_edges,
        save_path=args.save,
        show=not args.no_show,
        paper_style=args.paper_style,
        quality=args.quality,
    )
    if args.save is not None:
        print(f"saved: {args.save}")


if __name__ == "__main__":
    main()

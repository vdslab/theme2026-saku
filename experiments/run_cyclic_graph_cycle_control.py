"""Keep a directed Hamiltonian cycle fixed while changing the other WS directions."""

import argparse
import json
from pathlib import Path
from random import Random

from run_cyclic_graph_suitability import METHODS, run, settings_for
from run_torus_study import payload
from torus_study.cyclic_inputs import cycle_arcs, manifest

COHORT = "cycle_control"


def protected_cases():
    for n in (20, 50):
        nodes = list(range(n))
        ring = cycle_arcs(nodes)
        reserved = {frozenset(edge) for edge in ring}
        for density in (2, 4):
            for seed in range(400, 404):
                p = (0.1, 0.3)[seed % 2]
                rng = Random(seed + 800_009)
                shortcuts = [
                    (u, (u + distance) % n)
                    for distance in range(2, density + 1)
                    for u in nodes
                ]
                present = reserved | {frozenset(edge) for edge in shortcuts}
                updated = []
                rewired = 0
                for u, v in shortcuts:
                    if rng.random() < p:
                        replacements = [
                            w
                            for w in nodes
                            if u != w and frozenset((u, w)) not in present
                        ]
                        if replacements:
                            present.remove(frozenset((u, v)))
                            v = rng.choice(replacements)
                            present.add(frozenset((u, v)))
                            rewired += 1
                    updated.append((u, v))
                aligned = [
                    (u, v) if (v - u) % n <= (u - v) % n else (v, u) for u, v in updated
                ]
                direction = Random(seed + 1_800_011)
                random = [
                    (u, v) if direction.randrange(2) else (v, u) for u, v in updated
                ]
                for family, arcs in (("ws_ring", aligned), ("ws_random", random)):
                    metadata = {
                        "rewiring": p,
                        "neighbors": density * 2,
                        "shortcuts_rewired": rewired,
                        "protected_cycle_length": n,
                    }
                    yield manifest(
                        COHORT, family, n, density, seed, ring + arcs, nodes, metadata
                    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--local-license", action="store_true")
    args = parser.parse_args()
    args.cohort = [COHORT]
    args.case_id = None
    args.methods = list(METHODS)
    args.dot = "dot"
    args.solve_seconds = 6
    args.extend_seconds = 30
    args.case_seconds = 360
    args.dot_seconds = 120
    config = args.output / "settings.json"
    if not config.exists():
        args.output.mkdir(parents=True, exist_ok=True)
        with (args.output / "inputs.jsonl").open("x", encoding="utf-8") as file:
            for case in protected_cases():
                print(payload(case), file=file)
        config.write_text(json.dumps(settings_for(args), indent=2) + "\n")
    run(args)


if __name__ == "__main__":
    main()

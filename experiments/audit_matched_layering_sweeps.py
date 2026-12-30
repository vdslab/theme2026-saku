"""Audit the selected layer counts by exhaustive fixed-layer solves."""

import argparse
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from run_layering_two_step import fixed
from run_torus_study import append
from torus_layout.models import Graph


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    run = parser.parse_args().run
    settings = json.loads((run / "settings.json").read_text())
    for path, digest in settings["source_sha256"].items():
        if hashlib.sha256(Path(path).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Source changed since the paired run: {path}")
    sweeps = run / "layer-sweeps.jsonl"
    sweeps.touch(exist_ok=False)
    args = SimpleNamespace(
        solver_seconds=settings["solver_seconds"], local_license=True
    )
    for line in (run / "inputs.jsonl").read_text().splitlines():
        case = json.loads(line)
        graph = Graph(
            tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
        )
        points = [fixed(graph, layers, args) for layers in range(2, case["nodes"] + 1)]
        append(sweeps, {"id": case["id"], "points": points})


if __name__ == "__main__":
    main()

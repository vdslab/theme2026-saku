"""Replay the joint seam ablation and greedy comparison on fixed embeddings."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import product
import json
from math import inf
from pathlib import Path
import platform
from random import Random
import signal
from statistics import median
import subprocess
from time import perf_counter

from benchmark_joint_seam import exhaustive, synthetic
from run_pipeline_ablation import geometry
from torus_layout import constants
from torus_layout.coordinates import assign_coordinates
from torus_layout.coordinates.blocks import UnsplitBlockOrderError
from torus_layout.crossing import count_crossings, optimize_joint_seam, reduce_crossings
from torus_layout.crossing.api import _process_boundaries
from torus_layout.crossing.joint_seam import _pair_costs
from torus_layout.crossing.seam import seam_score
from torus_layout.crossing.unwind import unwind_levels
from torus_layout.models import (
    CrossingResult,
    Graph,
    Layers,
    LayerAssignmentResult,
    SubdividedGraph,
)
from torus_layout.reporting import boundary_metrics
from torus_layout.subdivision import insert_dummy_nodes
from torus_study.stages import assignment_metrics, subdivision_metrics

ABLATION = Path("output/pipeline_ablation_20261202/measurements.jsonl")
PREVIOUS = "50883784b0dc8e468290df58c80e8ce8c1222f6c"
GENERATED = "output/block_bk_suitability_20261205/inputs.jsonl"
REPEATS = 5
TIMEOUT = 120
PREPARE_TIMEOUT = 360
BUILTIN = constants.DEFAULT_COORDINATE_METHOD
VARIANTS = ("unwind", "greedy", "greedy8", "joint")


def read_rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def dump(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def append(stream, value):
    stream.write(json.dumps(value, ensure_ascii=False, allow_nan=False) + "\n")
    stream.flush()


def source_inputs():
    for row in read_rows(ABLATION):
        full = row["outcomes"]["full"]
        yield {
            "id": row["case"],
            "cohort": "ablation",
            "family": row["family"],
            "graph": row["graph"],
            "nodes": row["nodes"],
            "edges": row["edges"],
            "assignment": {
                "layers": full["assignment"]["layers"],
                "ranks": full["ranks"],
                "wrap_edges": full["wrap_edges"],
            },
            "source": str(ABLATION),
        }
    previous = subprocess.check_output(
        ["git", "show", f"{PREVIOUS}:{GENERATED}"], text=True
    )
    counts = Counter()
    for row in map(json.loads, previous.splitlines()):
        if row["cohort"] != "generated" or row["nodes"] not in (20, 50):
            continue
        group = (row["family"], row["nodes"], row["edges"] // row["nodes"])
        if counts[group] == 3:
            continue
        counts[group] += 1
        yield {**row, "source": f"{PREVIOUS}:{GENERATED}"}
    assert len(counts) == 20 and all(count == 3 for count in counts.values()), counts


def prepare(case):
    graph = Graph(
        tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
    )
    saved = case["assignment"]
    wraps = set(map(tuple, saved["wrap_edges"]))
    assignment = LayerAssignmentResult(
        dict(saved["ranks"]), {e: e in wraps for e in graph.edges}, 0
    )
    assert not assignment_metrics(graph, assignment, saved["layers"], len(wraps))[
        "assignment_violations"
    ]
    sub = insert_dummy_nodes(graph, assignment)
    paths, subdivision = subdivision_metrics(graph, sub)
    assert not subdivision["unit_span_violations"], subdivision
    raw = reduce_crossings(sub, optimize_seams=False, unwind=False)
    return sub, paths, raw


def descend(tables, sizes, gaps, infeasible_penalty):
    def score(cost):
        return infeasible_penalty if cost == inf else cost

    while True:
        changed = False
        for i, size in enumerate(sizes):
            incoming = tables[i - 1][gaps[i - 1]]
            outgoing = tables[i]
            successor = gaps[(i + 1) % len(gaps)]
            costs = [
                score(incoming[a]) + score(outgoing[a][successor]) for a in range(size)
            ]
            best = min(range(size), key=costs.__getitem__)
            if costs[best] < costs[gaps[i]]:
                gaps[i] = best
                changed = True
        if not changed:
            return sum(
                tables[i][a][gaps[(i + 1) % len(gaps)]] for i, a in enumerate(gaps)
            )


def apply_cuts(sub, raw, layers, gaps):
    prefix = {
        u for layer, a in zip(layers, gaps, strict=True) for u in raw.order[layer][:a]
    }
    order = {
        layer: raw.order[layer][a:] + raw.order[layer][:a]
        for layer, a in zip(layers, gaps, strict=True)
    }
    winding = {
        e: raw.winding_numbers.get(e, 0) + (e[0] in prefix) - (e[1] in prefix)
        for e in sub.graph.edges
    }
    return CrossingResult(order, winding)


def greedy(sub, raw, starts):
    layers = sorted(raw.order)
    if len(layers) < 2 or not sub.graph.edges:
        return raw if seam_score(sub, raw, True)[0] == 0 else None
    sizes, _, tables = _pair_costs(sub, raw, layers)
    rng = Random(0)
    best, cut = inf, None
    for index in range(starts):
        gaps = [rng.randrange(size) if index else 0 for size in sizes]
        cost = descend(tables, sizes, gaps, len(sub.graph.edges) + 1)
        if cost < best:
            best, cut = cost, gaps
        if best == 0:
            break
    if cut is None:
        return None
    # At a feasible cut the existing per-band UNWIND selects the same offset as joint.
    result = unwind_levels(sub, apply_cuts(sub, raw, layers, cut))
    assert seam_score(sub, result, True) == (0, best)
    return result


def boundary(variant, sub, raw):
    if variant == "joint":
        return optimize_joint_seam(sub, raw)
    if variant == "unwind":
        return unwind_levels(sub, raw)
    return greedy(sub, raw, 1 if variant == "greedy" else 8)


def layout(sub, embedding):
    if embedding is None:
        return "no_feasible_cut_found", None
    if seam_score(sub, embedding, True)[0]:
        return "internal_seam", None
    try:
        return "ok", assign_coordinates(sub, embedding, method=BUILTIN)
    except UnsplitBlockOrderError:
        return "block_order_cycle", None


def measure(sub, raw, *, repeats, paths=None, case_index=0):
    variants = VARIANTS[case_index % 4 :] + VARIANTS[: case_index % 4]
    raw_crossings = count_crossings(sub, raw)
    measurements = {}
    for variant in variants:
        samples = []
        for _ in range(repeats):
            started = perf_counter()
            embedding = boundary(variant, sub, raw)
            samples.append(perf_counter() - started)
        metrics = {"boundary_seconds": median(samples), "samples_seconds": samples}
        if embedding is not None:
            crossings = count_crossings(sub, embedding)
            assert crossings == raw_crossings, (variant, raw_crossings, crossings)
            metrics.update(
                boundary_metrics(sub, embedding.winding_numbers),
                internal_seam_segments=seam_score(sub, embedding, True)[0],
                embedding_crossings=crossings,
            )
        feasible = embedding is not None and metrics["internal_seam_segments"] == 0
        metrics["boundary_feasible"] = feasible
        if variant == "joint" and not feasible:
            metrics["status"] = "infeasible"
        elif paths is None:
            metrics["status"] = "ok" if feasible else "no_feasible_cut_found"
        else:
            started = perf_counter()
            status, coordinates = layout(sub, embedding)
            metrics.update(status=status, coordinate_seconds=perf_counter() - started)
            if coordinates is not None:
                metrics["final"] = geometry(sub, paths, embedding, coordinates)
                for name in (
                    "x_seam_edges",
                    "x_seam_segments",
                    "x_seam_events",
                    "y_seam_edges",
                    "y_seam_segments",
                    "y_seam_events",
                ):
                    assert metrics["final"][name] == metrics[name], (variant, name)
            elif variant == "joint" and status == "block_order_cycle":
                fallback = _process_boundaries(
                    sub, raw, True, True, True, seam_method="legacy"
                )
                fallback_status, placed = layout(sub, fallback)
                metrics["legacy_fallback"] = {
                    "status": fallback_status,
                    "seams": seam_score(sub, fallback, True),
                }
                if placed is not None:
                    metrics["legacy_fallback"]["final"] = geometry(
                        sub, paths, fallback, placed
                    )
        measurements[variant] = metrics
    joint = measurements["joint"]
    for variant in VARIANTS[:-1]:
        item = measurements[variant]
        if item["boundary_feasible"]:
            assert joint["boundary_feasible"]
            item["gap_to_joint"] = item["y_seam_segments"] - joint["y_seam_segments"]
            assert item["gap_to_joint"] >= 0, (variant, item, joint)
    if measurements["greedy"]["boundary_feasible"]:
        assert (
            measurements["greedy8"]["gap_to_joint"]
            <= measurements["greedy"]["gap_to_joint"]
        )
    return {
        "raw": {
            **boundary_metrics(sub, raw.winding_numbers),
            "embedding_crossings": raw_crossings,
            "internal_seam_segments": seam_score(sub, raw, True)[0],
        },
        "layers": len(sub.layers),
        "max_width": max(map(len, sub.layers.values())),
        "segments": len(sub.graph.edges),
        "outcomes": measurements,
    }


def counterexample(strips):
    layers: Layers = {i: [2 * i, 2 * i + 1] for i in range(len(strips))}
    winding = {
        (layers[i][p], layers[(i + 1) % len(layers)][q]): w
        for i, strip in enumerate(strips)
        for p, q, w in strip
    }
    nodes = tuple(u for layer in layers.values() for u in layer)
    return SubdividedGraph(
        Graph(nodes, tuple(winding)), layers, {}, {}, nodes
    ), CrossingResult(layers, winding)


def verify(output):
    equal = ((0, 0, 0), (1, 1, 0))
    reward = ((0, 0, 0), (0, 1, -1), (1, 1, 0))
    opposite = ((0, 1, 0), (1, 0, 1))
    examples = {}
    for title, strips in {
        "strict_trap": (equal, equal, reward),
        "odd_cycle": (opposite,) * 3,
    }.items():
        sub, raw = counterexample(strips)
        layers = sorted(raw.order)
        sizes, _, tables = _pair_costs(sub, raw, layers)
        costs = {
            "".join(map(str, gaps)): seam_score(
                sub, unwind_levels(sub, apply_cuts(sub, raw, layers, gaps)), True
            )[1]
            for gaps in product(*(range(n) for n in sizes))
        }
        result = optimize_joint_seam(sub, raw)
        assert result is not None
        best = seam_score(sub, result, True)[1]
        assert exhaustive(sub, raw) == (0, best) and min(costs.values()) == best
        local_result = greedy(sub, raw, 1)
        assert local_result is not None
        local = seam_score(sub, local_result, True)[1]
        examples[title] = {
            "strips": strips,
            "tables": tables,
            "costs": costs,
            "unwind": costs["000"],
            "greedy": local,
            "joint": best,
        }
    assert examples["strict_trap"]["costs"] == {
        "000": 1,
        "001": 2,
        "010": 3,
        "011": 2,
        "100": 2,
        "101": 2,
        "110": 2,
        "111": 0,
    }
    assert examples["odd_cycle"]["joint"] == 1
    checks = []
    for layers, width, seed, feasible in product(
        (4, 5), (2, 3, 4), range(10), (False, True)
    ):
        # Widths 2 and 3 contain just one internal segment, which always admits a turn.
        if not feasible and width < 4:
            continue
        sub, raw = synthetic(width, seed, feasible=feasible, layer_count=layers)
        expected = exhaustive(sub, raw)
        result = optimize_joint_seam(sub, raw)
        actual = None if result is None else seam_score(sub, result, True)
        assert actual == expected and (actual is not None) == feasible, (
            layers,
            width,
            seed,
            feasible,
            expected,
            actual,
        )
        checks.append(
            {
                "layers": layers,
                "width": width,
                "seed": seed,
                "configured_feasible": feasible,
                "optimum": actual,
            }
        )
    dump(output / "oracle.json", {"checks": checks, "examples": examples})
    print(
        f"Oracle: {len(checks)} independent checks and {len(examples)} explicit examples",
        flush=True,
    )


def timeout(*_):
    raise TimeoutError("case exceeded the wall time limit")


def prepare_timed(case):
    signal.signal(signal.SIGALRM, timeout)
    signal.alarm(PREPARE_TIMEOUT)
    started = perf_counter()
    try:
        state = prepare(case)
    except TimeoutError:
        state = None
    finally:
        signal.alarm(0)
    seconds = perf_counter() - started
    print(
        f"Prepared {case['id']} in {seconds:.2f}s: {'ok' if state else 'timeout'}",
        flush=True,
    )
    return state, seconds


def run(args):
    output = args.output
    if args.resume:
        records_from_input = read_rows(output / "inputs.jsonl")
        previous = read_rows(output / "measurements.jsonl")
        settings = json.loads((output / "settings.json").read_text(encoding="utf-8"))
        if (settings["boundary_repeats"], settings["smoke"]) != (
            args.repeats,
            args.smoke,
        ):
            raise ValueError(
                "resume must use the original boundary repeats and smoke settings"
            )
    else:
        records_from_input = (
            read_rows(args.inputs) if args.inputs else list(source_inputs())
        )
        previous = []
        settings = {
            "machine": platform.machine(),
            "python": platform.python_version(),
            "boundary_repeats": args.repeats,
            "greedy_restarts": 8,
            "restart_seed": 0,
            "timeout_seconds": TIMEOUT,
            "rounds": constants.DEFAULT_ROUNDS,
            "coordinate_method": BUILTIN,
            "smoke": args.smoke,
        }
        output.mkdir(parents=True)
    cases = records_from_input[:2] if args.smoke else records_from_input
    if not args.resume:
        with (output / "inputs.jsonl").open("w", encoding="utf-8") as stream:
            for case in cases:
                append(stream, case)
        verify(output)
    completed = {row["id"] for row in previous}
    pending = [case for case in cases if case["id"] not in completed]
    settings["preparation_timeout_seconds"] = PREPARE_TIMEOUT
    settings.setdefault("batches", []).append(
        {"previous_cases": len(completed), "prepare_workers": args.prepare_workers}
    )
    dump(output / "settings.json", settings)
    if args.prepare_workers == 1:
        prepared = dict(
            zip(
                (case["id"] for case in pending),
                map(prepare_timed, pending),
                strict=True,
            )
        )
    else:
        with ProcessPoolExecutor(max_workers=args.prepare_workers) as pool:
            prepared = dict(
                zip(
                    (case["id"] for case in pending),
                    pool.map(prepare_timed, pending),
                    strict=True,
                )
            )
    signal.signal(signal.SIGALRM, timeout)
    with (output / "measurements.jsonl").open("a", encoding="utf-8") as stream:
        for index, case in enumerate(cases):
            if case["id"] in completed:
                continue
            header = {k: case[k] for k in ("id", "cohort", "family", "nodes", "edges")}
            state, header["shared_seconds"] = prepared.pop(case["id"])
            signal.alarm(TIMEOUT)
            try:
                if state is None:
                    values = {"status": "preparation_timeout", "outcomes": {}}
                else:
                    sub, paths, raw = state
                    values = measure(
                        sub, raw, repeats=args.repeats, paths=paths, case_index=index
                    )
            except TimeoutError as error:
                values = {"status": "timeout", "message": str(error), "outcomes": {}}
            finally:
                signal.alarm(0)
            append(stream, {**header, **values})
            print(
                case["id"],
                {
                    v: (m["status"], m.get("gap_to_joint"), m.get("y_seam_segments"))
                    for v, m in values["outcomes"].items()
                },
                flush=True,
            )
        widths, seeds = (
            ((8,), range(1)) if args.smoke else ((8, 16, 32, 64, 128), range(5))
        )
        for width, seed in product(widths, seeds):
            name = f"stress-{width}-{seed}"
            if name in completed:
                continue
            sub, raw = synthetic(width, seed)
            signal.alarm(TIMEOUT)
            try:
                values = measure(sub, raw, repeats=args.repeats, case_index=seed)
            except TimeoutError as error:
                values = {"status": "timeout", "message": str(error), "outcomes": {}}
            finally:
                signal.alarm(0)
            append(stream, {"id": name, "cohort": "stress", "seed": seed, **values})
            print(
                name,
                {v: m.get("gap_to_joint") for v, m in values["outcomes"].items()},
                flush=True,
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--prepare-workers", type=int, default=1)
    parser.add_argument("--repeats", type=int, default=REPEATS)
    args = parser.parse_args()
    if args.repeats < 1 or args.prepare_workers < 1:
        parser.error("--repeats and --prepare-workers must be positive")
    run(args)


if __name__ == "__main__":
    main()

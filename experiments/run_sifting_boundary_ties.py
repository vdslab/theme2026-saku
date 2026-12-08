"""Compare selection and local refinement at the same crossing count."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import platform
from random import Random
import signal
from statistics import median
import subprocess
from time import perf_counter
from typing import Any

import networkx as nx

from compare_pipeline_postprocessing import snapshot
from run_pipeline_ablation import geometry
from run_torus_study import append
from torus_layout import constants
from torus_layout.coordinates import assign_coordinates
from torus_layout.crossing import count_crossings, optimize_joint_seam
from torus_layout.crossing.global_sifting import (
    _strip_score,
    _trial_orders,
    sift_blocks,
)
from torus_layout.crossing.initialization import initial_orders
from torus_layout.crossing.lib.embedding import edges_by_directed_strip, map_node_layers
from torus_layout.crossing.seam import seam_score
from torus_layout.drawing import DrawingOptions
from torus_layout.models import CrossingResult, Graph, LayerAssignmentResult
from torus_layout.reporting import boundary_metrics
from torus_layout.subdivision import build_dummy_blocks, insert_dummy_nodes
from torus_study.drawing import save_comparison, torus_panel
from torus_study.stages import subdivision_metrics

ROOT = Path(__file__).resolve().parents[1]
ABLATION = Path("output/pipeline_ablation_20261202/measurements.jsonl")
HOLDOUT = Path(
    "output/torus_sifting_winding_oracle_20261126/restarts_long_edge_holdout_inputs.jsonl"
)
BUDGETS = (1, 4, 8, 16)
START_SECONDS = 15
REFINE_SECONDS = 6
DRAW_SECONDS = 10
FAST = dict(
    sparse_candidates=True,
    integer_scoring=True,
    cache_strip_scores=True,
    incremental_orders=True,
    incremental_scores=True,
)
COORDINATE_METHOD = "brandes_koepf_blocks_unsplit"


def lines(path):
    with path.open() as stream:
        return [json.loads(line) for line in stream]


def controlled(n, span_family, seed):
    rng = Random(seed)
    layers = n // 4
    nodes = list(range(n))
    ranks = [u % layers for u in nodes]
    ring = list(zip(nodes, nodes[1:] + nodes[:1], strict=True))
    spans = range(1, 3) if span_family == "short" else range(3, 6)
    candidates = [
        (u, v)
        for u, v in product(nodes, repeat=2)
        if (ranks[v] - ranks[u]) % layers in spans and (u, v) not in ring
    ]
    edges = sorted(ring + rng.sample(candidates, n))
    return {
        "case": f"fixed-{n}-{span_family}-{seed}",
        "group": f"fixed-{span_family}",
        "graph": {"nodes": nodes, "edges": edges},
        "ranks": ranks,
        "seed": seed,
    }


def input_records():
    for record in lines(ROOT / ABLATION):
        full = record["outcomes"]["full"]
        ranks = dict(full["ranks"])
        yield {
            "case": record["case"],
            "group": (
                "ablation-public"
                if record["family"] == "public"
                else "ablation-generated"
            ),
            "graph": record["graph"],
            "ranks": [ranks[u] for u in record["graph"]["nodes"]],
            "wrap_edges": full["wrap_edges"],
            "reference": str(ABLATION),
            "expected_start_zero": {
                k: full["final"][k] for k in ("y_seam_segments", "geometric_crossings")
            },
        }
    for record in lines(ROOT / HOLDOUT):
        yield {
            "case": record["id"],
            "group": "restart-holdout",
            "graph": record["graph"],
            "ranks": record["specified_ranks"],
            "reference": str(HOLDOUT),
        }
    for n, span_family, seed in product((24, 48, 96), ("short", "long"), range(6)):
        yield controlled(n, span_family, seed)


def subdivide(record):
    graph = Graph(
        tuple(record["graph"]["nodes"]), tuple(map(tuple, record["graph"]["edges"]))
    )
    ranks = dict(zip(graph.nodes, record["ranks"], strict=True))
    if "wrap_edges" in record:
        listed = set(map(tuple, record["wrap_edges"]))
        flags = {e: e in listed for e in graph.edges}
    else:
        flags = {(u, v): ranks[u] > ranks[v] for u, v in graph.edges}
    sub = insert_dummy_nodes(graph, LayerAssignmentResult(ranks, flags, 0))
    paths, stats = subdivision_metrics(graph, sub)
    if stats["unit_span_violations"]:
        raise ValueError(f"Invalid fixed assignment for {record['case']}: {stats}")
    return sub, paths, stats


def starting_orders(order, case, count):
    rng = Random(int.from_bytes(sha256(case.encode()).digest()[:8], "big"))
    yield "barycenter", order
    for index in range(1, count):
        if index % 2:
            yield (
                "random",
                {
                    layer: rng.sample(nodes, len(nodes))
                    for layer, nodes in order.items()
                },
            )
        else:
            perturbed = {layer: nodes.copy() for layer, nodes in order.items()}
            for nodes in perturbed.values():
                for _ in range(max(1, len(nodes) // 4)):
                    if len(nodes) > 1:
                        left = rng.randrange(len(nodes))
                        right = (left + 1) % len(nodes)
                        nodes[left], nodes[right] = nodes[right], nodes[left]
            yield "perturbed", perturbed


def run_start(sub, order, kind):
    deadline = perf_counter() + START_SECONDS
    timed_out = False
    rounds = []
    candidates = 0
    observer_seconds = 0.0

    def stop():
        nonlocal timed_out
        timed_out = perf_counter() - observer_seconds >= deadline
        return timed_out

    def observe(layer_order, winding):
        nonlocal observer_seconds
        started = perf_counter()
        rounds.append(count_crossings(sub, CrossingResult(layer_order, winding)))
        observer_seconds += perf_counter() - started

    def count():
        nonlocal candidates
        candidates += 1

    started = perf_counter()
    raw = CrossingResult(
        *sift_blocks(
            sub,
            order,
            sorted(sub.layers),
            constants.DEFAULT_ROUNDS,
            **FAST,
            should_stop=stop,
            on_round_start=lambda _, o, w: observe(o, w) if not rounds else None,
            on_round_end=observe,
            on_candidate=count,
        )
    )
    elapsed = perf_counter() - started - observer_seconds
    crossings = count_crossings(sub, raw)
    if rounds and (
        crossings > rounds[-1] or any(a < b for a, b in zip(rounds, rounds[1:]))
    ):
        raise ValueError("Sifting increased the crossing count")
    cut, cut_seconds = cut_embedding(sub, raw, crossings)
    signature = sha256(
        repr((raw.order, sorted(raw.winding_numbers.items()))).encode()
    ).hexdigest()
    return (
        {
            "start": kind,
            "status": "timeout" if timed_out else "ok",
            "crossings": crossings,
            "sifting_seconds": elapsed,
            "scored_positions": candidates,
            "trajectory": rounds,
            "signature": signature,
            "dp_seconds": cut_seconds,
            "dp_status": "ok" if cut else "infeasible",
            **(boundary_metrics(sub, cut.winding_numbers) if cut else {}),
        },
        raw,
        cut,
    )


def cut_embedding(sub, raw, crossings, *, audit=True):
    started = perf_counter()
    cut = optimize_joint_seam(sub, raw)
    elapsed = perf_counter() - started
    if cut is not None and audit:
        if count_crossings(sub, cut) != crossings or seam_score(sub, cut, True)[0]:
            raise ValueError(
                "Boundary DP altered crossings or produced internal seam segments"
            )
    return cut, elapsed


def refine(sub, raw, cut, crossings):
    """Try equal-crossing block insertions, keeping only strict seam improvements."""
    start = perf_counter()
    dp_checks, scored, accepted = 0, 0, 0
    initial_seams = seam_score(sub, cut, True)[1]
    best_seams = initial_seams
    layers = sorted(raw.order)
    blocks = build_dummy_blocks(sub)
    node_block = {node: block for block, nodes in enumerate(blocks) for node in nodes}
    node_layer = map_node_layers(raw.order)
    positions = [{node_layer[node]: node for node in nodes} for nodes in blocks]
    edges = list(sub.graph.edges)
    strips = edges_by_directed_strip(raw.order, layers, edges)
    outer = {e for e in edges if not set(e) <= sub.dummy_nodes}
    by_block = defaultdict(lambda: defaultdict(set))
    for pair, segments in strips.items():
        for edge in segments:
            for node in edge:
                by_block[node_block[node]][pair].add(edge)

    def proposals(state):
        precedence = nx.DiGraph()
        precedence.add_nodes_from(range(len(blocks)))
        for nodes in state.order.values():
            local = [node_block[n] for n in nodes]
            precedence.add_edges_from(zip(local, local[1:]))
        sequence = list(nx.lexicographical_topological_sort(precedence))
        for block in sequence:
            affected = by_block[block]
            if not affected:
                continue
            before = sum(
                _strip_score(
                    state.order,
                    state.winding_numbers,
                    pair,
                    strips[pair],
                    set(),
                    moving=moving,
                    integer_scoring=True,
                )[0]
                for pair, moving in affected.items()
            )
            remaining = [other for other in sequence if other != block]
            for _, updated in _trial_orders(
                state.order, positions[block], block, remaining, node_block, True, True
            ):
                order = state.order | updated
                score, offsets = 0, {}
                for pair, moving in affected.items():
                    cost, chosen = _strip_score(
                        order,
                        state.winding_numbers,
                        pair,
                        strips[pair],
                        moving & outer,
                        outgoing=pair[0] in positions[block],
                        moving=moving,
                        integer_scoring=True,
                    )
                    score += cost
                    offsets.update(chosen)
                yield (
                    CrossingResult(order, state.winding_numbers | offsets)
                    if score == before and (order != state.order or offsets)
                    else None
                )

    status = "local_minimum"
    while best_seams and accepted < 3:
        found = None
        target = best_seams
        for trial in proposals(raw):
            if perf_counter() - start >= REFINE_SECONDS:
                status = "timeout"
                break
            scored += 1
            if trial is None:
                continue
            dp_checks += 1
            candidate, _ = cut_embedding(sub, trial, crossings, audit=False)
            if candidate is not None:
                internal, seams = seam_score(sub, candidate, True)
                if internal:
                    raise ValueError("Refinement produced internal seam segments")
                if seams < target:
                    found = (trial, candidate)
                    target = seams
                    if not seams:
                        break
        if found is None:
            break
        raw, cut = found
        best_seams = target
        accepted += 1
        if status == "timeout":
            break
    if not best_seams:
        status = "zero"
    elif accepted == 3:
        status = "move_limit"
    if count_crossings(sub, raw) != crossings or count_crossings(sub, cut) != crossings:
        raise ValueError("Refinement did not keep the reference crossing count")
    return cut, {
        "status": status,
        "seconds": perf_counter() - start,
        "scored_positions": scored,
        "dp_checks": dp_checks,
        "accepted": accepted,
        "saved_segments": initial_seams - best_seams,
    }


def drawing_timeout(*_):
    raise TimeoutError(
        "Coordinate assignment and measurement exceeded the drawing budget"
    )


def evaluate_drawing(sub, paths, cut):
    previous = signal.signal(signal.SIGALRM, drawing_timeout)
    signal.setitimer(signal.ITIMER_REAL, DRAW_SECONDS)
    try:
        coordinates = assign_coordinates(sub, cut, method=COORDINATE_METHOD)
        values = geometry(sub, paths, cut, coordinates)
        crossings = count_crossings(sub, cut)
        return {
            "status": "ok",
            **values,
            "geometric_minus_embedding": values["geometric_crossings"] - crossings,
            "order": cut.order,
            "winding": [[u, v, w] for (u, v), w in cut.winding_numbers.items() if w],
        }
    except (ValueError, TimeoutError) as error:
        return {"status": type(error).__name__, "error": str(error)}
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def select(attempts, limit) -> dict[str, Any]:
    # A partial start remains a valid candidate and is labeled in the raw data.
    viable = [i for i, row in enumerate(attempts[:limit]) if row["dp_status"] == "ok"]
    if not viable:
        return {"status": "no_feasible_cut"}
    first = min(viable, key=lambda i: attempts[i]["crossings"])
    ties = [
        i for i in viable if attempts[i]["crossings"] == attempts[first]["crossings"]
    ]
    best = min(ties, key=lambda i: attempts[i]["y_seam_segments"])
    return {
        "status": "ok",
        "first": first,
        "best": best,
        "ties": len(ties),
        "distinct_ties": len({attempts[i]["signature"] for i in ties}),
        "crossings": attempts[first]["crossings"],
        "first_segments": attempts[first]["y_seam_segments"],
        "best_segments": attempts[best]["y_seam_segments"],
        "saved_segments": attempts[first]["y_seam_segments"]
        - attempts[best]["y_seam_segments"],
        "sifting_seconds": sum(row["sifting_seconds"] for row in attempts[:limit]),
        "extra_tie_dp_seconds": sum(
            attempts[i]["dp_seconds"] for i in ties if i != first
        ),
    }


def evaluate(record, starts, smoke):
    sub, paths, stats = subdivide(record)
    initial = initial_orders(sub.layers, sorted(sub.layers), list(sub.graph.edges))[0]
    results = [
        run_start(sub, order, kind)
        for kind, order in starting_orders(initial, record["case"], starts)
    ]
    attempts, raw, cuts = zip(*results, strict=True)
    equivalence_checks = 0
    if smoke:
        for (_, order), embedding in zip(
            starting_orders(initial, record["case"], starts), raw, strict=True
        ):
            expected = CrossingResult(
                *sift_blocks(sub, order, sorted(sub.layers), constants.DEFAULT_ROUNDS)
            )
            if expected != embedding:
                raise ValueError(f"Optimized kernel diverged on {record['case']}")
            equivalence_checks += 1
    budgets = {
        n: select(attempts, n) for n in (*filter(lambda n: n < starts, BUDGETS), starts)
    }
    final = budgets[starts]
    drawings = {}
    refinement = None
    if final["status"] == "ok":
        first, best = final["first"], final["best"]
        refined, refinement = refine(sub, raw[best], cuts[best], final["crossings"])
        cache = {}
        for variant, cut in (
            ("default", cuts[0]),
            ("first", cuts[first]),
            ("best", cuts[best]),
            ("refined", refined),
        ):
            if cut is None:
                drawings[variant] = {"status": "no_feasible_cut"}
            else:
                if id(cut) not in cache:
                    cache[id(cut)] = evaluate_drawing(sub, paths, cut)
                drawings[variant] = cache[id(cut)]
    replay = None
    if "expected_start_zero" in record:
        default = drawings.get("default", {})
        replay = (
            "match"
            if all(
                default.get(key) == expected
                for key, expected in record["expected_start_zero"].items()
            )
            else "mismatch"
        )
    return {
        "case": record["case"],
        "group": record["group"],
        "nodes": len(record["ranks"]),
        "stats": stats,
        "attempts": attempts,
        "budgets": budgets,
        "refinement": refinement,
        "drawings": drawings,
        "equivalence_checks": equivalence_checks,
        "baseline_replay": replay,
    }


def summarize(rows, starts):
    result = {}
    for group in ("all", *sorted({r["group"] for r in rows})):
        subset = [r for r in rows if group in ("all", r["group"])]
        attempts = [a for r in subset for a in r["attempts"]]
        result[group] = {
            "inputs": len(subset),
            "starts": len(attempts),
            "start_status": Counter(a["status"] for a in attempts),
            "dp_status": Counter(a["dp_status"] for a in attempts),
            "baseline_replay": Counter(
                r["baseline_replay"] for r in subset if r["baseline_replay"] is not None
            ),
            "kernel_equivalence_checks": sum(r["equivalence_checks"] for r in subset),
        }
        for n in (*filter(lambda n: n < starts, BUDGETS), starts):
            records = [
                r["budgets"][n] for r in subset if r["budgets"][n]["status"] == "ok"
            ]
            if records:
                saves = [b["saved_segments"] for b in records]
                result[group][n] = {
                    "pairs": len(records),
                    "tied_inputs": sum(b["ties"] > 1 for b in records),
                    "distinct_tied_inputs": sum(
                        b["distinct_ties"] > 1 for b in records
                    ),
                    "improved": sum(s > 0 for s in saves),
                    "segments_saved": sum(saves),
                    "median_if_improved": median([s for s in saves if s] or [0]),
                    "max_saved": max(saves),
                    "median_sifting_seconds": median(
                        b["sifting_seconds"] for b in records
                    ),
                    "median_extra_dp_seconds": median(
                        b["extra_tie_dp_seconds"] for b in records
                    ),
                }
        refinements = [r["refinement"] for r in subset if r["refinement"] is not None]
        result[group]["refinement"] = {
            "status": Counter(r["status"] for r in refinements),
            "improved": sum(r["saved_segments"] > 0 for r in refinements),
            "segments_saved": sum(r["saved_segments"] for r in refinements),
            "max_saved": max((r["saved_segments"] for r in refinements), default=0),
            "median_seconds": median([r["seconds"] for r in refinements] or [0]),
        }
        result[group]["drawing_status"] = {
            label: Counter(
                r["drawings"].get(label, {}).get("status", "not_started")
                for r in subset
            )
            for label in ("default", "first", "best", "refined")
        }
        for left, right in (
            ("default", "first"),
            ("first", "best"),
            ("best", "refined"),
            ("first", "refined"),
        ):
            pairs = [
                (r["drawings"][left], r["drawings"][right])
                for r in subset
                if all(
                    r["drawings"].get(label, {}).get("status") == "ok"
                    for label in (left, right)
                )
            ]
            metrics = {}
            for name in (
                "geometric_crossings",
                "y_seam_segments",
                "y_seam_edges",
                "y_seam_events",
                "x_seam_edges",
                "bends",
                "fundamental_area",
                "total_edge_length",
            ):
                deltas = [b[name] - a[name] for a, b in pairs]
                if deltas:
                    metrics[name] = {
                        "decreased": sum(d < 0 for d in deltas),
                        "increased": sum(d > 0 for d in deltas),
                        "tied": sum(d == 0 for d in deltas),
                        "median_delta": median(deltas),
                    }
            result[group][f"{left}_to_{right}"] = {"pairs": len(pairs), **metrics}
    return result


def save_figure(output, records, row, filename, variants):
    sub, _, _ = subdivide(records[row["case"]])
    options = DrawingOptions(tile_surroundings=True, surrounding_opacity=0.5, dpi=160)
    panels = []
    labels = {
        "first": "First minimum-crossing result",
        "best": "Best boundary count among ties",
        "refined": "After equal-crossing block moves",
    }
    for variant in variants:
        draw = row["drawings"][variant]
        cut = CrossingResult(
            {int(k): v for k, v in draw["order"].items()},
            {(u, v): w for u, v, w in draw["winding"]},
        )
        coords = assign_coordinates(sub, cut, method=COORDINATE_METHOD)
        label = (
            f"{labels[variant]}\n{draw['geometric_crossings']} crossings, "
            f"{draw['y_seam_edges']} edges across the top/bottom boundary"
        )
        panels.append(
            (
                torus_panel(sub, cut, coords, options=options, inches_per_unit=0.32),
                label,
            )
        )
    save_comparison(output / filename, panels, title=row["case"], vertical=True)


def render_examples(output, records, rows):
    valid = [
        r
        for r in rows
        if all(
            r["drawings"].get(k, {}).get("status") == "ok"
            for k in ("first", "best", "refined")
        )
        and r["nodes"] <= 48
    ]
    demonstrations = (
        ("tie_selection.png", "first", "best", "y_seam_segments", -1),
        ("equal_crossing_moves.png", "best", "refined", "y_seam_segments", -1),
        ("bend_tradeoff.png", "first", "refined", "bends", 1),
    )
    examples = {}
    for filename, left, right, metric, sign in demonstrations:

        def effect(row):
            a, b = (row["drawings"][k][metric] for k in (left, right))
            return sign * (b - a)

        options = (
            valid
            if sign < 0
            else [
                r
                for r in valid
                if r["drawings"][left]["y_seam_segments"]
                > r["drawings"][right]["y_seam_segments"]
            ]
        )
        representative = min(
            options, key=lambda r: (-effect(r), r["nodes"], r["case"]), default=None
        )
        if representative is not None and effect(representative) > 0:
            save_figure(output, records, representative, filename, (left, right))
            examples[filename] = {
                "case": representative["case"],
                "variants": [left, right],
            }
    return examples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    records = list(input_records())
    if args.smoke:
        records = [
            next(r for r in records if r["group"] == group)
            for group in (
                "ablation-generated",
                "ablation-public",
                "restart-holdout",
                "fixed-long",
            )
        ]
    starts = 4 if args.smoke else BUDGETS[-1]
    args.output.mkdir(parents=True)
    for record in records:
        append(args.output / "inputs.jsonl", record)
    settings = {
        "base_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip(),
        "script_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "workers": args.workers,
        "starts": starts,
        "rounds": constants.DEFAULT_ROUNDS,
        "start_seconds": START_SECONDS,
        "refine_seconds": REFINE_SECONDS,
        "draw_seconds": DRAW_SECONDS,
        "coordinate_method": COORDINATE_METHOD,
        "sifting_options": FAST,
        "solver": None,
        "smoke": args.smoke,
    }
    (args.output / "settings.json").write_text(json.dumps(settings, indent=2) + "\n")
    rows = []
    started = perf_counter()
    with (
        (args.output / "run.log").open("w") as log,
        ProcessPoolExecutor(args.workers) as executor,
    ):
        pending = {
            executor.submit(evaluate, r, starts, args.smoke): r["case"] for r in records
        }
        for future in as_completed(pending):
            row = future.result()
            rows.append(row)
            append(args.output / "measurements.jsonl", row)
            selected = row["budgets"][starts]
            line = (
                f"{len(rows)}/{len(records)} {pending[future]} {selected['status']} "
                f"tie_saved={selected.get('saved_segments')} "
                f"refined_saved={(row['refinement'] or {}).get('saved_segments')} "
                f"elapsed={perf_counter() - started:.1f}s"
            )
            print(line, flush=True)
            print(line, file=log, flush=True)
    summary = summarize(rows, starts)
    summary["examples"] = render_examples(
        args.output, {r["case"]: r for r in records}, rows
    )
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()

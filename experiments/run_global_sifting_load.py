"""Measure the two toroidal global-sifting searches without time limits."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import tempfile
from pathlib import Path
from time import perf_counter

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from run_global_sifting_parting_scan import (
    _eval_post_and_drawing,
    _generate_scaling_graph,
)
from sifting_paper_54 import sift_blocks_paper_54
from torus_study.drawing import load_panel, save_comparison

from torus_layout.crossing.global_sifting import sift_blocks
from torus_layout.crossing.initialization import initial_orders
from torus_layout.crossing.lib.crossings import count_all_crossings
from torus_layout.drawing import DrawingOptions, draw_layout

METHODS = ("paper_54_fast", "current_fast")
BASELINES = ("paper_54", "current_default")
ROUNDS = 5


def measure(method, sub, initial, layers):
    rounds = 0
    candidates = 0

    def end_round(_order, _winding):
        nonlocal rounds
        rounds += 1

    def visit_candidate():
        nonlocal candidates
        candidates += 1

    parting_tests = None
    tracked = None
    start = perf_counter()
    if method.startswith("paper_54"):
        order, winding, stats = sift_blocks_paper_54(
            sub, initial, layers, ROUNDS, optimize_work=method == "paper_54_fast"
        )
        elapsed = perf_counter() - start
        rounds = stats.rounds_completed
        candidates = stats.swap_steps + stats.wrap_steps
        parting_tests = stats.parting_tests
        tracked = stats.round_crossings[-1]
    else:
        fast = method == "current_fast"
        order, winding = sift_blocks(
            sub,
            initial,
            layers,
            ROUNDS,
            sparse_candidates=fast,
            incremental_orders=fast,
            incremental_scores=fast,
            cache_strip_scores=fast,
            integer_scoring=fast,
            on_round_end=end_round,
            on_candidate=visit_candidate,
        )
        elapsed = perf_counter() - start

    crossings = count_all_crossings(order, winding, layers, list(sub.graph.edges))
    if tracked is not None and tracked != crossings:
        raise AssertionError(
            f"{method}: incremental crossings {tracked} != {crossings}"
        )
    digest = hashlib.sha256(
        json.dumps(
            [order, sorted(winding.items(), key=lambda entry: repr(entry[0]))]
        ).encode()
    ).hexdigest()
    return (order, winding), {
        "method": method,
        "seconds": round(elapsed, 6),
        "embedding_crossings": crossings,
        "rounds": rounds,
        "position_steps": candidates,
        "parting_tests": parting_tests,
        "embedding_sha256": digest,
    }


def write_comparison(path, rows):
    with path.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def save_plot(path, paired):
    fig = Figure(figsize=(10, 4), layout="constrained")
    FigureCanvasAgg(fig)
    time_ax, quality_ax = fig.subplots(1, 2)
    for width, degree in sorted({(r["layer_width"], r["avg_out"]) for r in paired}):
        rows = [
            r for r in paired if (r["layer_width"], r["avg_out"]) == (width, degree)
        ]
        label = f"width {width}, out-degree {degree}"
        time_ax.scatter(
            [r["nodes"] for r in rows],
            [r["current_over_paper"] for r in rows],
            label=label,
        )
        quality_ax.scatter(
            [r["nodes"] for r in rows],
            [r["crossing_delta_pct"] for r in rows],
            label=label,
        )
    time_ax.axhline(1, color="grey", linewidth=1)
    time_ax.set(
        xlabel="Original vertices", ylabel="Current / paper runtime", yscale="log"
    )
    quality_ax.axhline(0, color="grey", linewidth=1)
    quality_ax.set(xlabel="Original vertices", ylabel="Current vs paper crossings (%)")
    time_ax.legend(fontsize=8)
    fig.savefig(path, dpi=150)


def representative(path, graph, sub, outcomes):
    options = DrawingOptions(
        draw_dummy_nodes=False,
        tile_surroundings=True,
        gray_out_surroundings=True,
        show_layer_labels=False,
        show_legend=False,
        figsize=(12, 4),
        dpi=110,
    )
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        panels = []
        metrics = {}
        for method in METHODS:
            post, coords, metrics[method] = _eval_post_and_drawing(
                graph, sub, *outcomes[method]
            )
            if coords is None:
                return metrics
            image = Path(tmp) / f"{method}.png"
            draw_layout(sub, post, coords, save_path=image, show=False, options=options)
            crossings = metrics[method]["geometric_crossings"]
            panels.append(
                (load_panel(image), f"{method} · {crossings} geometric crossings")
            )
        save_comparison(path, panels, title=path.stem)
        return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    output = args.output
    output.mkdir(parents=True, exist_ok=False)

    configs = [(48, 6, degree, 20261213) for degree in (2, 4)]
    if not args.smoke:
        configs += [
            (n, 5, degree, seed)
            for n in (100, 250, 500)
            for degree in (2, 4, 8)
            for seed in (20261213, 20261214)
        ]
        configs += [(500, 25, 4, seed) for seed in (20261213, 20261214)]
    source = Path(__file__).resolve()
    settings = {
        "platform": platform.platform(),
        "processor": platform.machine(),
        "python": platform.python_version(),
        "rounds": ROUNDS,
        "time_limit": None,
        "parallelism": 1,
        "configs": configs,
        "config_fields": ["nodes", "layer_width", "avg_out", "seed"],
        "source_sha256": {
            str(path.relative_to(source.parents[1])): hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
            for path in (
                source,
                source.with_name("sifting_paper_54.py"),
                source.with_name("run_global_sifting_parting_scan.py"),
                source.parents[1] / "src/torus_layout/crossing/global_sifting.py",
                source.parents[1] / "src/torus_layout/crossing/paper_sifting.py",
            )
        },
    }
    (output / "settings.json").write_text(json.dumps(settings, indent=2) + "\n")
    paired = []
    drawings = {}
    drawing_candidates = {}
    with (output / "measurements.jsonl").open("w", buffering=1) as raw:
        for index, (n, width, degree, seed) in enumerate(configs):
            case = f"n{n}_w{width}_d{degree}_s{seed}"
            graph, sub = _generate_scaling_graph(n, n // width, degree, seed)
            layers = sorted(sub.layers)
            edges = list(sub.graph.edges)
            initial = initial_orders(sub.layers, layers, edges)[0]
            metadata = {
                "case": case,
                "nodes": n,
                "edges": len(graph.edges),
                "layers": len(layers),
                "layer_width": width,
                "max_subdivided_layer_width": max(map(len, sub.layers.values())),
                "subdivided_nodes": len(sub.graph.nodes),
                "segments": len(edges),
                "avg_out": degree,
                "seed": seed,
            }
            methods = METHODS if index % 2 == 0 else METHODS[::-1]
            if n == 48 or (n in (100, 500) and degree == 2 and seed == 20261213):
                methods += BASELINES if index % 2 == 0 else BASELINES[::-1]
            results = {}
            outcomes = {}
            print(f"[{index + 1}/{len(configs)}] {case}", flush=True)
            for method in methods:
                print(f"  {method} started", flush=True)
                try:
                    outcomes[method], results[method] = measure(
                        method, sub, initial, layers
                    )
                except Exception as exc:
                    raw.write(
                        json.dumps(
                            {
                                **metadata,
                                "method": method,
                                "status": "error",
                                "error": repr(exc),
                            }
                        )
                        + "\n"
                    )
                    raise
                measurement = results[method]
                raw.write(
                    json.dumps({**metadata, **measurement, "status": "ok"}) + "\n"
                )
                print(
                    f"  {method}: {measurement['seconds']:.3f} s, "
                    f"{measurement['embedding_crossings']} crossings",
                    flush=True,
                )
            for fast, baseline in zip(METHODS, BASELINES):
                if baseline in outcomes and outcomes[baseline] != outcomes[fast]:
                    raise AssertionError(f"{case}: {fast} and {baseline} differ")
            paper, current = (results[method] for method in METHODS)
            pc, cc = paper["embedding_crossings"], current["embedding_crossings"]
            paired.append(
                {
                    **metadata,
                    "paper_seconds": paper["seconds"],
                    "current_seconds": current["seconds"],
                    "current_over_paper": round(
                        current["seconds"] / paper["seconds"], 6
                    ),
                    "paper_crossings": pc,
                    "current_crossings": cc,
                    "crossing_delta": cc - pc,
                    "crossing_delta_pct": round(100 * (cc - pc) / pc, 6)
                    if pc
                    else None,
                }
            )
            write_comparison(output / "paired.csv", paired)
            if (n in (48, 500) and degree == 2) or width == 25:
                drawing_candidates[case] = graph, sub, outcomes

    save_plot(output / "scaling.png", paired)
    for case, (graph, sub, outcomes) in drawing_candidates.items():
        try:
            drawings[case] = representative(
                output / f"{case}.png", graph, sub, outcomes
            )
        except (ValueError, RuntimeError) as exc:
            drawings[case] = {"error": str(exc)}
        print(f"  drawing {case}: {drawings[case]}", flush=True)
    (output / "drawings.json").write_text(json.dumps(drawings, indent=2) + "\n")


if __name__ == "__main__":
    main()

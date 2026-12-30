"""Render a replayable real-graph comparison slate and record solver outcomes."""

import argparse
import csv
import json
import os
import platform
import subprocess
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

import fitz
import gurobipy
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.patches import FancyArrowPatch

from layout_common.cycle_removal import remove_cycles
from paper_figures.drawings import draw_dot_axes, draw_radial_axes, draw_torus_axes
from run_real_graph_four_methods import CaseTimeout, _trace_solver, time_limit
from screen_real_feedback import MIN_BACKWARD, canonical_hash
from torus_layout.models import Graph, PipelineConfig
from torus_layout.pipeline import run_pipeline
from torus_study.framework import graphviz, radial_baseline
from torus_study.geometry import crossing_metrics, route_metrics, torus_routes
from torus_study.stages import subdivision_metrics


def revision():
    return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()


def reduce_arrowheads(ax):
    for patch in ax.patches:
        if isinstance(patch, FancyArrowPatch) and patch.get_mutation_scale() > 1:
            patch.set_mutation_scale(4.8)


def edges_of_cycle(cycle):
    return set(zip(cycle, (*cycle[1:], *cycle[:1])))


def draw_case(case, output, case_seconds, solve_seconds, local_license):
    graph = Graph(tuple(case["graph_nodes"]), tuple(map(tuple, case["graph_edges"])))
    if canonical_hash(graph.nodes, graph.edges) != case["graph_sha256"]:
        raise ValueError(f"Input fingerprint mismatch: {case['id']}")
    metrics = {}
    trace = []
    results = {}
    for method, run in (
        ("dot", lambda: graphviz(graph, "dot", min(30, case_seconds))),
        ("radial", lambda: radial_baseline(graph)),
    ):
        try:
            with time_limit(case_seconds):
                stats, (routes, _) = run()
            results[method] = routes
            metrics[method] = {"status": "ok", **stats}
        except CaseTimeout:
            metrics[method] = {"status": "timeout"}
        except (ValueError, RuntimeError, subprocess.SubprocessError) as error:
            metrics[method] = {"status": "error", "detail": str(error)}
    recorded_back = {
        m: r["reverse_direction_edges"]
        for m, r in metrics.items()
        if r["status"] == "ok"
    }
    if recorded_back != {m: case["backward"][m] for m in recorded_back}:
        raise ValueError(
            f"Baseline backward counts diverged from screening for {case['id']}"
        )
    record = {
        "id": case["id"],
        "name": case["name"],
        "family": case["family"],
        "pool": case["pool"],
        "nodes": case["nodes"],
        "edges": case["edges"],
        "graph_sha256": case["graph_sha256"],
        "source_url": case["source_url"],
        "mixed_loops": case["mixed_loops"],
        "methods": metrics,
        "solver": trace,
    }
    if max(recorded_back.values(), default=0) < MIN_BACKWARD:
        record["excluded"] = "no verified baseline has at least four backward arcs"
        return record
    result = None
    torus_paths = []
    try:
        with (
            time_limit(case_seconds),
            _trace_solver(solve_seconds, trace, local_license=local_license),
        ):
            result = run_pipeline(graph, PipelineConfig())
            if result:
                sub, embed, coords = (
                    result.subdivided,
                    result.crossing,
                    result.coordinates,
                )
                chains, _ = subdivision_metrics(graph, sub)
                torus_paths, bounds = torus_routes(chains, sub, embed, coords)
                metrics["torus"] = {
                    "status": "ok",
                    "layers": len(sub.layers),
                    "dummy_nodes": len(sub.dummy_nodes),
                    "seam_method_used": result.seam_method_used,
                    **crossing_metrics(torus_paths, bounds),
                    **route_metrics(torus_paths, bounds),
                }
                if case["mixed_loops"]:
                    witnesses = [case["long_cycle"], *case["short_cycle_witnesses"]]
                    spans_by_cycle = []
                    for cycle in witnesses:
                        edges = sorted(edges_of_cycle(cycle))
                        spans = [len(chains[edge]) - 1 for edge in edges]
                        if any(span <= 0 for span in spans) or sum(spans) % len(
                            sub.layers
                        ):
                            raise ValueError(
                                "Cycle span does not sum to a positive number of periods"
                            )
                        spans_by_cycle.append({"edges": edges, "spans": spans})
                    record["witness_spans"] = spans_by_cycle
            else:
                metrics["torus"] = {"status": "no_assignment"}
    except CaseTimeout:
        metrics["torus"] = {"status": "timeout"}
    except (ValueError, RuntimeError, gurobipy.GurobiError) as error:
        metrics["torus"] = {"status": "error", "detail": str(error)}

    for variant in ("clean", "witness") if case["mixed_loops"] else ("clean",):
        if variant == "witness" and metrics["torus"]["status"] != "ok":
            continue
        fig, axes = plt.subplots(1, 3, figsize=(7, 2.75))
        fig.subplots_adjust(left=0.025, right=0.975, top=0.73, bottom=0.05, wspace=0.12)
        name = case["name"]
        if len(name) > 66:
            name = name[:63] + "…"
        title = f"{name} ({case['nodes']} nodes, {case['edges']} arcs)"
        fig.suptitle(title, fontsize=11, y=0.98)
        ref = f"{case['family']}  |  {case['id']}"
        if variant == "witness":
            ref = f"{ref}  |  long {len(case['long_cycle'])}; touching short {case['touching_short_cycles']}"
        fig.text(0.5, 0.86, ref, ha="center", fontsize=7.5)
        for method, ax in zip(("dot", "radial", "torus"), axes, strict=True):
            stat = metrics[method]
            if stat["status"] != "ok":
                ax.text(
                    0.5,
                    0.5,
                    stat["status"],
                    ha="center",
                    va="center",
                    transform=ax.transAxes,
                )
                ax.set_axis_off()
                continue
            style = {"show_labels": False, "node_radius_pt": 1.75, "edge_width": 0.66}
            if method == "dot":
                draw_dot_axes(ax, graph, results[method], **style)
            elif method == "radial":
                rev = set(remove_cycles(graph.nodes, graph.edges).reversed_edges)
                draw_radial_axes(ax, graph, results[method], rev, **style)
            else:
                draw_torus_axes(ax, sub, embed, coords, tile_mode="band", **style)
                if variant == "witness":
                    long_edges = edges_of_cycle(case["long_cycle"])
                    short_edges = set().union(
                        *(
                            edges_of_cycle(cycle)
                            for cycle in case["short_cycle_witnesses"]
                        )
                    )
                    for edges, color, pattern in (
                        (long_edges, "#0072B2", "-"),
                        (short_edges, "#AA3377", (0, (2, 2))),
                    ):
                        pieces = [
                            seg
                            for route in torus_paths
                            if route.edge in edges
                            for seg in route.pieces
                        ]
                        ax.add_collection(
                            LineCollection(
                                pieces,
                                colors=color,
                                linestyles=pattern,
                                linewidths=1.6,
                                zorder=3.5,
                            )
                        )
            reduce_arrowheads(ax)
            slot = ax.get_position(original=True)
            directed = (
                f"{stat['reverse_direction_edges']} backward"
                if method != "torus"
                else f"{stat['x_seam_edges']} layer / {stat['y_seam_edges']} within-layer wraps"
            )
            fig.text(
                (slot.x0 + slot.x1) / 2,
                0.77,
                f"{method}  |  {stat['geometric_crossings']} crossings\n{directed}",
                ha="center",
                va="bottom",
                fontsize=7.4,
            )
        fig.savefig(output / f"{variant}-{case['id']}.pdf")
        plt.close(fig)
    return record


def compose(paths, dest, annotated):
    if not paths:
        return
    with fitz.open() as book:
        for i, path in enumerate(paths):
            if i % 3 == 0:
                page = book.new_page(width=612, height=792)
                title = (
                    "Cycle witnesses: blue = long; magenta dashes = short"
                    if annotated
                    else "Real feedback graphs: visual review slate"
                )
                page.insert_text((44, 30), title, fontsize=12)
            y = 47 + (i % 3) * 242
            with fitz.open(path) as panel:
                page.show_pdf_page(fitz.Rect(36, y, 576, y + 214), panel, 0)
        book.save(dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("screening", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--solve-seconds", type=float, default=10.0)
    parser.add_argument("--case-seconds", type=float, default=60.0)
    parser.add_argument("--case", action="append")
    parser.add_argument("--local-license", action="store_true")
    args = parser.parse_args()
    raw = args.screening.read_bytes()
    screened = json.loads(raw)
    indexed = {case["id"]: case for case in screened["cases"] if case["eligible"]}
    selected = [indexed[key] for key in args.case or screened["selected"]]
    args.output.mkdir(parents=True, exist_ok=True)
    panels = args.output / "panels"
    panels.mkdir(exist_ok=True)
    plt.rcParams.update({"pdf.fonttype": 42, "font.family": "DejaVu Sans"})
    config = {
        "source_revision": revision(),
        "render_script_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "screening_sha256": sha256(raw).hexdigest(),
        "screening_source_revisions": screened["source_revisions"],
        "graphviz": subprocess.check_output(
            ["dot", "-V"], stderr=subprocess.STDOUT, text=True
        ).strip(),
        "gurobi": gurobipy.gurobi.version(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "hash_seed": os.getenv("PYTHONHASHSEED"),
        "seconds_per_model": args.solve_seconds,
        "seconds_per_method": args.case_seconds,
        "solver_threads": 1,
        "solver_seed": 0,
        "methods": ("dot", "radial", "torus"),
        "torus_config": asdict(PipelineConfig()),
        "cases": [r["id"] for r in selected],
    }
    (args.output / "settings.json").write_text(json.dumps(config, indent=2) + "\n")
    records = []
    for case in selected:
        record = draw_case(
            case, panels, args.case_seconds, args.solve_seconds, args.local_license
        )
        records.append(record)
        (args.output / "results.json").write_text(json.dumps(records, indent=2) + "\n")
        print(
            case["id"],
            {m: r["status"] for m, r in record["methods"].items()},
            flush=True,
        )
    with (args.output / "summary.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            (
                "id",
                "name",
                "pool",
                "n",
                "m",
                "mixed_loops",
                "long_witness",
                "touching_short",
                "dot_back",
                "radial_back",
                "torus_layer_wrap",
                "torus_within_wrap",
                "dot_cross",
                "radial_cross",
                "torus_cross",
                "torus_status",
            )
        )
        for row in records:
            m = row["methods"]
            case = indexed[row["id"]]
            writer.writerow(
                [
                    *(
                        row[k]
                        for k in ("id", "name", "pool", "nodes", "edges", "mixed_loops")
                    ),
                    len(case["long_cycle"]),
                    case["touching_short_cycles"],
                    m.get("dot", {}).get("reverse_direction_edges"),
                    m.get("radial", {}).get("reverse_direction_edges"),
                    m.get("torus", {}).get("x_seam_edges"),
                    m.get("torus", {}).get("y_seam_edges"),
                    *(
                        m.get(method, {}).get("geometric_crossings")
                        for method in ("dot", "radial", "torus")
                    ),
                    m.get("torus", {}).get("status", "excluded"),
                ]
            )
    for variant, name in (
        ("clean", "comparison.pdf"),
        ("witness", "cycle-witnesses.pdf"),
    ):
        paths = [panels / f"{variant}-{r['id']}.pdf" for r in records]
        compose(
            [p for p in paths if p.is_file()], args.output / name, variant == "witness"
        )


if __name__ == "__main__":
    main()

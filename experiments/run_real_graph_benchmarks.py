"""Screen native directed benchmarks and score the default torus layout against dot."""

import argparse
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
from xml.etree import ElementTree as ET
from time import perf_counter
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any
from urllib.parse import quote
from zipfile import ZipFile

import gurobipy as gp
import networkx as nx

from torus_layout.drawing import DrawingOptions, create_context_image
from torus_layout.models import Graph
from torus_study import framework
from torus_study.stages import coordinate_metrics, crossing_metrics, record_solver

AQUANET = "https://github.com/davtorre/AquaNet"
NORTH = "output/torus_experiment_20261120/benchmark_sources/raw/att"
SAMPSON = "output/torus_validation_20261120/sources/sampson.zip"
GALLERY_DATA = {
    "go-package": "software dependency",
    "kennedyanc": "genealogy",
    "Linux_kernel_diagram": "software architecture model",
    "pprof": "profile",
    "profile": "profile",
    "lion_share": "genealogy",
    "unix": "software genealogy",
    "world": "system model",
    "switch": "architecture model",
    "sdh": "architecture model",
    "bazel": "build example",
    "ninja": "build example",
}


def load_dot(raw):
    # dot_json parses DOT without assigning coordinates. Cluster objects are structural only.
    result = subprocess.run(
        ["dot", "-Tdot_json"],
        input=raw,
        capture_output=True,
        check=True,
        timeout=8,
    )
    parsed = json.loads(result.stdout)
    cls = nx.MultiDiGraph if parsed["directed"] else nx.MultiGraph
    graph = cls()
    nodes = {
        item["_gvid"]: item["name"]
        for item in parsed.get("objects", [])
        if "nodes" not in item and "edges" not in item
    }
    graph.add_nodes_from(nodes.values())
    graph.add_edges_from(
        (nodes[e["tail"]], nodes[e["head"]])
        for e in parsed.get("edges", [])
        if e.get("style") != "invis"
    )
    return graph


def load_graphml(raw, force_directed=False):
    if not force_directed:
        return nx.read_graphml(BytesIO(raw))
    legacy = ET.fromstring(raw)
    contents = legacy.find("graph")
    if contents is None:
        return nx.read_graphml(BytesIO(raw))
    graph = nx.MultiDiGraph()
    graph.add_nodes_from(item.attrib["id"] for item in contents.findall("node"))
    graph.add_edges_from(
        (e.attrib["source"], e.attrib["target"]) for e in contents.findall("edge")
    )
    return graph


def load_netz_csv(raw):
    with ZipFile(BytesIO(raw)) as archive:
        names = archive.namelist()
        edges_name = next(name for name in names if name.endswith("edges.csv"))
        vertex_name = next(name for name in names if name.endswith("nodes.csv"))
        graph = nx.MultiDiGraph()
        reader = csv.reader(archive.read(vertex_name).decode().splitlines())
        next(reader)
        graph.add_nodes_from(row[0] for row in reader)
        reader = csv.reader(archive.read(edges_name).decode().splitlines())
        next(reader)
        graph.add_edges_from((row[0], row[1]) for row in reader)
        return graph


def sources(cache) -> Iterator[tuple[str, str, str, str, bytes | None, Any, Any]]:
    with ZipFile(cache / "aquanet.zip") as archive:
        revision = archive.comment.decode()
        for member in sorted(archive.namelist()):
            if member.endswith(".graphml"):
                name = Path(member).stem
                relative = member.split("/", 1)[1]
                uri = f"{AQUANET}/blob/{revision}/{quote(relative)}"
                yield (
                    "aquanet",
                    name,
                    uri,
                    relative,
                    archive.read(member),
                    load_graphml,
                    "food web",
                )
    north_directory = Path(NORTH)
    provenance = json.loads(
        (north_directory.parent.parent / "provenance.json").read_text()
    )
    north_uri = {r["name"]: r["url"] for r in provenance if r["family"] == "att"}
    for path in sorted(north_directory.glob("*.graphml")):
        yield (
            "north",
            path.stem,
            north_uri[path.name],
            path.name,
            path.read_bytes(),
            (lambda raw: load_graphml(raw, force_directed=True)),
            "graph-drawing benchmark",
        )
    with ZipFile(SAMPSON) as archive:
        for period in (1, 2, 3):
            member = f"samplike{period}.txt"
            yield (
                "sampson",
                f"time-{period}",
                (
                    "https://github.com/networkx/networkx/blob/main/examples/drawing/sampson_data.zip"
                ),
                member,
                archive.read(member),
                (
                    lambda raw: nx.parse_edgelist(
                        raw.decode().splitlines(),
                        delimiter="\t",
                        data=False,
                        create_using=nx.MultiDiGraph,
                    )
                ),
                "social nominations",
            )
    for name, kind in GALLERY_DATA.items():
        path = cache / "gallery" / (name + ".dot")
        if path.exists():
            url = path.with_suffix(".url").read_text().strip()
            yield "gallery", name, url, path.name, path.read_bytes(), load_dot, kind
    listing = cache / "netz_manifest.json"
    if listing.exists():
        for item in json.loads(listing.read_text()):
            path = cache / "netz" / item["filename"]
            if item["directed"] and path.exists():
                yield (
                    item["family"],
                    item["name"],
                    item["url"],
                    path.name,
                    path.read_bytes(),
                    (load_netz_csv),
                    item["kind"],
                )
            else:
                tags = item | {"source": item["url"], "family": item["family"]}
                status = "undirected" if not item["directed"] else item["status"]
                yield (
                    item["family"],
                    item["name"],
                    item["url"],
                    path.name,
                    None,
                    status,
                    tags,
                )


def prepare(cache) -> Iterator[dict[str, Any]]:
    for family, name, url, member, raw, parse, kind in sources(cache):
        slug = re.sub("[^a-z0-9]+", "-", name.lower()).strip("-")
        row: dict[str, Any] = dict(
            id=f"{family}-{slug}",
            name=name,
            family=family,
            kind=kind,
            source=url,
            source_file=member,
        )
        if raw is None:
            row.update(
                kind=kind["kind"], source_n=kind["n"], source_m=kind["m"], screen=parse
            )
            yield row
            continue
        try:
            original = parse(raw)
        except (
            ValueError,
            KeyError,
            StopIteration,
            nx.NetworkXException,
            subprocess.SubprocessError,
        ) as error:
            yield row | {"screen": "parse_failure", "detail": str(error)}
            continue
        row.update(
            source_sha256=hashlib.sha256(raw).hexdigest(),
            source_n=original.number_of_nodes(),
            source_m=original.number_of_edges(),
        )
        if not original.is_directed():
            yield row | {"screen": "undirected"}
            continue
        if not original:
            yield row | {"screen": "empty"}
            continue
        graph = nx.DiGraph(original)
        loops = list(nx.selfloop_edges(graph))
        graph.remove_edges_from(loops)
        components = list(nx.weakly_connected_components(graph))
        component = min(components, key=lambda nodes: (-len(nodes), sorted(nodes)))
        selected = graph.subgraph(component)
        n, m = len(selected), selected.number_of_edges()
        scc_sizes = [len(scc) for scc in nx.strongly_connected_components(selected)]
        underlying = selected.to_undirected()
        row.update(
            n=n,
            m=m,
            density=nx.density(selected),
            edges_per_node=m / n,
            vertex_retention=n / len(original),
            weak_components=len(components),
            removed_self_loop_arcs=nx.number_of_selfloops(original),
            removed_parallel_arcs=original.number_of_edges()
            - len(loops)
            - graph.number_of_edges(),
            scc_max=max(scc_sizes),
            cyclic_scc_count=sum(s > 1 for s in scc_sizes),
            reciprocal_pairs=sum(selected.has_edge(v, u) for u, v in selected.edges())
            // 2,
            max_core=max(nx.core_number(underlying).values()),
            max_total_degree=max(dict(selected.degree()).values()),
        )
        if not 6 <= n <= 65:
            row["screen"] = "vertex_count"
        elif m > 105 or m > 3 * n:
            row["screen"] = "edge_load"
        else:
            row["screen"] = "run"
        if row["screen"] != "run":
            yield row
            continue
        ids = {node: i for i, node in enumerate(sorted(selected, key=str))}
        row["edges"] = sorted((ids[u], ids[v]) for u, v in selected.edges())
        row["graph_sha256"] = hashlib.sha256(
            json.dumps(row["edges"]).encode()
        ).hexdigest()
        yield row


def save_dot(graph, path):
    arcs = "\n".join(f"n{u} -> n{v};" for u, v in graph.edges)
    nodes = "\n".join(f"n{u};" for u in graph.nodes)
    dot = f"digraph {{\n{nodes}\n{arcs}\n}}"
    subprocess.run(
        ["dot", "-Grankdir=LR", "-Gsplines=polyline", "-Tpng", "-o", str(path)],
        input=dot,
        encoding="utf-8",
        capture_output=True,
        check=True,
        timeout=8,
    )


def recommend(row, metrics):
    m = row["m"]
    return (
        metrics["reverse_direction_edges"] == 0
        and metrics["geometric_crossings"] / m <= 0.75
        and metrics["overlapping_edge_pairs"] / m <= 0.05
        and metrics["either_seam_edges"] / m <= 0.35
    )


def measure(row, folder, args):
    graph = Graph(tuple(range(row["n"])), tuple(map(tuple, row["edges"])))
    trace = []
    report = {"id": row["id"], "solver": trace}
    started = perf_counter()
    try:
        with record_solver(
            SimpleNamespace(
                local_license=not args.wls, solver_seconds=args.solver_seconds
            ),
            trace,
        ):
            torus, layout = framework.torus(graph, drawing=True)
        report["torus"] = torus
        if layout is not None:
            torus.update(crossing_metrics(layout.subdivided, layout.crossing))
            torus.update(
                coordinate_metrics(
                    layout.subdivided, layout.crossing, layout.coordinates
                )
            )
            torus.update(status="ok", screen_quality=recommend(row, torus))
            draw = DrawingOptions(
                dpi=125,
                show_legend=False,
                show_layer_labels=False,
                node_size=105,
                font_size=6,
                edge_width=0.73,
            )
            image = create_context_image(
                layout.subdivided, layout.crossing, layout.coordinates, options=draw
            )
            image.save(folder / f"{row['id']}_torus.png", optimize=True)
    except Exception as error:
        report["torus"] = {"status": type(error).__name__, "error": str(error)}
    report["torus_wall_seconds"] = perf_counter() - started
    write_json(folder / f"{row['id']}.json", report)
    try:
        dot, _ = framework.graphviz(graph, "dot", 8)
        save_dot(graph, folder / f"{row['id']}_dot.png")
        report["dot"] = dot | {"status": "ok"}
    except Exception as error:
        report["dot"] = {"status": type(error).__name__, "error": str(error)}
    write_json(folder / f"{row['id']}.json", report)


def write_json(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def run_case(row, folder, args):
    name = row["id"]
    log = folder / f"{name}.log"
    result = folder / f"{name}.json"
    command = [
        sys.executable,
        __file__,
        "--output",
        str(args.output),
        "--case",
        name,
        "--input-manifest",
        str(args.input_manifest),
        "--solver-seconds",
        str(args.solver_seconds),
    ]
    if args.wls:
        command.append("--wls")
    with log.open("w") as stream:
        try:
            subprocess.run(
                command,
                stdout=stream,
                stderr=stream,
                check=True,
                timeout=args.wall_seconds,
            )
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            previous = (
                json.loads(result.read_text()) if result.exists() else {"id": name}
            )
            method = "dot" if "torus" in previous else "torus"
            previous[method] = {"status": type(error).__name__}
            write_json(result, previous)
    if log.stat().st_size == 0:
        log.unlink()
    data = json.loads(result.read_text())
    print(
        name,
        data["torus"]["status"],
        data.get("dot", {}).get("status", "skipped"),
        flush=True,
    )
    return data


def read_manifest(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cache", type=Path, default=Path("/private/tmp/saku-real-sources")
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--solver-seconds", type=int, default=8)
    parser.add_argument("--wall-seconds", type=int, default=65)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--wls", action="store_true")
    parser.add_argument("--case", help=argparse.SUPPRESS)
    parser.add_argument("--input-manifest", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    manifest = args.output / "candidates.jsonl"
    folder = args.output / "cases"
    folder.mkdir(exist_ok=True)
    if args.case:
        row = next(
            row for row in read_manifest(args.input_manifest) if row["id"] == args.case
        )
        measure(row, folder, args)
        return
    if (args.output / "settings.json").exists():
        parser.error("use a new output directory for each measurement")
    rows = list(prepare(args.cache))
    counts = Counter(row["id"] for row in rows)
    if any(count > 1 for count in counts.values()):
        raise ValueError([key for key, count in counts.items() if count > 1])
    provenance = [
        {key: val for key, val in row.items() if key != "edges"} for row in rows
    ]
    manifest.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in provenance)
    )
    print(Counter((row["family"], row["screen"]) for row in rows), flush=True)
    if args.prepare_only:
        return
    candidates = [row for row in rows if row["screen"] == "run"]
    write_json(
        args.output / "settings.json",
        {
            "revision": subprocess.check_output(
                ["git", "rev-parse", "HEAD"], text=True
            ).strip(),
            "license": "WLS" if args.wls else "local",
            "solver_seconds": args.solver_seconds,
            "wall_seconds": args.wall_seconds,
            "jobs": args.jobs,
            "python": sys.version,
            "networkx": nx.__version__,
            "gurobi": gp.gurobi.version(),
            "dot": subprocess.run(
                ["dot", "-V"], capture_output=True, text=True, check=True
            ).stderr.strip(),
        },
    )
    with TemporaryDirectory(prefix="saku-real-graphs-") as temporary:
        args.input_manifest = Path(temporary) / "inputs.jsonl"
        args.input_manifest.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in candidates)
        )
        with ThreadPoolExecutor(args.jobs) as workers:
            reports = list(
                workers.map(lambda row: run_case(row, folder, args), candidates)
            )
    flattened = []
    for row, report in zip(candidates, reports, strict=True):
        scores = {
            f"{method}_{key}": val
            for method in ("torus", "dot")
            for key, val in report.get(method, {}).items()
        }
        metadata = {key: val for key, val in row.items() if key != "edges"}
        statuses = Counter(record["status"] for record in report.get("solver", []))
        flattened.append(
            metadata
            | {
                "torus_wall_seconds": report.get("torus_wall_seconds"),
                "solver_status_counts": json.dumps(statuses),
            }
            | scores
        )
    keys = list(dict.fromkeys(key for row in flattened for key in row))
    with (args.output / "scores.csv").open("w") as stream:
        writer = csv.DictWriter(stream, fieldnames=keys, lineterminator="\n")
        writer.writeheader()
        writer.writerows(flattened)


if __name__ == "__main__":
    main()

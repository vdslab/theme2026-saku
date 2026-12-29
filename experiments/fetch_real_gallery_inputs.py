#!/usr/bin/env python3
"""Screen public Netzschleuder networks and record validated gallery inputs."""

import argparse
import csv
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from urllib.parse import quote
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://networks.skewed.de"


def candidates(catalog, existing):
    for family, dataset in catalog.items():
        if dataset.get("restricted") or "Fictional" in dataset.get("tags", []):
            continue
        analyses = dataset.get("analyses") or {}
        if "num_vertices" in analyses:
            analyses = {dataset["nets"][0]: analyses}
        road_regions = set()
        for name, stats in analyses.items():
            if not isinstance(stats, dict) or not stats.get("is_directed"):
                continue
            if stats.get("is_bipartite"):
                continue
            nodes = stats.get("num_vertices")
            edges = stats.get("num_edges")
            fraction = stats.get("largest_component_fraction")
            if not nodes or not edges or not fraction:
                continue
            if not (
                20 <= round(nodes * fraction) <= 40 and nodes <= 80 and edges <= 240
            ):
                continue
            original_name = "none" if len(dataset["nets"]) == 1 else name.lower()
            benchmark_id = (
                family + "-" + re.sub(r"[^a-z0-9]+", "-", original_name).strip("-")
            )
            if benchmark_id in existing:
                continue
            if family == "openstreetmap":
                # Keep geographic diversity in this collection of thousands of similar graphs.
                region = name.split(":", 1)[0]
                if region in road_regions:
                    continue
                road_regions.add(region)
            yield family, name, dataset["title"], nodes, edges


def load_case(candidate, cache):
    import networkx as nx
    from fetch_real_graph_benchmarks import fetch
    from run_real_graph_benchmarks import load_netz_csv

    family, name, title, raw_nodes, raw_edges = candidate
    key = f"{family}/{name}"
    page = f"{BASE}/net/{quote(family, safe='')}"
    download = f"{page}/files/{quote(name, safe='')}.csv.zip"
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    case_id = f"netz-{family}-{slug}"
    try:
        raw = fetch(download, cache / f"{case_id}.zip")
        with ZipFile(BytesIO(raw)) as archive:
            rows = csv.reader(archive.read("gprops.csv").decode().splitlines())
            props = {row[0]: row[1] for row in rows if len(row) > 1}
        reported = props.get("name")
        if reported != f"{family} ({name})" and not (name == family == reported):
            return key, None, f"archive identity mismatch: {reported}"
        details = {
            key: props[key]
            for key in (
                "dataset",
                "network_date",
                "reference_doi",
                "species",
                "common_name",
                "study_site",
            )
            if props.get(key)
        }
        original = load_netz_csv(raw)
        if (original.number_of_nodes(), original.number_of_edges()) != (
            raw_nodes,
            raw_edges,
        ):
            return key, None, "graph size differs from catalog"
        graph = nx.DiGraph(original)

        graph.remove_edges_from(nx.selfloop_edges(graph))
        component = min(
            nx.weakly_connected_components(graph), key=lambda c: (-len(c), sorted(c))
        )
        cleaned = graph.subgraph(component)
        if not 20 <= len(cleaned) <= 40:
            return key, None, "cleaned size outside 20–40"
        ids = {node: i for i, node in enumerate(sorted(cleaned, key=str))}
        arcs = sorted([ids[u], ids[v]] for u, v in cleaned.edges)
        return (
            key,
            {
                "id": case_id,
                "name": name,
                "family": family,
                "dataset_title": title,
                "nodes": len(cleaned),
                "edges": len(arcs),
                "scc_max": max(map(len, nx.strongly_connected_components(cleaned))),
                "graph_nodes": list(range(len(cleaned))),
                "graph_edges": arcs,
                "source_url": f"{page}#{quote(name, safe='')}",
                "download_url": download,
                "source_sha256": sha256(raw).hexdigest(),
                "source_nodes": raw_nodes,
                "details": details,
                "source_edges": raw_edges,
            },
            None,
        )
    except (
        OSError,
        ValueError,
        StopIteration,
        BadZipFile,
        nx.NetworkXException,
    ) as error:
        return key, None, f"{type(error).__name__}: {error}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source", type=Path, default=ROOT)
    args = parser.parse_args()
    source, cache, output = (
        p.resolve() for p in (args.source, args.cache, args.output)
    )
    cache.mkdir(parents=True, exist_ok=True)
    catalog_path = args.catalog.resolve()
    os.chdir(source)
    sys.path[:0] = [str(source / "src"), str(source / "experiments")]
    raw_catalog = catalog_path.read_bytes()
    catalog = json.loads(raw_catalog)
    with (
        ROOT
        / "output/real_feedback_gallery_20261215/paper-benchmark/input-fingerprints.csv"
    ).open(newline="") as stream:
        existing = {row["case_id"] for row in csv.DictReader(stream)}
    selected = list(candidates(catalog, existing))
    print(
        f"{len(catalog)} catalog datasets, {len(selected)} graph downloads", flush=True
    )
    cases, skipped, signatures = [], {}, set()
    with ThreadPoolExecutor(max_workers=12) as pool:
        for key, case, error in pool.map(lambda row: load_case(row, cache), selected):
            if case is None:
                skipped[key] = error
                continue
            signature = (case["nodes"], tuple(map(tuple, case["graph_edges"])))
            if signature in signatures:
                skipped[key] = "same relabeled edges as another addition"
                continue
            signatures.add(signature)
            cases.append(case)
    result = {
        "catalog_url": f"{BASE}/api/nets?full=true",
        "catalog_sha256": sha256(raw_catalog).hexdigest(),
        "catalog_datasets": len(catalog),
        "candidate_files": len(selected),
        "skipped": skipped,
        "cases": cases,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"{len(cases)} usable additions, {len(skipped)} excluded")


if __name__ == "__main__":
    main()

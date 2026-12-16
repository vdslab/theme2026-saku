#!/usr/bin/env python3
"""Screen published graph-drawing datasets for cyclic, sparse gallery inputs."""

import argparse
import json
import re
import subprocess
import tarfile
from collections import Counter, defaultdict
from functools import partial
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import quote
from xml.etree.ElementTree import ParseError, fromstring, tostring
from zipfile import ZipFile

import networkx as nx

GLADOS_URL = "https://visdunneright.github.io/jovi-benchmark-sets/#graphviz-examples"
GLADOS_DOWNLOAD = "https://files.osf.io/v1/resources/j7ucv/providers/osfstorage/64d970e60c2b4d0f65386519"
ELK_URL = "https://github.com/eclipse-elk/elk-models"
UTRECHT_URL = "https://www.projects.science.uu.nl/ics-vig/DataVis/Datasets"
GRAPHVIZ_URL = "https://gitlab.com/graphviz/graphviz"
BPMN_NAMESPACE = "{http://www.omg.org/spec/BPMN/20100524/MODEL}"
BPMN_LAYOUT_URL = "https://github.com/bpmn-io/bpmn-auto-layout"
BPMN_RESEARCH_URL = "https://github.com/camunda/bpmn-for-research"
FBPM_URL = "https://fundamentals-of-bpm.org/process-model-collections/"
FBPM_DOWNLOAD = (
    "https://fundamentals-of-bpm.org/wp-content/uploads/2022/10/FBPM2-ProcessModels.zip"
)


def read_epc(raw):
    model = fromstring(raw)
    graph = nx.MultiDiGraph()
    node_types = {"event", "function", "and", "or", "xor", "processInterface"}
    graph.add_nodes_from(item.attrib["id"] for item in model if item.tag in node_types)
    for flow in model.findall("arc/flow"):
        source, target = flow.attrib["source"], flow.attrib["target"]
        if source not in graph or target not in graph:
            raise ValueError("EPC flow points outside its declared nodes")
        graph.add_edge(source, target)
    return graph


def read_bpmn(raw):
    root = fromstring(raw)
    graph = nx.MultiDiGraph()
    for process in root.findall(f"{BPMN_NAMESPACE}process"):
        local_nodes = {node.attrib["id"] for node in process if "id" in node.attrib}
        for flow in process.findall(f"{BPMN_NAMESPACE}sequenceFlow"):
            source, target = flow.attrib["sourceRef"], flow.attrib["targetRef"]
            if source not in local_nodes or target not in local_nodes:
                raise ValueError("sequence flow points outside its declared process")
            graph.add_edge(source, target)
    return graph


def read_elk(raw, *, scope=None):
    graph = nx.MultiDiGraph()
    model = json.loads(raw)
    if scope is not None:
        for index in scope:
            model = model["children"][index]
    endpoint_owner = {}
    for node in model["children"]:
        if scope is None and (node.get("children") or node.get("edges")):
            raise ValueError("nested nodes or edges in flattened ELK model")
        node_id = node["id"]
        graph.add_node(node_id)
        endpoint_owner[node_id] = node_id
        endpoint_owner.update((port["id"], node_id) for port in node.get("ports", []))
    if scope is not None:
        endpoint_owner.update(
            (port["id"], f"boundary:{port['id']}") for port in model.get("ports", [])
        )
    for edge in model.get("edges", []):
        sources, targets = edge["sources"], edge["targets"]
        if len(sources) != 1 or len(targets) != 1:
            raise ValueError("ELK hyperedge")
        graph.add_edge(endpoint_owner[sources[0]], endpoint_owner[targets[0]])
    return graph


def read_dot(raw):
    result = subprocess.run(
        ["dot", "-Tdot_json"], input=raw, capture_output=True, check=True, timeout=10
    )
    parsed = json.loads(result.stdout)
    graph = nx.MultiDiGraph() if parsed["directed"] else nx.MultiGraph()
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


def inputs(args, revision):
    with tarfile.open(args.glados) as archive:
        for member in sorted(archive.getmembers(), key=lambda row: row.name):
            if member.isfile() and member.name.endswith(".graphml"):
                extracted = archive.extractfile(member)
                if extracted is None:
                    continue
                raw = extracted.read()
                yield (
                    "glados_graphviz",
                    member.name,
                    GLADOS_URL,
                    GLADOS_DOWNLOAD,
                    raw,
                    (lambda data: nx.read_graphml(BytesIO(data))),
                )
    for path in sorted(args.elk.glob("realworld/ptolemy/flattened/*.json")):
        relative = path.relative_to(args.elk).as_posix()
        url = f"{ELK_URL}/blob/{revision}/{quote(relative)}"
        yield "elk_ptolemy", relative, url, url, path.read_bytes(), read_elk
    for path in sorted(args.elk.glob("realworld/ptolemy/hierarchical/*.json")):
        relative = path.relative_to(args.elk).as_posix()
        url = f"{ELK_URL}/blob/{revision}/{quote(relative)}"
        raw = path.read_bytes()
        pending: list[tuple[tuple[int, ...], Any]] = [((), json.loads(raw))]
        while pending:
            scope, model = pending.pop()
            children = model.get("children", [])
            pending.extend(
                ((*scope, index), node) for index, node in enumerate(children)
            )
            if 20 <= len(children) <= 40:
                name = f"{Path(relative).stem} — {model['id']}"
                yield (
                    "elk_ptolemy_scope",
                    name,
                    url,
                    url,
                    raw,
                    partial(read_elk, scope=scope),
                )
    for path in args.utrecht:
        with ZipFile(path) as archive:
            for member in archive.namelist():
                if member.endswith((".dot", ".gv")) and not member.startswith(
                    "__MACOSX"
                ):
                    url = f"https://www.projects.science.uu.nl/ics-vig/uploads/DataVis/{Path(member).name}.zip"
                    yield (
                        "utrecht_north",
                        member,
                        UTRECHT_URL,
                        url,
                        archive.read(member),
                        read_dot,
                    )
    for family, repo, pattern, project in (
        ("bpmn_layout", args.bpmn_layout, "test/fixtures/*.bpmn", BPMN_LAYOUT_URL),
        (
            "bpmn_research",
            args.bpmn_research,
            "BPMN for Research/English/*/03-Solution/*.bpmn",
            BPMN_RESEARCH_URL,
        ),
    ):
        if repo:
            revision = subprocess.check_output(
                ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True
            ).strip()
            for path in sorted(repo.glob(pattern)):
                relative = path.relative_to(repo).as_posix()
                url = f"{project}/blob/{revision}/{quote(relative)}"
                yield family, relative, url, url, path.read_bytes(), read_bpmn
    if args.fbpm:
        with ZipFile(args.fbpm) as archive:
            for member in sorted(archive.namelist()):
                if member.lower().endswith(
                    (".bpmn", ".bpmn.xml")
                ) and not member.startswith("__MACOSX"):
                    yield (
                        "bpmn_textbook",
                        member,
                        FBPM_URL,
                        FBPM_DOWNLOAD,
                        archive.read(member),
                        read_bpmn,
                    )
    if args.epc:
        with ZipFile(args.epc) as archive:
            for member in sorted(archive.namelist()):
                if not member.lower().endswith(".epml"):
                    continue
                for model in fromstring(archive.read(member)).iter("epc"):
                    name = f"{model.attrib['epcId']} — {model.attrib['name']}"
                    yield "erp_epc", name, FBPM_URL, FBPM_URL, tostring(model), read_epc
    if args.graphviz_tests:
        with tarfile.open(args.graphviz_tests) as archive:
            for member in sorted(archive.getmembers(), key=lambda row: row.name):
                if member.isfile() and member.name.endswith((".dot", ".gv")):
                    extracted = archive.extractfile(member)
                    if extracted is None:
                        continue
                    relative = member.name.split("/", 1)[-1]
                    url = f"{GRAPHVIZ_URL}/-/blob/main/{quote(relative)}"
                    yield (
                        "graphviz_tests",
                        relative,
                        url,
                        url,
                        extracted.read(),
                        read_dot,
                    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--glados", required=True, type=Path)
    parser.add_argument("--elk", required=True, type=Path)
    parser.add_argument("--utrecht", nargs="*", default=[], type=Path)
    parser.add_argument("--graphviz-tests", type=Path)
    parser.add_argument("--bpmn-layout", type=Path)
    parser.add_argument("--bpmn-research", type=Path)
    parser.add_argument("--fbpm", type=Path)
    parser.add_argument("--epc", type=Path)
    parser.add_argument(
        "--base", required=True, type=Path, help="Previously screened gallery inputs"
    )
    parser.add_argument(
        "--existing", type=Path, help="Gallery manifest for duplicate detection"
    )
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    revision = subprocess.check_output(
        ["git", "-C", str(args.elk), "rev-parse", "HEAD"], text=True
    ).strip()
    base = json.loads(args.base.read_text())
    existing = json.loads(args.existing.read_text())["cases"] if args.existing else []
    bins = defaultdict(list)

    def signature(graph):
        # WL screens candidate matches. Verify isomorphism before rejecting one.
        nx.set_node_attributes(
            graph,
            {
                node: f"{graph.in_degree(node)}:{graph.out_degree(node)}"
                for node in graph
            },
            "degree_pair",
        )
        return nx.weisfeiler_lehman_graph_hash(graph, node_attr="degree_pair")

    for case in [*base["cases"], *existing]:
        graph = nx.DiGraph(case["graph_edges"])
        graph.add_nodes_from(case["graph_nodes"])
        bins[signature(graph)].append(graph)

    chosen = []
    screening = defaultdict(Counter)
    for family, member, source_url, download_url, raw, read in inputs(args, revision):
        stats = screening[family]
        try:
            original = read(raw)
        except (
            ValueError,
            KeyError,
            ParseError,
            nx.NetworkXException,
            subprocess.SubprocessError,
        ) as error:
            stats[f"unreadable ({type(error).__name__})"] += 1
            continue
        if not original.is_directed():
            stats["undirected"] += 1
            continue
        graph = nx.DiGraph(original)
        graph.remove_edges_from(nx.selfloop_edges(graph))
        if len(graph) < 20:
            stats["outside node range"] += 1
            continue
        ordered = min(
            nx.weakly_connected_components(graph), key=lambda c: (-len(c), sorted(c))
        )
        graph = graph.subgraph(ordered).copy()
        n, m = graph.number_of_nodes(), graph.number_of_edges()
        if not 20 <= n <= 40:
            stats["outside node range"] += 1
            continue
        if m > 3 * n:
            stats["edge limit"] += 1
            continue
        if nx.is_directed_acyclic_graph(graph):
            stats["DAG"] += 1
            continue
        bucket = bins[signature(graph)]
        if any(nx.is_isomorphic(graph, other) for other in bucket):
            stats["isomorphic duplicate"] += 1
            continue
        bucket.append(graph)
        ids = {node: index for index, node in enumerate(sorted(graph))}
        name = Path(member).stem
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        if family.startswith("bpmn_"):
            slug += "-" + sha256(member.encode()).hexdigest()[:8]
        chosen.append(
            {
                "id": f"{family}-{slug}",
                "name": name,
                "family": family,
                "nodes": n,
                "edges": m,
                "scc_max": max(map(len, nx.strongly_connected_components(graph))),
                "graph_nodes": list(range(n)),
                "graph_edges": sorted([ids[u], ids[v]] for u, v in graph.edges),
                "source_url": source_url,
                "download_url": download_url,
                "source_sha256": sha256(raw).hexdigest(),
                "source_member": member,
                **(
                    {"source_scope": list(read.keywords["scope"])}
                    if family == "elk_ptolemy_scope"
                    else {}
                ),
                "source_nodes": original.number_of_nodes(),
                "source_edges": original.number_of_edges(),
            }
        )
        stats["accepted"] += 1
    if len({case["id"] for case in chosen}) != len(chosen):
        raise ValueError("Duplicate drawing benchmark case identifiers")
    base["cases"] = [*chosen, *base["cases"]]
    base["drawing_benchmarks"] = {
        "glados_archive_sha256": sha256(args.glados.read_bytes()).hexdigest(),
        "elk_models_revision": revision,
        "fbpm_archive_sha256": sha256(args.fbpm.read_bytes()).hexdigest()
        if args.fbpm
        else None,
        "epc_archive_sha256": sha256(args.epc.read_bytes()).hexdigest()
        if args.epc
        else None,
        "graphviz_tests_archive_sha256": sha256(
            args.graphviz_tests.read_bytes()
        ).hexdigest()
        if args.graphviz_tests
        else None,
        "screening": dict(screening),
    }
    args.output.write_text(
        json.dumps(base, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(screening, indent=2))
    print(f"Accepted {len(chosen)} drawing benchmark inputs.")


if __name__ == "__main__":
    main()

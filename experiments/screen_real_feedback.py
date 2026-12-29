"""Normalize and screen published process and actor-model graphs for visual review."""

import argparse
import json
import subprocess
import warnings
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from urllib.parse import quote
from xml.etree import ElementTree

import networkx as nx

BPMN = "{http://www.omg.org/spec/BPMN/20100524/MODEL}"
SOURCES = {
    "camunda": "https://github.com/camunda/bpmn-for-research",
    "miwg": "https://github.com/bpmn-miwg/bpmn-miwg-test-suite",
    "elk": "https://github.com/eclipse-elk/elk-models",
}
ERP_URL = "https://fundamentals-of-bpm.org/process-model-collections/"
POLYBENCH_URL = "https://github.com/MatthiasJReisinger/PolyBenchC-4.2.1"
MIN_NODES, MAX_NODES = 14, 65
MIN_BACKWARD = 4
NAMED_CASES = ("1ar-ma2i", "ptides-controller-controller", "ptango-chat-chatserver")


def canonical_hash(nodes, edges):
    graph = {"nodes": nodes, "edges": edges}
    return sha256(
        json.dumps(graph, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def bpmn_graphs(raw):
    root = ElementTree.fromstring(raw)
    for process in root.iter(f"{BPMN}process"):
        graph = nx.DiGraph()
        graph.add_nodes_from(
            node.attrib["id"] for node in process if "id" in node.attrib
        )
        edges = [
            (flow.attrib.get("sourceRef"), flow.attrib.get("targetRef"))
            for flow in process.findall(f"{BPMN}sequenceFlow")
        ]
        if not all(u in graph and v in graph for u, v in edges):
            continue
        graph.add_edges_from(edges)
        yield process.attrib.get("id", ""), graph


def elk_graphs(raw):
    model = json.loads(raw)
    graph = nx.DiGraph()
    owners = {}
    for node in model.get("children", []):
        if node.get("children") or node.get("edges"):
            return
        name = node["id"]
        graph.add_node(name)
        owners[name] = name
        owners.update((port["id"], name) for port in node.get("ports", []))
    for edge in model.get("edges", []):
        if len(edge["sources"]) != 1 or len(edge["targets"]) != 1:
            return
        graph.add_edge(owners[edge["sources"][0]], owners[edge["targets"][0]])
    yield model.get("id", ""), graph


def epc_cases(archive):
    with ZipFile(archive) as source:
        for filename in sorted(source.namelist()):
            if not filename.lower().endswith(".epml"):
                continue
            for model in ElementTree.fromstring(source.read(filename)).iter("epc"):
                graph = nx.DiGraph()
                graph.add_nodes_from(
                    node.attrib["id"]
                    for node in model
                    if node.tag
                    in {"event", "function", "and", "or", "xor", "processInterface"}
                )
                graph.add_edges_from(
                    (flow.attrib["source"], flow.attrib["target"])
                    for flow in model.findall("arc/flow")
                )
                model_id = model.attrib["epcId"]
                yield (
                    {
                        "id": f"erp-expanded-{model_id}",
                        "name": model.attrib["name"],
                        "source_url": ERP_URL,
                        "source_member": filename,
                        "process_id": model_id,
                        "source_sha256": sha256(
                            ElementTree.tostring(model)
                        ).hexdigest(),
                    },
                    graph,
                )


def polybench_cases(root, llvm_bin):
    commit = subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
    ).strip()
    tracked = subprocess.check_output(
        ["git", "-C", str(root), "status", "--porcelain"], text=True
    )
    if tracked:
        raise ValueError("PolyBench source checkout has local changes")
    clang, opt = (llvm_bin / tool for tool in ("clang", "opt"))
    for line in sorted((root / "utilities/benchmark_list").read_text().splitlines()):
        path = root / line
        with TemporaryDirectory(prefix="feedback-cfg-") as tmp:
            folder = Path(tmp)
            ir = folder / "kernel.ll"
            subprocess.run(
                [
                    str(clang),
                    "-O0",
                    "-S",
                    "-emit-llvm",
                    "-I",
                    str(root / "utilities"),
                    str(path),
                    "-o",
                    str(ir),
                ],
                capture_output=True,
                check=True,
                timeout=20,
            )
            subprocess.run(
                [
                    str(opt),
                    "-passes=dot-cfg",
                    "-disable-output",
                    "-cfg-func-name=kernel_",
                    f"-cfg-dot-filename-prefix={folder / 'cfg'}",
                    str(ir),
                ],
                capture_output=True,
                check=True,
                timeout=20,
            )
            for dot_file in sorted(folder.glob("cfg.*.dot")):
                result = subprocess.run(
                    ["dot", "-Tdot_json", str(dot_file)],
                    capture_output=True,
                    check=True,
                    timeout=15,
                )
                doc = json.loads(result.stdout)
                graph = nx.DiGraph()
                # Opt emits nondeterministic pointer names; JSON object order follows LLVM block order.
                graph.add_nodes_from(obj["_gvid"] for obj in doc["objects"])
                graph.add_edges_from(
                    (edge["tail"], edge["head"]) for edge in doc["edges"]
                )
                path_name = path.relative_to(root).as_posix()
                yield (
                    {
                        "id": f"polybench-{path.stem}",
                        "name": f"{path.stem} (kernel CFG)",
                        "source_url": f"{POLYBENCH_URL}/blob/{commit}/{quote(path_name)}",
                        "source_member": path_name,
                        "source_sha256": sha256(path.read_bytes()).hexdigest(),
                    },
                    graph,
                )


def pinned_files(root, family):
    """Read Git blobs by revision so working tree changes cannot affect the selection."""
    commit = subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
    ).strip()
    files = (
        subprocess.check_output(
            ["git", "-C", str(root), "ls-tree", "-r", "--name-only", "-z", commit]
        )
        .decode()
        .split("\0")
    )
    for name in sorted(files):
        if family == "elk":
            if not name.startswith("realworld/ptolemy/flattened/") or not name.endswith(
                ".json"
            ):
                continue
        elif not name.lower().endswith((".bpmn", ".bpmn2")):
            continue
        raw = subprocess.check_output(
            ["git", "-C", str(root), "show", f"{commit}:{name}"]
        )
        yield commit, name, raw


def normalize(graph):
    graph.remove_edges_from(list(nx.selfloop_edges(graph)))
    if not graph:
        return [], []
    component = min(
        nx.weakly_connected_components(graph), key=lambda c: (-len(c), sorted(c))
    )
    mapping = {node: i for i, node in enumerate(sorted(component))}
    return list(range(len(mapping))), sorted(
        (mapping[u], mapping[v]) for u, v in graph.subgraph(component).edges
    )


def cycle_profile(graph):
    """Bounded witnesses, not an exact longest-cycle calculation."""
    short = list(nx.simple_cycles(graph, length_bound=4))
    sccs = [
        graph.subgraph(nodes)
        for nodes in nx.strongly_connected_components(graph)
        if len(nodes) > 1
    ]
    witnesses = []
    for scc in sccs:
        # Closing a directed DFS tree path gives a simple cycle witness.
        for root in sorted(scc):
            parents = dict(nx.dfs_predecessors(scc, source=root, sort_neighbors=sorted))
            for u, v in sorted(scc.edges):
                chain = [u]
                while chain[-1] != v and chain[-1] in parents:
                    chain.append(parents[chain[-1]])
                if chain[-1] == v:
                    witnesses.append(list(reversed(chain)))
    longest = max(witnesses, key=lambda cycle: (len(cycle), cycle), default=[])
    members = set(longest)
    touching = [cycle for cycle in short if members.intersection(cycle)]
    normalized = [
        min(tuple(cycle[i:] + cycle[:i]) for i in range(len(cycle)))
        for cycle in touching
    ]
    return {
        "long_cycle": longest,
        "short_cycles": len(short),
        "touching_short_cycles": len(touching),
        "short_cycle_witnesses": sorted(normalized)[:4],
    }


def backward_counts(nodes, edges):
    from layout_common.cycle_removal import remove_cycles
    from torus_layout.models import Graph
    from torus_study.framework import graphviz

    graph = Graph(tuple(nodes), tuple(map(tuple, edges)))
    dot, _ = graphviz(graph, "dot", 15, measure_geometry=False)
    return {
        "dot": dot["reverse_direction_edges"],
        "radial": len(remove_cycles(graph.nodes, graph.edges).reversed_edges),
    }


def slate(catalog, limit):
    named = [
        row
        for row in catalog
        if row["eligible"] and any(x in row["id"] for x in NAMED_CASES)
    ]
    selected = {row["id"]: row for row in named}
    pools = defaultdict(list)
    for row in catalog:
        if row["eligible"] and row["id"] not in selected:
            pools[row["pool"], row["family"], row["mixed_loops"]].append(row)
    for (_, _, mixed), pool in pools.items():
        if mixed:
            pool.sort(
                key=lambda r: (
                    -min(8, r["touching_short_cycles"]),
                    -len(r["long_cycle"]),
                    r["nodes"],
                    r["id"],
                )
            )
        else:
            pool.sort(
                key=lambda r: (
                    -min(8, min(r["backward"].values())),
                    r["nodes"],
                    r["id"],
                )
            )
    priority = {
        "elk",
        "erp",
        "polybench",
        "elk_ptolemy",
        "elk_ptolemy_scope",
        "itc99",
        "dutch_classrooms",
        "aquanet",
    }
    keys = sorted(
        pools, key=lambda k: (k[1] not in priority, not k[2], len(pools[k]), k)
    )

    def take(keys, target):
        while keys and len(selected) < target:
            for key in keys:
                row = pools[key].pop(0)
                selected[row["id"]] = row
                if len(selected) == target:
                    break
            keys = [key for key in keys if pools[key]]

    take(
        [key for key in keys if key[0] == "new"],
        min(limit, max(len(selected), 2 + limit * 2 // 3)),
    )
    take([key for key in keys if pools[key]], limit)
    return list(selected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--existing", type=Path, required=True)
    for family in SOURCES:
        parser.add_argument(f"--{family}", type=Path, required=True)
    parser.add_argument("--erp", type=Path)
    parser.add_argument("--polybench", type=Path)
    parser.add_argument("--llvm-bin", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=24)
    args = parser.parse_args()
    archived = json.loads(args.existing.read_text())
    bins = defaultdict(list)
    counts = defaultdict(Counter)
    catalog = []
    source_revisions = {}

    def add(case):
        nodes, edges = case["graph_nodes"], case["graph_edges"]
        graph = nx.DiGraph()
        graph.add_nodes_from(nodes)
        graph.add_edges_from(edges)
        digest = canonical_hash(nodes, edges)
        if case.get("graph_sha256", digest) != digest:
            raise ValueError(f"Fingerprint mismatch: {case['id']}")
        case["graph_sha256"] = digest
        stats = counts[case["family"]]
        if not MIN_NODES <= len(nodes) <= MAX_NODES or len(edges) > 3 * len(nodes):
            stats["size_or_density"] += 1
            return
        if nx.is_directed_acyclic_graph(graph):
            stats["acyclic"] += 1
            return
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore", message="The hashes produced for .* changed in v3.5.*"
            )
            signature = nx.weisfeiler_lehman_graph_hash(graph)
        for original in bins[signature]:
            if nx.is_isomorphic(graph, original):
                stats["duplicate"] += 1
                return
        bins[signature].append(graph)
        try:
            counts_by_method = backward_counts(nodes, edges)
        except (ValueError, subprocess.SubprocessError):
            stats["baseline_error"] += 1
            return
        eligible = max(counts_by_method.values()) >= MIN_BACKWARD
        profile = cycle_profile(graph) if eligible else {}
        mixed = (
            eligible
            and len(profile["long_cycle"]) >= 8
            and profile["touching_short_cycles"] >= 2
        )
        case.update(
            profile,
            nodes=len(nodes),
            edges=len(edges),
            backward=counts_by_method,
            eligible=eligible,
            mixed_loops=mixed,
        )
        catalog.append(case)
        stats["eligible" if eligible else "too_few_backward"] += 1

    for row in archived["cases"]:
        add({k: v for k, v in row.items() if k != "results"} | {"pool": "previous"})
    existing_count = len(catalog)
    for family, url in SOURCES.items():
        for commit, filename, raw in pinned_files(getattr(args, family), family):
            source_revisions[family] = {"url": url, "commit": commit}
            counts[family]["source_files"] += 1
            try:
                models = list((elk_graphs if family == "elk" else bpmn_graphs)(raw))
            except (ElementTree.ParseError, ValueError, KeyError):
                counts[family]["parse_error"] += 1
                continue
            for process, graph in models:
                nodes, edges = normalize(graph)
                name = Path(filename).stem
                key = sha256(f"{filename}\0{process}".encode()).hexdigest()[:10]
                add(
                    {
                        "id": f"{family}-{key}",
                        "name": name,
                        "family": family,
                        "source_url": f"{url}/blob/{commit}/{quote(filename)}",
                        "source_member": filename,
                        "process_id": process,
                        "source_sha256": sha256(raw).hexdigest(),
                        "pool": "new",
                        "graph_nodes": nodes,
                        "graph_edges": edges,
                    }
                )
    extra = []
    if args.erp:
        extra.append(("erp", epc_cases(args.erp)))
        source_revisions["erp"] = {
            "url": ERP_URL,
            "archive_sha256": sha256(args.erp.read_bytes()).hexdigest(),
        }
    if args.polybench:
        if not args.llvm_bin:
            parser.error("--polybench requires --llvm-bin")
        extra.append(("polybench", polybench_cases(args.polybench, args.llvm_bin)))
        source_revisions["polybench"] = {
            "url": POLYBENCH_URL,
            "commit": subprocess.check_output(
                ["git", "-C", str(args.polybench), "rev-parse", "HEAD"], text=True
            ).strip(),
            "clang": subprocess.check_output(
                [str(args.llvm_bin / "clang"), "--version"], text=True
            ).splitlines()[0],
            "opt": subprocess.check_output(
                [str(args.llvm_bin / "opt"), "--version"], text=True
            ).splitlines()[0:2],
            "flags": "-O0 -S -emit-llvm; opt -passes=dot-cfg -cfg-func-name=kernel_",
        }
    for family, models in extra:
        for metadata, graph in models:
            counts[family]["models"] += 1
            nodes, edges = normalize(graph)
            add(
                metadata
                | {
                    "family": family,
                    "pool": "new",
                    "graph_nodes": nodes,
                    "graph_edges": edges,
                }
            )

    args.output.mkdir(parents=True, exist_ok=True)
    result = {
        "screen_script_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "input_manifest_sha256": sha256(args.existing.read_bytes()).hexdigest(),
        "source_revisions": source_revisions,
        "settings": {
            "nodes": [MIN_NODES, MAX_NODES],
            "max_arcs_per_vertex": 3,
            "min_backward_any_baseline": MIN_BACKWARD,
            "max_short_cycle": 4,
            "min_long_cycle_witness": 8,
            "min_touching_short_cycles": 2,
            "graphviz": subprocess.check_output(
                ["dot", "-V"], stderr=subprocess.STDOUT, text=True
            ).strip(),
            "networkx": nx.__version__,
            "slate_limit": args.limit,
        },
        "counts": counts,
        "previous_screened": existing_count,
        "selected": slate(catalog, args.limit),
        "cases": catalog,
    }
    (args.output / "screening.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    )
    print(
        json.dumps(
            {k: result[k] for k in ("source_revisions", "counts")},
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

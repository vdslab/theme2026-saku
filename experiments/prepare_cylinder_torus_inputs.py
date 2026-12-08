"""Select archived generated cases and extract a directed TfL stop graph."""

import argparse
from collections import Counter
import csv
from hashlib import sha256
from itertools import pairwise
import json
from pathlib import Path

FAMILIES = ("ws_ring", "ws_random", "scc_chain")
ARCHIVE_COMMIT = "5ee4795f8573fbafb55d2e4aaf0a490d591ece31"
TFL_BRANCH = "https://api.tfl.gov.uk/Line/{}/Route/Sequence/outbound"
TFL_CREDIT = "Powered by TfL Open Data"


def read_rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def select_generated(inputs, results):
    by_id = {row["id"]: row for row in inputs}
    assignments = {row["case"]: row for row in results if row["method"] == "torus"}
    for family in FAMILIES:
        for size in (20, 50):
            for density in (2, 4):
                for seed in (100, 101):
                    key = f"confirm-{family}-{size}-{density}-{seed}"
                    archived = assignments[key]
                    existing = None
                    if "ranks" in archived:
                        existing = {
                            name: archived[name]
                            for name in (
                                "layers",
                                "ranks",
                                "wrap_edges",
                                "search_certified",
                                "balance_certified",
                            )
                        }
                        existing["origin"] = ARCHIVE_COMMIT
                    yield {
                        **by_id[key],
                        "archived_assignment": existing,
                        "archived_layout_status": archived["status"],
                        "archived_geometric_crossings": archived.get(
                            "geometric_crossings"
                        ),
                    }


def extract_tfl(paths):
    names, out, source = {}, {}, {}
    witness = ()
    for path, line in zip(paths, ("circle", "hammersmith-city"), strict=True):
        raw = path.read_bytes()
        document = json.loads(raw)
        if document["lineId"] != line or document["direction"] != "outbound":
            raise ValueError(f"unexpected TfL route at {path}")
        source[line] = {
            "url": TFL_BRANCH.format(line),
            "sha256": sha256(raw).hexdigest(),
        }
        out[line] = {}
        for branch in sorted(
            document["stopPointSequences"], key=lambda item: item["branchId"]
        ):
            if branch.get("serviceType") != "Regular":
                continue
            stops = branch["stopPoint"]
            for stop in stops:
                names.setdefault(
                    stop["id"], stop["name"].replace(" Underground Station", "")
                )
            sequence = tuple(stop["id"] for stop in stops)
            for edge in pairwise(sequence):
                if edge[0] != edge[1]:
                    out[line][edge] = None
            if line == "circle" and sequence[0] == sequence[-1] == "940GZZLUERC":
                if witness:
                    raise ValueError("more than one regular Circle loop")
                witness = sequence
    if not witness or len(set(witness)) != len(witness) - 1:
        raise ValueError("TfL did not supply a simple closed Circle stop sequence")
    ids = {node: i + 1 for i, node in enumerate(names)}
    edges = [(ids[u], ids[v]) for u, v in out["circle"] | out["hammersmith-city"]]
    return {
        "id": "tfl-circle-hammersmith-city-outbound",
        "family": "real",
        "source": source,
        "credit": TFL_CREDIT,
        "nodes": len(names),
        "edges": len(edges),
        "graph": {"nodes": list(ids.values()), "edges": edges},
        "stations": {
            ids[key]: {"id": key, "name": name} for key, name in names.items()
        },
        "witness_cycle": [ids[node] for node in witness],
        "line_edges": {
            line: [(ids[u], ids[v]) for u, v in links] for line, links in out.items()
        },
    }


def write_scale(path, inputs, results):
    by_id = {row["id"]: row for row in inputs}
    counts = Counter()
    for row in results:
        if row["method"] != "torus":
            continue
        case = by_id[row["case"]]
        key = (case["nodes"], case["cohort"], case["family"], case["edges_per_node"])
        # The stage is the last one recorded by the archived worker.
        certified = int(row["status"] == "ok" and bool(row.get("certified")))
        counts[(*key, row["status"], row.get("stage", ""), certified)] += 1
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(
            [
                "nodes",
                "cohort",
                "family",
                "edges_per_node",
                "status",
                "last_stage",
                "certified",
                "count",
            ]
        )
        writer.writerows((*key, count) for key, count in sorted(counts.items()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "prior_inputs",
        "prior_results",
        "circle",
        "hammersmith_city",
        "output",
    ):
        parser.add_argument(name, type=Path)
    parser.add_argument("--scale-output", type=Path)
    args = parser.parse_args()
    prior_inputs, prior_results = (
        read_rows(args.prior_inputs),
        read_rows(args.prior_results),
    )
    generated = select_generated(prior_inputs, prior_results)
    real = extract_tfl((args.circle, args.hammersmith_city))
    with args.output.open("x", encoding="utf-8") as stream:
        for row in (*generated, real):
            print(json.dumps(row, ensure_ascii=False), file=stream)
    if args.scale_output:
        write_scale(args.scale_output, prior_inputs, prior_results)


if __name__ == "__main__":
    main()

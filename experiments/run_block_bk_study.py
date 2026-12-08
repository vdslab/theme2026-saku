"""Run the block BK experiment or prepare its selected large inputs."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
from types import SimpleNamespace

from run_torus_study import ROOT, append, payload, read_lines

PREVIOUS = "5ee4795f8573fbafb55d2e4aaf0a490d591ece31"
PRIOR = "output/cyclic_graph_suitability_20261205"
LARGE = (
    "explore-random-100-2-0",
    "explore-scc_chain-100-2-0",
    "explore-planted_cycle-100-2-4",
    "explore-ws_ring-100-2-2",
    "explore-ws_random-100-2-0",
    "scale-ws_ring-200-2-200",
    "scale-ws_ring-200-2-201",
    "scale-ws_ring-350-2-200",
    "scale-ws_ring-500-2-200",
)


def git_rows(path):
    content = subprocess.check_output(
        ["git", "show", f"{PREVIOUS}:{PRIOR}/{path}"], text=True
    )
    return [json.loads(line) for line in content.splitlines()]


def assignment(row):
    return {key: row[key] for key in ("layers", "ranks", "wrap_edges")}


def inputs():
    previous = {
        row["case"]: row for row in git_rows("rows.jsonl") if row["method"] == "torus"
    }
    generated = []
    for manifest in git_rows("inputs.jsonl"):
        name = manifest["id"]
        row = previous[name]
        if "ranks" not in row and name not in LARGE:
            continue
        generated.append(
            {
                **{
                    k: manifest[k]
                    for k in ("family", "seed", "graph", "nodes", "edges")
                },
                "id": name,
                "cohort": "large" if name in LARGE else "generated",
                "rewiring": manifest.get("rewiring"),
                "input_source": PREVIOUS,
                "previous_certified": row.get("certified"),
                "previous_seam": row.get("seam_method_used"),
                "previous_crossings": row.get("geometric_crossings"),
                "assignment": assignment(row) if "ranks" in row else None,
            }
        )
    public = []
    for item in read_lines(
        ROOT / "output/pipeline_ablation_20261202/measurements.jsonl"
    ):
        if item["family"] != "public":
            continue
        row = item["outcomes"]["full"]
        public.append(
            {
                "id": item["case"],
                "family": item["case"].split("-")[0],
                "cohort": "public",
                "seed": 0,
                "graph": item["graph"],
                "nodes": item["nodes"],
                "edges": item["edges"],
                "input_source": "output/pipeline_ablation_20261202/measurements.jsonl",
                "previous_crossings": row["final"]["geometric_crossings"],
                "previous_seam": row["seam_used"],
                "assignment": assignment(
                    {**row, "layers": row["assignment"]["layers"]}
                ),
            }
        )
    return generated + public


def prepare(case, options, emit):
    from torus_layout.layering.router import assign_layers
    from torus_layout.models import Graph
    from torus_study.stages import assignment_metrics, record_solver

    trace = []
    graph = Graph(
        tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
    )
    try:
        with record_solver(
            SimpleNamespace(
                local_license=options["local_license"],
                solver_seconds=options["solver_seconds"],
            ),
            trace,
        ):
            found = assign_layers(graph)
        if found is None:
            emit("assignment", {"status": "no_assignment", "solver": trace})
            return
        search, result = found
        metrics = assignment_metrics(
            graph, result, search.layer_count, search.torus_count
        )
        status = "invalid_assignment" if metrics["assignment_violations"] else "ok"
        emit(
            "assignment",
            {
                "status": status,
                "solver": trace,
                "ranks": list(result.node_to_layer.items()),
                "layers": search.layer_count,
                "solver_status": result.solver_status,
                "wrap_edges": [e for e, wraps in result.torus_flags.items() if wraps],
            },
        )
    except Exception as error:
        emit(
            "assignment",
            {
                "status": "solver_error",
                "error": type(error).__name__,
                "errno": getattr(error, "errno", None),
                "solver": trace,
            },
        )


def worker():
    from torus_study.block_bk import study

    manifest = json.load(sys.stdin)
    settings = manifest.pop("settings")
    events = Path(manifest.pop("events"))

    def emit(variant, values):
        append(
            events,
            {
                "experiment": settings["phase"],
                "variant": variant,
                "case": manifest["id"],
                **values,
            },
        )

    try:
        if settings["phase"] == "prepare":
            prepare(manifest, settings, emit)
        else:
            study(manifest, emit)
    except Exception as error:
        emit(
            "worker",
            {
                "status": "stage_error",
                "error": type(error).__name__,
                "message": str(error),
            },
        )


def execute(args, case, index, work, options):
    path = work / f"{index:03}.jsonl"
    with subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "--worker"],
        stdin=subprocess.PIPE,
        encoding="utf-8",
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=ROOT,
        start_new_session=True,
        env={
            **os.environ,
            "PYTHONHASHSEED": "0",
            "PYTHONDONTWRITEBYTECODE": "1",
            "MPLBACKEND": "Agg",
        },
    ) as process:
        try:
            process.communicate(
                payload({**case, "settings": options, "events": str(path)}),
                timeout=args.case_wall_seconds,
            )
            worker_status = (
                "finished"
                if process.returncode == 0
                else f"worker_exit_{process.returncode}"
            )
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as error:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()
            if isinstance(error, KeyboardInterrupt):
                raise
            worker_status = "worker_timeout"
    last = {row["variant"]: row for row in read_lines(path)}
    for row in last.values():
        if row["status"] == "geometry_started":
            row["status"] = (
                "geometry_timeout"
                if worker_status == "worker_timeout"
                else "geometry_incomplete"
            )
    return {"case": case["id"], "status": worker_status, "outcomes": last}


def settings(args):
    return {
        "phase": args.phase,
        "case_wall_seconds": args.case_wall_seconds,
        "jobs": args.jobs,
        "solver_seconds": args.solver_seconds,
        "local_license": args.local_license,
        "previous_commit": PREVIOUS,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "source_sha256": {
            str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
            for p in (
                Path(__file__).resolve(),
                ROOT / "experiments/torus_study/block_bk.py",
            )
        },
    }


def chosen_cases(args, available):
    if args.phase == "prepare":
        return [c for c in available if c["cohort"] == "large"]
    if args.phase == "smoke":
        groups = ("explore-ws_ring-20-2-2", "explore-ws_random-20-2-2")
        first = [next(c for c in available if c["id"] == name) for name in groups]
        first.append(
            next(
                c
                for c in available
                if c["previous_seam"] == "legacy" and c["nodes"] == 20
            )
        )
        first.append(next(c for c in available if c["cohort"] == "public"))
        return first
    if args.phase == "large":
        if args.prepared is None:
            raise ValueError("--prepared is required to compare large inputs")
        prepared = {
            row["case"]: row for row in read_lines(args.prepared / "records.jsonl")
        }
        selected = []
        for case in available:
            if case["cohort"] != "large":
                continue
            record = prepared[case["id"]]["outcomes"].get("assignment", {})
            data = assignment(record) if record.get("status") == "ok" else None
            selected.append(
                {**case, "assignment": data, "assignment_status": record.get("status")}
            )
        return selected
    return [c for c in available if c["cohort"] != "large"]


def run(args):
    if args.input_manifest is None:
        cases = chosen_cases(args, inputs())
    else:
        cases = list(read_lines(args.input_manifest))
        if not cases:
            raise ValueError("input manifest is empty")
        if args.phase == "smoke":
            cases = chosen_cases(args, cases)
    args.output.mkdir(parents=True, exist_ok=False)
    work = args.output / "workers"
    work.mkdir()
    options = settings(args)
    (args.output / "settings.json").write_text(json.dumps(options, indent=2) + "\n")
    for case in cases:
        append(args.output / "inputs.jsonl", case)
    print(f"{args.phase}: {len(cases)} cases, {args.jobs} workers", flush=True)
    results = {}
    with ThreadPoolExecutor(args.jobs) as pool:
        jobs = []
        for index, case in enumerate(cases):
            if args.phase != "prepare" and case["assignment"] is None:
                results[case["id"]] = {
                    "case": case["id"],
                    "status": "no_upstream_assignment",
                    "outcomes": {},
                }
            else:
                jobs.append(pool.submit(execute, args, case, index, work, options))
        for completed, future in enumerate(as_completed(jobs), 1):
            result = future.result()
            results[result["case"]] = result
            if completed == 1 or completed % 10 == 0 or completed == len(jobs):
                print(
                    f"{completed}/{len(jobs)}: {result['case']} {result['status']}",
                    flush=True,
                )
    for case in cases:
        append(args.output / "records.jsonl", results[case["id"]])


def main():
    if sys.argv[1:] == ["--worker"]:
        worker()
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--phase", choices=("smoke", "main", "prepare", "large"), default="main"
    )
    parser.add_argument("--prepared", type=Path)
    parser.add_argument(
        "--input-manifest",
        type=Path,
        help="Replay a saved input manifest with its frozen assignments",
    )
    parser.add_argument("--jobs", type=int, default=7)
    parser.add_argument("--case-wall-seconds", type=float, default=360)
    parser.add_argument("--solver-seconds", type=float, default=30)
    parser.add_argument("--local-license", action="store_true")
    run(parser.parse_args())


if __name__ == "__main__":
    main()

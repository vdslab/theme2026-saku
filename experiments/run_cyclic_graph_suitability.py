"""Run or resume the matched cyclic graph evaluation from the repository root."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
from time import perf_counter

from run_torus_study import ROOT, append, payload, read_lines, write_csv

METHODS = ("torus", "dot", "radial")
COHORTS = ("smoke", "explore", "confirm", "scale", "oracle")


def work():
    from torus_layout.models import Graph
    from torus_study.cyclic_trial import run_baseline, run_torus

    case, method, settings, given_path = json.load(sys.stdin)
    path = Path(given_path)
    graph = Graph(
        tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
    )

    def emit(variant, metrics):
        append(path, {"case": case["id"], "method": variant, **metrics})

    if method == "torus":
        run_torus(graph, case, settings, path.with_suffix(".solver.jsonl"), emit)
    else:
        run_baseline(
            method, graph, case, settings, path.with_suffix(".metrics.jsonl"), emit
        )


def run_one(case, method, settings, output):
    path = output / "workers" / f"{case['id']}-{method}.jsonl"
    if path.with_suffix(".done").is_file():
        return list(read_lines(path))
    if path.exists():
        suffix = 1
        while path.with_suffix(f".interrupted-{suffix}.jsonl").exists():
            suffix += 1
        for previous in path.parent.glob(f"{path.stem}*.jsonl"):
            if ".interrupted-" not in previous.name:
                previous.rename(previous.with_suffix(f".interrupted-{suffix}.jsonl"))
    trace_path = path.with_suffix(".solver.jsonl")
    began = perf_counter()
    status = "worker_incomplete"
    command = [sys.executable, str(Path(__file__).resolve()), "--worker"]
    with subprocess.Popen(
        command,
        cwd=ROOT,
        start_new_session=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
        env={
            **os.environ,
            "MPLBACKEND": "Agg",
            "PYTHONHASHSEED": "0",
            "PYTHONDONTWRITEBYTECODE": "1",
        },
    ) as proc:
        try:
            proc.communicate(
                payload((case, method, settings, str(path))),
                timeout=settings["case_seconds"],
            )
            if proc.returncode:
                status = f"worker_exit_{proc.returncode}"
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate()
            status = "worker_timeout"
    rows = list(read_lines(path))
    elapsed = perf_counter() - began
    done = {row["method"] for row in rows}
    expected = [method]
    if method == "torus" and case["ablation"]:
        expected.extend(("full", "no_balance", "no_sifting", "no_dp", "bk"))
    if method == "torus" and case["cohort"] in {"smoke", "oracle"}:
        expected.append("linear_search")
    for variant in expected:
        if variant in done:
            continue
        if method in done:
            parent = next(row for row in rows if row["method"] == method)
            if parent["status"] != "ok":
                status = "upstream_" + parent["status"]
        row = {
            "case": case["id"],
            "method": variant,
            "status": status,
            "worker_seconds": elapsed,
        }
        if status == "worker_timeout":
            evidence = list(
                read_lines(
                    trace_path
                    if method == "torus"
                    else path.with_suffix(".metrics.jsonl")
                )
            )
            if (
                evidence
                and evidence[-1]["kind"] == "geometry_started"
                and variant == method
            ):
                partial = {
                    key: value for key, value in evidence[-1].items() if key != "kind"
                }
                row.update(partial, status="geometry_timeout", stage="geometry")
            elif evidence and evidence[-1]["kind"] == "pipeline_complete":
                row.update(stage="geometry_or_ablation", checkpoint=evidence[-1])
            elif evidence:
                row.update(stage=evidence[-1]["kind"], last_solver_record=evidence[-1])
        append(path, row)
        rows.append(row)
    path.with_suffix(".done").touch()
    return rows


def source_fingerprint():
    scripts = (
        "plot_framework_examples.py",
        "run_pipeline_ablation.py",
        "run_torus_study.py",
    )
    relevant = [
        Path(__file__),
        *(ROOT / "experiments" / name for name in scripts),
        *sorted((ROOT / "experiments/torus_study").glob("*.py")),
        *sorted((ROOT / "src").rglob("*.py")),
    ]
    digest = sha256()
    for path in relevant:
        digest.update(path.relative_to(ROOT).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def settings_for(args):
    from gurobipy import gurobi

    executable = shutil.which(args.dot)
    if executable is None:
        raise ValueError("Graphviz dot executable unavailable")
    return {
        "dot": executable,
        "dot_seconds": args.dot_seconds,
        "case_seconds": args.case_seconds,
        "limits": [args.solve_seconds, args.extend_seconds],
        "local_license": args.local_license,
        "jobs": args.jobs,
        "cohorts": args.cohort,
        "case_ids": args.case_id,
        "methods": args.methods,
        "solver_seed": 0,
        "solver_threads": 1,
        "gurobi": list(gurobi.version()),
        "python": platform.python_version(),
        "dot_version": subprocess.run(
            [executable, "-V"], capture_output=True, text=True, timeout=15, check=True
        ).stderr.strip(),
        "platform": platform.platform(),
        "source_sha256": source_fingerprint(),
    }


def run(args):
    from torus_study.cyclic_inputs import build_cases

    output = args.output.resolve()
    settings = settings_for(args)
    output.mkdir(parents=True, exist_ok=True)
    (output / "workers").mkdir(exist_ok=True)
    config = output / "settings.json"
    inputs = output / "inputs.jsonl"
    if config.exists():
        if settings != json.loads(config.read_text()):
            raise ValueError("resume requires the saved settings and source version")
        cases = list(read_lines(inputs))
    else:
        cases = [
            case
            for case in build_cases(args.cohort)
            if not args.case_id or case["id"] in args.case_id
        ]
        if (
            not cases
            or args.case_id
            and {case["id"] for case in cases} != set(args.case_id)
        ):
            raise ValueError("case selection failed")
        with inputs.open("x", encoding="utf-8") as file:
            for case in cases:
                print(payload(case), file=file)
        config.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n")
    lookup = {case["id"]: case for case in cases}
    # Interleave baselines with torus. Independent worker groups keep a slow
    # optimizer or evaluator from suppressing the other methods for that input.
    tasks = [(case, method) for case in cases for method in args.methods]
    print(
        f"{len(cases)} inputs, {len(tasks)} independent workers, jobs={args.jobs}",
        flush=True,
    )
    rows = []
    started = perf_counter()
    with ThreadPoolExecutor(args.jobs) as pool:
        futures = [
            pool.submit(run_one, case, method, settings, output)
            for case, method in tasks
        ]
        for index, future in enumerate(as_completed(futures), 1):
            rows.extend(future.result())
            if index <= 6 or index % 25 == 0 or index == len(tasks):
                print(
                    f"{index}/{len(tasks)} workers in {perf_counter() - started:.1f}s",
                    flush=True,
                )
    rows.sort(key=lambda row: (row["case"], row["method"]))
    with (output / "rows.jsonl").open("w", encoding="utf-8") as file:
        for row in rows:
            print(payload(row), file=file)
    write_csv(
        output / "results.csv",
        [
            {
                **{
                    key: lookup[row["case"]][key]
                    for key in (
                        "family",
                        "cohort",
                        "nodes",
                        "edges",
                        "seed",
                        "witness_length",
                        "largest_scc_fraction",
                    )
                },
                **{
                    key: value
                    for key, value in row.items()
                    if not isinstance(value, (dict, list))
                },
            }
            for row in rows
        ],
    )


def main():
    if sys.argv[1:] == ["--worker"]:
        work()
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cohort", choices=COHORTS, nargs="+", required=True)
    parser.add_argument("--case-id", action="append")
    parser.add_argument("--methods", choices=METHODS, nargs="+", default=list(METHODS))
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--dot", default="dot")
    parser.add_argument("--local-license", action="store_true")
    parser.add_argument("--solve-seconds", type=float, default=6)
    parser.add_argument("--extend-seconds", type=float, default=30)
    parser.add_argument("--case-seconds", type=float, default=360)
    parser.add_argument("--dot-seconds", type=float, default=120)
    args = parser.parse_args()
    if (
        not 0 < args.solve_seconds < args.extend_seconds < args.case_seconds
        or args.jobs < 1
    ):
        parser.error(
            "require positive jobs and 0 < solve-seconds < extend-seconds < case-seconds"
        )
    run(args)


if __name__ == "__main__":
    main()

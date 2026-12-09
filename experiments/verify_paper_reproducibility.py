"""Verify paper experiment reproducibility on clean commits and capture runtime environment."""

from __future__ import annotations

import argparse
import csv
import importlib.metadata
import json
import math
import platform
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from gurobipy import gurobi

DEFAULT_OUTPUT = Path("output/paper_reproducibility_check_20261210")

SYNTH_CSV = Path("output/paper_synthetic_benchmark_20261208/results.csv")
SYNTH_INPUTS = Path("output/paper_synthetic_benchmark_20261208/inputs.jsonl")
REAL_CSV = Path("output/real_graph_benchmarks_20261208/results.csv")
ABLATION_CSV = Path("output/paper_pipeline_ablation_20261208/results.csv")
ABLATION_INPUTS = Path("experiments/paper_ablation_inputs.jsonl")

SYNTH_VERIFY_IDS = (
    "ws_ring-20-2-1001",
    "ws_random-20-2-1001",
    "scc_chain-20-2-1003",
    "random-20-2-1003",
    "dag-20-2-1001",
    "cycle_ring-20-2-2001",
    "cycle_random-20-2-2001",
    "cycle_random-20-2-2002",
    "ws_ring-50-2-1001",
    "scc_chain-50-2-1003",
)

REAL_VERIFY_IDS = (
    "iscas89_circuits-s27",
    "tfl-circle-hammersmith-city-outbound",
    "student_government-ask-recall",
    "aquanet-arctic-seas",
    "north-g-20-45",
    "dutch_classrooms-school22-w1",
)

ABLATION_VERIFY_IDS = (
    "ws_ring-20-2-1001",
    "random-20-2-1003",
)

PERIODIC_INT_FIELDS = (
    "model_layers",
    "used_layers",
    "dummy_nodes",
    "geometric_crossings",
    "reverse_direction_edges",
    "bends",
    "x_seam_edges",
    "y_seam_edges",
    "y_seam_events",
)
PERIODIC_STR_FIELDS = ("status", "seam_method_used")
PERIODIC_FLOAT_FIELDS = ("fundamental_area", "total_edge_length")

BASELINE_INT_FIELDS = (
    "geometric_crossings",
    "reverse_direction_edges",
    "bends",
)
BASELINE_STR_FIELDS = ("status",)
BASELINE_FLOAT_FIELDS = ("total_edge_length",)

ABLATION_INT_FIELDS = (
    "model_layers",
    "used_layers",
    "dummy_nodes",
    "geometric_crossings",
    "bends",
    "x_seam_edges",
    "y_seam_edges",
    "y_seam_events",
)
ABLATION_STR_FIELDS = ("status", "seam_method_used")
ABLATION_FLOAT_FIELDS = ("fundamental_area", "total_edge_length")


def _run_cmd(cmd: list[str]) -> str:
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        out = (res.stdout or res.stderr).strip()
        return out
    except (OSError, subprocess.SubprocessError):
        return ""


def _read_dotenv_key_names(dotenv_path: Path) -> list[str]:
    """Return only key names from .env without ever reading or exposing secret values."""
    if not dotenv_path.exists():
        return []
    keys: list[str] = []
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key = line.split("=", 1)[0].strip()
        if key:
            keys.append(key)
    return keys


def collect_environment(*, dot_executable: str = "dot") -> dict[str, Any]:
    """Collect host hardware, OS, software versions, and Git cleanliness metadata."""
    packages = (
        "gurobipy",
        "networkx",
        "numpy",
        "scipy",
        "matplotlib",
        "pillow",
        "pymupdf",
        "pypdf",
        "python-dotenv",
        "pytest",
        "ruff",
        "pyright",
    )
    pkg_versions: dict[str, str | None] = {}
    for pkg in packages:
        try:
            pkg_versions[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            pkg_versions[pkg] = None

    mem_bytes_str = _run_cmd(["sysctl", "-n", "hw.memsize"])
    mem_gib = (
        round(int(mem_bytes_str) / (1024**3), 2) if mem_bytes_str.isdigit() else None
    )
    phys_cpu_str = _run_cmd(["sysctl", "-n", "hw.physicalcpu"])
    log_cpu_str = _run_cmd(["sysctl", "-n", "hw.logicalcpu"])

    git_status_all = _run_cmd(["git", "status", "--porcelain"])
    git_diff_code = _run_cmd(["git", "diff", "HEAD", "--", "src/", "experiments/"])

    return {
        "os": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "product_name": _run_cmd(["sw_vers", "-productName"]),
            "product_version": _run_cmd(["sw_vers", "-productVersion"]),
            "build_version": _run_cmd(["sw_vers", "-buildVersion"]),
        },
        "hardware": {
            "cpu_brand": _run_cmd(["sysctl", "-n", "machdep.cpu.brand_string"]),
            "physical_cpus": int(phys_cpu_str) if phys_cpu_str.isdigit() else None,
            "logical_cpus": int(log_cpu_str) if log_cpu_str.isdigit() else None,
            "memory_bytes": int(mem_bytes_str) if mem_bytes_str.isdigit() else None,
            "memory_gib": mem_gib,
        },
        "python": {
            "version": platform.python_version(),
            "implementation": platform.python_implementation(),
            "executable": sys.executable,
        },
        "gurobi": {
            "version": ".".join(map(str, gurobi.version())),
            "dotenv_present": Path(".env").exists(),
            "dotenv_keys": [
                k for k in _read_dotenv_key_names(Path(".env")) if k.startswith("GRB_")
            ],
            "solver_threads": 1,
            "execution_mode": "single-process sequential",
        },
        "graphviz": {
            "dot_version": _run_cmd([dot_executable, "-V"]),
        },
        "packages": pkg_versions,
        "git": {
            "commit": _run_cmd(["git", "rev-parse", "HEAD"]),
            "branch": _run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"]),
            "dirty": bool(git_status_all),
            "code_dirty_src_experiments": bool(git_diff_code),
        },
    }


def compare_metric_rows(
    expected: dict[str, Any],
    actual: dict[str, Any],
    *,
    str_fields: Sequence[str],
    int_fields: Sequence[str],
    float_fields: Sequence[str],
    tol: float = 1e-6,
) -> tuple[bool, list[str]]:
    """Compare deterministic integer, string, and float metrics between expected and actual."""
    mismatches: list[str] = []
    for key in str_fields:
        ev_raw = expected.get(key)
        av_raw = actual.get(key)
        ev = "" if ev_raw is None else str(ev_raw).strip()
        av = "" if av_raw is None else str(av_raw).strip()
        if ev != av:
            mismatches.append(f"{key}: expected={ev!r} actual={av!r}")
    for key in int_fields:
        ev_raw = expected.get(key, "")
        av_raw = actual.get(key, "")
        if ev_raw == "" and av_raw == "":
            continue
        if ev_raw == "" or av_raw == "":
            mismatches.append(f"{key}: expected={ev_raw!r} actual={av_raw!r}")
            continue
        ev_i = int(round(float(ev_raw)))
        av_i = int(round(float(av_raw)))
        if ev_i != av_i:
            mismatches.append(f"{key}: expected={ev_i} actual={av_i}")
    for key in float_fields:
        ev_raw = expected.get(key, "")
        av_raw = actual.get(key, "")
        if ev_raw == "" and av_raw == "":
            continue
        if ev_raw == "" or av_raw == "":
            mismatches.append(f"{key}: expected={ev_raw!r} actual={av_raw!r}")
            continue
        ev_f = float(ev_raw)
        av_f = float(av_raw)
        if not (math.isfinite(ev_f) and math.isfinite(av_f)) or abs(ev_f - av_f) > tol:
            mismatches.append(f"{key}: expected={ev_f} actual={av_f}")
    return len(mismatches) == 0, mismatches


def _load_csv_index(
    path: Path, key_cols: tuple[str, str]
) -> dict[tuple[str, str], dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return {(r[key_cols[0]], r[key_cols[1]]): r for r in rows}


def _load_jsonl_map(path: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as f:
        for line in f:
            rec = json.loads(line)
            out[rec["id"]] = rec
    return out


def verify_representative_cases(
    *,
    dot_executable: str = "dot",
    real_cache: Path = Path("/private/tmp/saku-real-sources"),
    tfl_json: Path = Path("experiments/tfl_outbound.json"),
    local_license: bool = False,
) -> list[dict[str, Any]]:
    """Re-run representative and fallback cases and compare against saved CSVs."""
    import run_paper_pipeline_ablation as abl_mod
    import run_paper_synthetic_benchmark as synth_mod
    import run_real_graph_four_methods as real_mod
    from torus_layout.models import Graph

    results: list[dict[str, Any]] = []

    # 1. Synthetic benchmark (10 cases x 4 methods = 40)
    synth_expected = _load_csv_index(SYNTH_CSV, ("case_id", "method"))
    synth_inputs = _load_jsonl_map(SYNTH_INPUTS)
    for cid in SYNTH_VERIFY_IDS:
        case = synth_inputs[cid]
        graph = Graph(
            tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
        )
        t_row, c_row, _ = synth_mod._run_periodic(
            case, graph, 10.0, 180.0, local_license=local_license
        )
        d_row = synth_mod._run_dot(case, graph, dot_executable, 180.0)
        r_row = synth_mod._run_radial(case, graph, 180.0)
        for method, actual in (
            ("torus", t_row),
            ("cylinder", c_row),
            ("dot", d_row),
            ("radial", r_row),
        ):
            is_periodic = method in ("torus", "cylinder")
            ok, diffs = compare_metric_rows(
                synth_expected[(cid, method)],
                actual,
                str_fields=PERIODIC_STR_FIELDS if is_periodic else BASELINE_STR_FIELDS,
                int_fields=PERIODIC_INT_FIELDS if is_periodic else BASELINE_INT_FIELDS,
                float_fields=(
                    PERIODIC_FLOAT_FIELDS if is_periodic else BASELINE_FLOAT_FIELDS
                ),
            )
            results.append(
                {
                    "dataset": "synthetic",
                    "case_id": cid,
                    "variant_or_method": method,
                    "exact_match": ok,
                    "mismatches": "; ".join(diffs),
                }
            )

    # 2. Real graph benchmark (6 cases x 4 methods = 24)
    real_expected = _load_csv_index(REAL_CSV, ("case_id", "method"))
    real_cases = {c["id"]: c for c in real_mod.load_real_cases(real_cache, tfl_json)}
    for cid in REAL_VERIFY_IDS:
        case = real_cases[cid]
        graph = real_mod._graph_from(case)
        t_row, c_row, _ = real_mod._run_periodic(
            case, graph, 10.0, 120.0, local_license=local_license
        )
        d_row = real_mod._run_dot(case, graph, dot_executable, 120.0)
        r_row = real_mod._run_radial(case, graph, 120.0)
        for method, actual in (
            ("torus", t_row),
            ("cylinder", c_row),
            ("dot", d_row),
            ("radial", r_row),
        ):
            is_periodic = method in ("torus", "cylinder")
            ok, diffs = compare_metric_rows(
                real_expected[(cid, method)],
                actual,
                str_fields=PERIODIC_STR_FIELDS if is_periodic else BASELINE_STR_FIELDS,
                int_fields=PERIODIC_INT_FIELDS if is_periodic else BASELINE_INT_FIELDS,
                float_fields=(
                    PERIODIC_FLOAT_FIELDS if is_periodic else BASELINE_FLOAT_FIELDS
                ),
            )
            results.append(
                {
                    "dataset": "real",
                    "case_id": cid,
                    "variant_or_method": method,
                    "exact_match": ok,
                    "mismatches": "; ".join(diffs),
                }
            )

    # 3. Pipeline ablation (2 cases x 8 variants = 16)
    abl_expected = _load_csv_index(ABLATION_CSV, ("case_id", "variant"))
    abl_inputs = _load_jsonl_map(ABLATION_INPUTS)
    for cid in ABLATION_VERIFY_IDS:
        case = abl_inputs[cid]
        v_rows, _ = abl_mod.run_ablation_case(
            case, 10.0, 120.0, local_license=local_license
        )
        for actual in v_rows:
            variant = str(actual["variant"])
            ok, diffs = compare_metric_rows(
                abl_expected[(cid, variant)],
                actual,
                str_fields=ABLATION_STR_FIELDS,
                int_fields=ABLATION_INT_FIELDS,
                float_fields=ABLATION_FLOAT_FIELDS,
            )
            results.append(
                {
                    "dataset": "ablation",
                    "case_id": cid,
                    "variant_or_method": variant,
                    "exact_match": ok,
                    "mismatches": "; ".join(diffs),
                }
            )

    return results


def _write_csv(
    path: Path, fieldnames: Sequence[str], rows: Sequence[dict[str, Any]]
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--dot", default="dot")
    parser.add_argument(
        "--real-cache", type=Path, default=Path("/private/tmp/saku-real-sources")
    )
    parser.add_argument(
        "--tfl-json", type=Path, default=Path("experiments/tfl_outbound.json")
    )
    parser.add_argument("--local-license", action="store_true")
    parser.add_argument("--env-only", action="store_true")
    args = parser.parse_args()

    out_dir: Path = args.output
    out_dir.mkdir(parents=True, exist_ok=True)

    env = collect_environment(dot_executable=args.dot)
    (out_dir / "environment.json").write_text(
        json.dumps(env, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    if args.env_only:
        print(f"Wrote environment metadata to {out_dir}")
        return

    rows = verify_representative_cases(
        dot_executable=args.dot,
        real_cache=args.real_cache,
        tfl_json=args.tfl_json,
        local_license=args.local_license,
    )
    _write_csv(
        out_dir / "verification_results.csv",
        ["dataset", "case_id", "variant_or_method", "exact_match", "mismatches"],
        rows,
    )
    matched = sum(1 for r in rows if r["exact_match"])
    summary = {
        "total_checks": len(rows),
        "exact_matches": matched,
        "mismatches": len(rows) - matched,
        "all_matched": matched == len(rows),
        "git_commit": env["git"]["commit"],
        "git_dirty": env["git"]["dirty"],
        "code_dirty_src_experiments": env["git"]["code_dirty_src_experiments"],
    }
    (out_dir / "verification_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(
        f"Verification complete: {matched}/{len(rows)} exact matches "
        f"(dirty={env['git']['dirty']}, code_dirty={env['git']['code_dirty_src_experiments']})"
    )
    if matched != len(rows):
        sys.exit(1)


if __name__ == "__main__":
    main()

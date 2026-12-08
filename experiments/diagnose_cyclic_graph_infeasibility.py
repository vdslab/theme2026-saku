"""Check a fixed search assignment against the downstream quadratic model."""

import argparse
from math import isfinite
from pathlib import Path

import gurobipy as gp
from gurobipy import GRB

from run_torus_study import append, read_lines
from summarize_cyclic_graph_suitability import solver_rows
from torus_layout.layering.lib.model import add_layer_variables_and_constraints
from torus_layout.layering.lib.solver import create_gurobi_env
from torus_layout.models import Edge, Graph, Node


def finite_bound(model):
    try:
        value = model.ObjBound
    except (AttributeError, gp.GurobiError):
        return None
    return value if isfinite(value) and abs(value) < GRB.INFINITY else None


def validate(graph, ranks, flags, layers, wraps):
    spans = [ranks[v] - ranks[u] + layers * flags[u, v] for u, v in graph.edges]
    return (
        set(ranks) == set(graph.nodes)
        and set(flags) == set(graph.edges)
        and all(0 <= rank < layers for rank in ranks.values())
        and all(1 <= span < layers for span in spans)
        and sum(flags.values()) == wraps
    )


type Witness = tuple[dict[Node, int], dict[Edge, int]]


def raise_wrap_count(graph, assignment, layers, wraps) -> Witness | None:
    """Use adjacent swaps, keeping one same-layer nonedge when needed."""
    ranks, flags = assignment
    if validate(graph, ranks, flags, layers, wraps):
        return assignment
    n = len(graph.nodes)
    arcs = set(graph.edges)
    order = sorted(graph.nodes, key=lambda node: (ranks[node], node))
    if layers < n - 1:
        return None
    tie = None
    if layers == n - 1:
        tie = next(
            (
                i
                for i in range(1, n)
                if (order[i - 1], order[i]) not in arcs
                and (order[i], order[i - 1]) not in arcs
            ),
            None,
        )
        if tie is None:
            return None

    def assignment_for_order():
        new = {node: i - (tie is not None and i >= tie) for i, node in enumerate(order)}
        return new, {edge: int(new[edge[0]] > new[edge[1]]) for edge in graph.edges}

    result = assignment_for_order()
    count = sum(result[1].values())
    if count == wraps:
        return result
    if count > wraps:
        return None
    for left in range(tie + 1 if tie is not None else 0, n):
        for i in range(n - 1, left, -1):
            a, b = order[i - 1 : i + 1]
            order[i - 1], order[i] = b, a
            count += int((a, b) in arcs) - int((b, a) in arcs)
            if count == wraps:
                return assignment_for_order()
    return None


def solve(env, graph, layers, wraps, condition, limit, *, witness=None, settings=None):
    nodes, edges = list(graph.nodes), list(set(graph.edges))
    with gp.Model(name=f"Cyclic_Diagnostic_{condition}", env=env) as model:
        model.Params.Threads = 1
        model.Params.Seed = 0
        model.Params.TimeLimit = limit
        for name, value in (settings or {}).items():
            model.setParam(name, value)
        minimum_spans = dict.fromkeys(edges, 1)
        stop_at_target = condition == "wrap_minimization_witness"
        y, t = add_layer_variables_and_constraints(
            model,
            nodes,
            edges,
            layers,
            minimum_spans,
            None if stop_at_target else wraps,
        )
        if stop_at_target:
            model.setObjective(gp.quicksum(t.values()), GRB.MINIMIZE)
            model.Params.BestObjStop = wraps + 1e-6
        elif condition != "fixed_linear_feasibility":
            objective = gp.quicksum(
                (y[v] - y[u] + layers * t[u, v]) ** 2 for u, v in edges
            )
            model.setObjective(objective, GRB.MINIMIZE)
        if witness is not None:
            ranks, flags = witness
            for node, var in y.items():
                var.LB = var.UB = ranks[node]
            for edge, var in t.items():
                var.LB = var.UB = flags[edge]
        model.optimize()
        raw = {
            "condition": condition,
            "status": model.Status,
            "solutions": model.SolCount,
            "objective": model.ObjVal if model.SolCount else None,
            "bound": finite_bound(model),
            "seconds": model.Runtime,
            "limit": limit,
            "settings": settings,
        }
        assignment = None
        if model.SolCount:
            assignment = (
                {node: round(var.X) for node, var in y.items()},
                {edge: round(var.X) for edge, var in t.items()},
            )
            raw["validated"] = validate(graph, *assignment, layers, wraps)
        return raw, assignment


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("case")
    parser.add_argument("output", type=Path)
    parser.add_argument("--recover-wrap-witness", action="store_true")
    args = parser.parse_args()
    case = next(
        row for row in read_lines(args.root / "inputs.jsonl") if row["id"] == args.case
    )
    trials = [
        row
        for row in solver_rows(args.root)
        if row["case"] == args.case
        and not row["oracle"]
        and ".interrupted-" not in row["source"]
        and row["kind"] == "search"
        and row.get("final")
    ]
    if not trials or trials[0].get("objective") is None:
        raise ValueError("missing reference search trial")
    target = round(trials[0]["objective"])
    layers, wraps = min(
        (row["layers"], round(row["objective"]))
        for row in trials
        if row.get("objective") is not None and round(row["objective"]) <= target
    )
    graph = Graph(
        tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
    )
    with args.output.open("x", encoding="utf-8"):
        pass
    append(
        args.output,
        {"case": args.case, "layers": layers, "wraps": wraps, "upper_trial": target},
    )
    with create_gurobi_env() as env:
        if args.recover_wrap_witness:
            row, witness = solve(
                env, graph, layers, wraps, "wrap_minimization_witness", 180
            )
            if witness is not None:
                witness = raise_wrap_count(graph, witness, layers, wraps)
        else:
            row, witness = solve(
                env, graph, layers, wraps, "fixed_linear_feasibility", 90
            )
        if witness is not None:
            row["validated"] = validate(graph, *witness, layers, wraps)
            if not row["validated"]:
                raise ValueError("candidate violates original fixed constraints")
            row["ranks"] = list(witness[0].items())
            row["wrap_edges"] = [edge for edge, flag in witness[1].items() if flag]
        append(args.output, row)
        row, _ = solve(env, graph, layers, wraps, "production_quadratic", 30)
        append(args.output, row)
        if witness is not None:
            row, _ = solve(
                env,
                graph,
                layers,
                wraps,
                "quadratic_at_validated_witness",
                30,
                witness=witness,
            )
            append(args.output, row)
        row, _ = solve(
            env,
            graph,
            layers,
            wraps,
            "quadratic_without_presolve",
            30,
            settings={"Presolve": 0},
        )
        append(args.output, row)


if __name__ == "__main__":
    main()

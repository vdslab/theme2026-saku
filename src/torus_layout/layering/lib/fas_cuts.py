"""Short-cycle inequalities and lazy cuts for minimum feedback arc sets."""

from collections import deque
from collections.abc import Callable
from typing import Any

import gurobipy as gp
from gurobipy import GRB

from ...models import Edge, Flags, Node, SolverStatus
from .results import has_assignment
from .scc import decompose_scc
from .solver import acquire_gurobi_env, run_optimize
from .status import normalize_gurobi_status


def find_two_cycles(edges: list[Edge]) -> list[tuple[Edge, Edge]]:
    remaining = set(edges)
    cycles: list[tuple[Edge, Edge]] = []
    for u, v in edges:
        if u != v and (u, v) in remaining and (v, u) in remaining:
            cycles.append(((u, v), (v, u)))
            remaining.difference_update(((u, v), (v, u)))
    return cycles


def find_three_cycles(
    edges: list[Edge], *, max_cycles: int = 5000
) -> list[tuple[Edge, Edge, Edge]]:
    if max_cycles <= 0:
        return []
    outgoing: dict[Node, dict[Node, None]] = {}
    incoming: dict[Node, set[Node]] = {}
    for u, v in edges:
        outgoing.setdefault(u, {})[v] = None
        outgoing.setdefault(v, {})
        incoming.setdefault(v, set()).add(u)

    index = {node: i for i, node in enumerate(outgoing)}
    cycles: list[tuple[Edge, Edge, Edge]] = []
    for a, neighbors in outgoing.items():
        predecessors = incoming.get(a, set())
        for b in neighbors:
            if index[b] <= index[a]:
                continue
            for c in outgoing[b]:
                if c != b and index[c] > index[a] and c in predecessors:
                    cycles.append(((a, b), (b, c), (c, a)))
                    if len(cycles) == max_cycles:
                        return cycles
    return cycles


def _shortest_return_path(
    start: Node, end: Node, adjacency: dict[Node, list[Node]]
) -> list[Edge]:
    queue = deque([start])
    parent: dict[Node, Node] = {start: start}
    while end not in parent:
        u = queue.popleft()
        for v in adjacency[u]:
            if v not in parent:
                parent[v] = u
                queue.append(v)

    path: list[Edge] = []
    while end != start:
        u = parent[end]
        path.append((u, end))
        end = u
    return path[::-1]


def find_violated_cycles(nodes: list[Node], zero_edges: list[Edge]) -> list[list[Edge]]:
    decomposition = decompose_scc(nodes, zero_edges)
    cycles: list[list[Edge]] = []
    covered: set[Edge] = set()
    for component, edges in zip(decomposition.components, decomposition.intra_edges):
        if not edges:
            continue
        adjacency: dict[Node, list[Node]] = {node: [] for node in component}
        for u, v in edges:
            adjacency[u].append(v)
            if u == v and (u, v) not in covered:
                cycles.append([(u, v)])
                covered.add((u, v))
        for u, v in edges:
            if (u, v) not in covered:
                cycle = [(u, v), *_shortest_return_path(v, u, adjacency)]
                cycles.append(cycle)
                covered.update(cycle)
    return cycles


def add_short_cycle_constraints(
    model: gp.Model,
    edges: list[Edge],
    t: gp.tupledict[Edge, gp.Var],
    *,
    base_rows: int,
    bound_wrapped_cycles: bool = False,
) -> None:
    two_cycles = find_two_cycles(edges)
    for first, second in two_cycles:
        model.addConstr(t[first] + t[second] == 1)
    remaining_rows = 1600 - base_rows - len(two_cycles)
    max_cycles = min(400, max(0, remaining_rows))
    three_cycles = find_three_cycles(edges, max_cycles=max_cycles)
    add_upper_bounds = bound_wrapped_cycles and 2 * len(three_cycles) <= remaining_rows
    for cycle in three_cycles:
        total = gp.quicksum(t[edge] for edge in cycle)
        model.addConstr(total >= 1)
        if add_upper_bounds:
            model.addConstr(total <= 2)


def solve_min_fas_component_gurobi(
    nodes: list[Node],
    edges: list[Edge],
    *,
    env_factory: Callable[[], gp.Env],
    optimize_fn: Any,
) -> tuple[Flags | None, int | None, int, SolverStatus, float]:
    edges = list(dict.fromkeys(edges))
    if not edges:
        return {}, 0, int(GRB.OPTIMAL), "OPTIMAL", 0.0

    with (
        acquire_gurobi_env(env_factory) as env,
        gp.Model(name="Torus_MinFAS_LazyCut", env=env) as model,
    ):
        t = model.addVars(edges, vtype=GRB.BINARY, name="t")
        model.Params.LazyConstraints = 1
        self_loops = [(u, v) for u, v in edges if u == v]
        add_short_cycle_constraints(model, edges, t, base_rows=len(self_loops))
        for edge in self_loops:
            model.addConstr(t[edge] == 1)
        model.setObjective(gp.quicksum(t.values()), GRB.MINIMIZE)

        def callback(candidate: gp.Model, where: int) -> None:
            if where == GRB.Callback.MIPSOL:
                values = candidate.cbGetSolution(t)
                zero_edges = [edge for edge in edges if values[edge] < 0.5]
                for cycle in find_violated_cycles(nodes, zero_edges):
                    candidate.cbLazy(gp.quicksum(t[edge] for edge in cycle) >= 1)

        run_optimize(optimize_fn, model, callback)
        solved = has_assignment(model)
        status = int(model.Status)
        normalized = normalize_gurobi_status(status, solved)
        runtime = float(model.Runtime)
        if not solved:
            return None, None, status, normalized, runtime
        flags = {edge: t[edge].X > 0.5 for edge in edges}
        return flags, sum(flags.values()), status, normalized, runtime

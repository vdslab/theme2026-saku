"""Optimality certificates for the two-step layering benchmark traces."""

from gurobipy import GRB


def _is_optimal_fas_call(entry: dict) -> bool:
    objective = entry.get("objective")
    bound = entry.get("bound")
    return entry.get("status") == GRB.OPTIMAL or (
        entry.get("sol_count", 0) > 0
        and objective is not None
        and bound is not None
        and bound > round(objective) - 1 + 1e-6
    )


def _is_certified_probe(entry: dict, torus_count: int) -> bool:
    status = entry.get("status")
    objective = entry.get("objective")
    bound = entry.get("bound")
    return (
        status in (GRB.OPTIMAL, GRB.INFEASIBLE, GRB.CUTOFF)
        or (
            entry.get("sol_count", 0) > 0
            and objective is not None
            and round(objective) <= torus_count
        )
        or (bound is not None and bound > torus_count + 1e-6)
    )


def check_layering_certificates(
    trace: list[dict], layer_count: int | None, torus_count: int | None
) -> tuple[bool, bool, bool]:
    """Return certificates for f(n), the layer count, and the balance model."""
    if layer_count is None or torus_count is None:
        return False, False, False

    fas_calls = [e for e in trace if e.get("model") == "Torus_MinFAS_LazyCut"]
    search_calls = [e for e in trace if e.get("model") == "Torus_Minimize_Torus_Edges"]
    balance_calls = [e for e in trace if e.get("model") == "Torus_Balance_Diff"]

    first_ok = search_all_ok = False
    if fas_calls:
        first_ok = (
            all(_is_optimal_fas_call(c) for c in fas_calls)
            and sum(round(c["objective"]) for c in fas_calls) == torus_count
        )
        search_all_ok = first_ok and all(
            _is_certified_probe(c, torus_count) for c in search_calls
        )
    elif torus_count == 0:
        # For a DAG, f(n) = 0 is trivial and every fixed-layer solve is a probe.
        first_ok = True
        search_all_ok = all(_is_certified_probe(c, torus_count) for c in search_calls)
    elif search_calls:
        first, *remaining = search_calls
        first_ok = first.get("status") == GRB.OPTIMAL or (
            first.get("objective") == torus_count
            and first.get("bound") is not None
            and first["bound"] > torus_count - 1 + 1e-6
        )
        # An incumbent at the target or a bound above it certifies the
        # corresponding binary-search decision, even at the time limit.
        search_all_ok = first_ok and all(
            _is_certified_probe(c, torus_count) for c in remaining
        )

    step2_ok = False
    if balance_calls:
        last = balance_calls[-1]
        step2_ok = last.get("status") == GRB.OPTIMAL or (
            last.get("objective") is not None
            and last.get("bound") is not None
            and last["bound"] > round(last["objective"]) - 1 + 1e-6
        )
    return first_ok, search_all_ok, step2_ok

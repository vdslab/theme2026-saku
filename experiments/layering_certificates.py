"""Optimality certificates for the two-step layering benchmark traces."""

from gurobipy import GRB


def check_layering_certificates(
    trace: list[dict], layer_count: int | None, torus_count: int | None
) -> tuple[bool, bool, bool]:
    """Return certificates for f(n), the layer count, and the balance model."""
    if layer_count is None or torus_count is None:
        return False, False, False

    search_calls = [e for e in trace if e.get("model") == "Torus_Minimize_Torus_Edges"]
    balance_calls = [e for e in trace if e.get("model") == "Torus_Balance_Diff"]

    first_ok = search_all_ok = False
    if search_calls:
        first, *remaining = search_calls
        first_ok = first.get("status") == GRB.OPTIMAL or (
            first.get("objective") == torus_count
            and first.get("bound") is not None
            and first["bound"] > torus_count - 1 + 1e-6
        )
        # An incumbent at the target or a bound above it certifies the
        # corresponding binary-search decision, even at the time limit.
        search_all_ok = first_ok and all(
            c.get("status") in (GRB.OPTIMAL, GRB.INFEASIBLE)
            or (
                c.get("sol_count", 0) > 0
                and c.get("objective") is not None
                and round(c["objective"]) <= torus_count
            )
            or (c.get("bound") is not None and c["bound"] > torus_count + 1e-6)
            for c in remaining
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

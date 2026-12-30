"""ソルバー固有の終了ステータスを共通の SolverStatus に正規化する。"""

from ...models import SolverStatus

# Gurobi GRB.Status 定数（gurobipy 未導入環境でも import できるよう数値で保持）
_GRB_OPTIMAL = 2
_GRB_INFEASIBLE = 3
_GRB_CUTOFF = 6
_GRB_TIME_LIMIT = 9
_GRB_SUBOPTIMAL = 13
_GRB_USER_OBJ_LIMIT = 15

# OR-Tools CpSolverStatus 定数
_CPSAT_UNKNOWN = 0
_CPSAT_MODEL_INVALID = 1
_CPSAT_FEASIBLE = 2
_CPSAT_INFEASIBLE = 3
_CPSAT_OPTIMAL = 4


def normalize_gurobi_status(status: int, has_solution: bool) -> SolverStatus:
    """Gurobi のモデルステータスを共通ステータスへ変換する。"""
    if status == _GRB_OPTIMAL and has_solution:
        return "OPTIMAL"
    if status in (_GRB_INFEASIBLE, _GRB_CUTOFF):
        return "INFEASIBLE"
    if (
        status in (_GRB_TIME_LIMIT, _GRB_SUBOPTIMAL, _GRB_USER_OBJ_LIMIT)
        and has_solution
    ):
        return "FEASIBLE"
    return "UNKNOWN"


def normalize_cpsat_status(status: int) -> SolverStatus:
    """OR-Tools CP-SAT のステータスを共通ステータスへ変換する。"""
    if status == _CPSAT_OPTIMAL:
        return "OPTIMAL"
    if status == _CPSAT_FEASIBLE:
        return "FEASIBLE"
    if status == _CPSAT_INFEASIBLE:
        return "INFEASIBLE"
    if status in (_CPSAT_UNKNOWN, _CPSAT_MODEL_INVALID):
        return "UNKNOWN"
    return "UNKNOWN"

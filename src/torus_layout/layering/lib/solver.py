"""既存のGurobi環境設定。環境生成は求解時のみ行う。"""

import os
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import cast
import gurobipy as gp
from dotenv import load_dotenv

_local_license: ContextVar[bool] = ContextVar(
    "torus_layout_local_license", default=False
)


def optimize(model: gp.Model) -> None:
    try:
        model.optimize()
    except gp.GurobiError as error:
        if error.errno != gp.GRB.Error.SIZE_LIMIT_EXCEEDED:
            raise
        alternative = (
            " 層調整では線形分配 (--balance-method diff) も選択できます。"
            if model.ModelName.startswith("Torus_Balance_")
            else ""
        )
        raise gp.GurobiError(
            error.errno,
            f"Gurobiのライセンス上限を超えました "
            f"(model={model.ModelName}, variables={model.NumVars}, constraints={model.NumConstrs})."
            f"{alternative}",
        ) from error


@contextmanager
def use_local_license(enabled: bool = True) -> Generator[None, None, None]:
    """Explicit, scoped local-license selection; never a silent WLS fallback."""
    token = _local_license.set(enabled)
    try:
        yield
    finally:
        _local_license.reset(token)


def create_gurobi_env(verbose: bool = False) -> gp.Env:
    if _local_license.get():
        return gp.Env(params={"OutputFlag": int(verbose)})
    load_dotenv()
    return gp.Env(
        params={
            "OutputFlag": 1 if verbose else 0,
            "WLSACCESSID": cast(str, os.getenv("GRB_WLSACCESSID")),
            "WLSSECRET": cast(str, os.getenv("GRB_WLSSECRET")),
            # Required by the existing .env contract. cast leaves the original
            # int(None) failure unchanged if configuration is missing.
            "LICENSEID": int(cast(str, os.getenv("GRB_LICENSEID"))),
        }
    )

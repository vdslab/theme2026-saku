"""既存のGurobi環境設定。環境生成は求解時のみ行う。"""

import os
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from contextvars import ContextVar
from typing import Any, cast

import gurobipy as gp
from dotenv import load_dotenv

_local_license: ContextVar[bool] = ContextVar(
    "torus_layout_local_license", default=False
)
_shared_env: ContextVar[tuple[object, bool, list[bool], gp.Env] | None] = ContextVar(
    "torus_layout_shared_env", default=None
)


def optimize(
    model: gp.Model, callback: Callable[[gp.Model, int], None] | None = None
) -> None:
    try:
        if callback is None:
            model.optimize()
        else:
            model.optimize(callback)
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


class _CallbackModelProxy:
    """Keep one-argument optimize hooks compatible with lazy constraints."""

    _model: gp.Model
    _callback: Callable[[gp.Model, int], None]

    def __init__(
        self, model: gp.Model, callback: Callable[[gp.Model, int], None]
    ) -> None:
        object.__setattr__(self, "_model", model)
        object.__setattr__(self, "_callback", callback)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._model, name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self._model, name, value)

    def optimize(self, callback: Any = None, *args: Any, **kwargs: Any) -> Any:
        if callback is None:
            return self._model.optimize(self._callback, *args, **kwargs)

        def combined(model: gp.Model, where: int) -> None:
            self._callback(model, where)
            callback(model, where)

        return self._model.optimize(combined, *args, **kwargs)


def run_optimize(
    optimize_fn: Any,
    model: gp.Model,
    callback: Callable[[gp.Model, int], None] | None = None,
) -> None:
    if callback is None:
        optimize_fn(model)
    elif optimize_fn is optimize:
        optimize(model, callback=callback)
    else:
        optimize_fn(_CallbackModelProxy(model, callback))


@contextmanager
def shared_gurobi_env(
    env_factory: Callable[[], gp.Env] | None = None,
) -> Generator[gp.Env]:
    factory = create_gurobi_env if env_factory is None else env_factory
    local_mode = _local_license.get()
    current = _shared_env.get()
    if (
        current is not None
        and current[0] is factory
        and current[1] == local_mode
        and current[2][0]
    ):
        yield current[3]
        return
    with factory() as env:
        alive = [True]
        token = _shared_env.set((factory, local_mode, alive, env))
        try:
            yield env
        finally:
            alive[0] = False
            _shared_env.reset(token)


def acquire_gurobi_env(
    env_factory: Callable[[], gp.Env],
) -> AbstractContextManager[gp.Env]:
    current = _shared_env.get()
    if (
        current is not None
        and current[0] is env_factory
        and current[1] == _local_license.get()
        and current[2][0]
    ):
        return nullcontext(current[3])
    return env_factory()


@contextmanager
def use_local_license(enabled: bool = True) -> Generator[None]:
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

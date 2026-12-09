"""Shared utilities for sequential paper supplement experiments."""

from __future__ import annotations

from contextlib import contextmanager
import csv
from pathlib import Path
import resource
import signal
import sys
from time import sleep

from gurobipy import GurobiError


class CaseTimeout(Exception):
    """Raised when a single sequential case exceeds its wall-clock budget."""


@contextmanager
def time_limit(seconds: float):
    """Raise CaseTimeout after `seconds` using SIGALRM."""

    def _handle(*_):
        raise CaseTimeout()

    previous = signal.signal(signal.SIGALRM, _handle)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def peak_rss_mib() -> float:
    """Return process peak RSS in MiB."""
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss / (1024**2 if sys.platform == "darwin" else 1024)


def optimize_with_retry(
    model,
    *,
    solve_seconds: float,
    max_retries: int = 3,
    backoff: tuple[float, ...] = (2.0, 5.0, 10.0),
) -> None:
    """Configure deterministic 1-thread Gurobi params and retry transient WLS errors."""
    model.Params.TimeLimit = solve_seconds
    model.Params.Threads = 1
    model.Params.Seed = 0
    model.Params.MIPGap = 0
    for attempt in range(max_retries + 1):
        try:
            model.optimize()
            return
        except GurobiError as exc:
            message = str(exc)
            transient = any(
                token in message
                for token in (
                    "Could not resolve host",
                    "Failed to connect",
                    "SSL",
                    "Timeout was reached",
                    "token.gurobi.com",
                )
            )
            if not transient or attempt >= max_retries:
                raise
            delay = backoff[min(attempt, len(backoff) - 1)]
            sleep(delay)


def write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    """Write rows to UTF-8 CSV with LF line endings."""
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(
            stream, fieldnames=fieldnames, extrasaction="ignore", lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)

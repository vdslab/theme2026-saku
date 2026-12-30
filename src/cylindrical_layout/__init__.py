"""Bachmaier et al. (2008/2011/2012) cyclic (cylindrical) layered graph drawing."""

from typing import TYPE_CHECKING

from .coordinate_assignment import assign_coordinates
from .crossing_reduction import (
    CROSSING_METHODS,
    count_crossings,
    reduce_crossings,
)
from .layer_assignment import (
    LAYERING_METHODS,
    assign_layers,
    cyclic_span,
    default_layers_and_capacity,
    total_cyclic_span,
)
from .models import (
    CyclicLevelingResult,
    CyclicOrderingResult,
    CylindricalCoordinates,
    CylindricalPipelineResult,
    DummyNode,
    ProperCyclicGraph,
)
from .pipeline import run_pipeline
from .subdivision import insert_dummy_nodes

if TYPE_CHECKING:
    from .drawing import create_cylindrical_figure, draw_cylindrical_graph

__all__ = [
    "CROSSING_METHODS",
    "LAYERING_METHODS",
    "CyclicLevelingResult",
    "CyclicOrderingResult",
    "CylindricalCoordinates",
    "CylindricalPipelineResult",
    "DummyNode",
    "ProperCyclicGraph",
    "assign_coordinates",
    "assign_layers",
    "count_crossings",
    "create_cylindrical_figure",
    "cyclic_span",
    "default_layers_and_capacity",
    "draw_cylindrical_graph",
    "insert_dummy_nodes",
    "reduce_crossings",
    "run_pipeline",
    "total_cyclic_span",
]


def __getattr__(name: str):
    if name in ("create_cylindrical_figure", "draw_cylindrical_graph"):
        from . import drawing

        return getattr(drawing, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

from typing import BinaryIO
from os import PathLike
from .axes import Axes
from .transforms import Transform, Bbox

class FigureManager:
    def set_window_title(self, title: str) -> None: ...

class Canvas:
    manager: FigureManager | None
    def draw(self) -> None: ...

class Figure:
    axes: list[Axes]
    canvas: Canvas
    dpi_scale_trans: Transform
    dpi: float
    def add_axes(self, rect: tuple[float, float, float, float]) -> Axes: ...
    def get_figwidth(self) -> float: ...
    def get_figheight(self) -> float: ...
    def set_size_inches(self, width: float, height: float) -> None: ...
    def set_layout_engine(self, layout: str | None = ...) -> None: ...
    def savefig(
        self,
        fname: str | PathLike[str] | BinaryIO,
        *,
        format: str | None = ...,
        dpi: float = ...,
        bbox_inches: str | Bbox = ...,
        pad_inches: float = ...,
        facecolor: str = ...,
    ) -> None: ...

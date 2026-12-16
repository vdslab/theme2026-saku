"""描画の型付き公開API（matplotlib 依存モジュールは遅延ロード）。"""

from typing import TYPE_CHECKING, Any

from .models import DrawingOptions as DrawingOptions

if TYPE_CHECKING:
    from .figure import create_figure as create_figure
    from .output import (
        create_context_image as create_context_image,
        draw_layout as draw_layout,
        output_figure as output_figure,
    )

__all__ = [
    "DrawingOptions",
    "create_figure",
    "create_context_image",
    "draw_layout",
    "output_figure",
]


def __getattr__(name: str) -> Any:
    if name == "create_figure":
        from .figure import create_figure

        return create_figure
    if name in ("create_context_image", "draw_layout", "output_figure"):
        from . import output

        return getattr(output, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

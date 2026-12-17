"""辺の配色・線種・凡例。通常辺・トーラス通過辺とも同一の黒実線で描画する。"""

from typing import Final, TypedDict


class EdgeStyle(TypedDict):
    color: str
    linestyle: str | tuple[float, tuple[float, ...]]
    label: str


EDGE_COLOR: Final[str] = "#333333"
EDGE_LINESTYLE: Final[str] = "-"

DEFAULT_EDGE_STYLE: EdgeStyle = {
    "color": EDGE_COLOR,
    "linestyle": EDGE_LINESTYLE,
    "label": "Edge",
}

EDGE_STYLES: dict[str, EdgeStyle] = {
    "normal": {"color": EDGE_COLOR, "linestyle": EDGE_LINESTYLE, "label": "Edge"},
    "horizontal_wrap": {
        "color": EDGE_COLOR,
        "linestyle": EDGE_LINESTYLE,
        "label": "Edge",
    },
    "positive_wrap": {
        "color": EDGE_COLOR,
        "linestyle": EDGE_LINESTYLE,
        "label": "Edge",
    },
    "negative_wrap": {
        "color": EDGE_COLOR,
        "linestyle": EDGE_LINESTYLE,
        "label": "Edge",
    },
    "horizontal_positive_wrap": {
        "color": EDGE_COLOR,
        "linestyle": EDGE_LINESTYLE,
        "label": "Edge",
    },
    "horizontal_negative_wrap": {
        "color": EDGE_COLOR,
        "linestyle": EDGE_LINESTYLE,
        "label": "Edge",
    },
}

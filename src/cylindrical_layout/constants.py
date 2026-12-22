"""循環階層（円筒）描画のCLI・階層割当・交差削減・座標・描画の既定値。"""

import math
from typing import Final

# CLIの入力設定。
DEFAULT_SIZE: Final = 10
DEFAULT_SEED: Final = None
DEFAULT_NEIGHBOR_COUNT: Final = 4
DEFAULT_REWIRING_PROBABILITY: Final = 0.1
DEFAULT_EDGE_PROBABILITY: Final = 0.3

# 循環階層割当（Bachmaier et al., 2008）。
DEFAULT_LAYER_METHOD: Final = "se-mst"
DEFAULT_MAX_STARTS: Final = 30
DEFAULT_SE_MAX_ITERATIONS: Final = 100

# 交差削減（Bachmaier et al., 2011）。
DEFAULT_CROSSING_METHOD: Final = "global-sifting"
DEFAULT_ROUNDS: Final = 5

# 座標割当（Bachmaier et al., 2012）。
MIN_NODE_GAP: Final = 1.0
LAYER_GAP: Final = 1.0
COORDINATE_TOL: Final = 1e-9

# 描画（左→右の2D展開図）。
DEFAULT_SHOW_DRAWING: Final = True
DEFAULT_DRAW_DUMMY_NODES: Final = False
DEFAULT_TILE_SURROUNDINGS: Final = False
DPI: Final = 180
NODE_SIZE: Final = math.pi * (0.42 * 72.0 / 2.0) ** 2
DUMMY_NODE_SIZE: Final = 24.0
NODE_COLOR: Final = "#e8f1fa"
NODE_EDGE_COLOR: Final = "#2b5c8f"
NODE_EDGE_WIDTH: Final = 1.0
FONT_SIZE: Final = 10.0
EDGE_COLOR: Final = "#333333"
EDGE_LINESTYLE: Final = "-"
EDGE_WIDTH: Final = 1.0
ARROW_SCALE: Final = 11.0
GUIDE_COLOR: Final = "#d0d7de"
GUIDE_WIDTH: Final = 0.8
GUIDE_LINESTYLE: Final = (0, (3, 3))
SEAM_COLOR: Final = "#8c959f"
SEAM_WIDTH: Final = 1.2
SEAM_LINESTYLE: Final = (0, (4, 3))
SURROUNDING_ALPHA: Final = 0.32
DRAWING_MARGIN_X: Final = 0.45
DRAWING_MARGIN_Y: Final = 0.65
FIGURE_MAX_WIDTH: Final = 14.0
FIGURE_MAX_HEIGHT: Final = 9.0

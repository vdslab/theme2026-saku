"""放射型方式のCLI・交差削減・座標・描画の既定値。"""

import math
from typing import Final

# CLIの入力設定。generatorの関数既定値とは独立。
DEFAULT_SIZE: Final = 10
DEFAULT_SEED: Final = None
DEFAULT_DAG_EDGE_PROBABILITY: Final = 0.3
DEFAULT_ROUNDS: Final = 10
DEFAULT_INNER_RADIUS: Final = 1.8
DEFAULT_LAYER_GAP: Final = 1.0
DEFAULT_START_ANGLE: Final = 0.0

# 描画。
DEFAULT_SHOW_DRAWING: Final = True
DPI: Final = 180
LAYER_STEP_IN: Final = 1.05
NODE_SIZE: Final = math.pi * (0.42 * 72.0 / 2.0) ** 2
NODE_COLOR: Final = "#e8f1fa"
NODE_EDGE_COLOR: Final = "#2b5c8f"
NODE_EDGE_WIDTH: Final = 1.0
FONT_SIZE: Final = 10
EDGE_COLOR: Final = "#333333"
REVERSED_EDGE_COLOR: Final = "#d62728"
EDGE_LINESTYLE: Final = "-"
REVERSED_EDGE_LINESTYLE: Final = "--"
EDGE_WIDTH: Final = 1.0
ARROW_SCALE: Final = 11
ARROW_SHRINK: Final = 0.42 * 72.0 / 2.0 + 0.8
RING_COLOR: Final = "#c7c7c7"
RING_WIDTH: Final = 0.8
RING_LINESTYLE: Final = (0, (2, 3))
FIGURE_MIN_SIDE: Final = 6.0
FIGURE_MAX_SIDE: Final = 12.0
FIGURE_RADIUS_SCALE: Final = 1.5
DRAWING_MARGIN: Final = 0.75
CURVE_SAMPLES_PER_TURN: Final = 24

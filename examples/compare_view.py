"""QtCompareView: check that a normalization removes stripes from an ion image without losing the anatomy.

The image is acquired row by row and the sensitivity of the instrument changes between rows, which gives horizontal
stripes. An ion of the matrix, which covers the sample evenly, shows the same stripes, so dividing each row by the
median of that ion removes them. Drag the line, press 1-5 for the other views, or hold Space to see the normalized
image alone.
"""

import numpy as np
from qtextra.config import THEMES
from qtpy.QtWidgets import QApplication

from qtextraplot.widgets import QtCompareView

COLORS = ["#0b0724", "#3b0f70", "#8c2981", "#de4968", "#fe9f6d", "#fcfdbf"]


def make_colormap(colors: list[str], size: int = 256) -> np.ndarray:
    """Interpolate between hex colors."""
    stops = np.array([[int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)] for color in colors])
    steps, positions = np.linspace(0, 1, size), np.linspace(0, 1, len(colors))
    return np.stack([np.interp(steps, positions, stops[:, channel]) for channel in range(3)], axis=1)


def make_tissue(height: int = 240, width: int = 360) -> np.ndarray:
    """Return a smooth tissue section with a few regions; pixels outside of the tissue are NaN."""
    y, x = np.mgrid[-1 : 1 : height * 1j, -1.5 : 1.5 : width * 1j]

    def blob(x0: float, y0: float, rx: float, ry: float) -> np.ndarray:
        return 1 / (1 + np.exp(12 * (np.hypot((x - x0) / rx, (y - y0) / ry) - 1)))

    tissue = 0.35 + 0.45 * blob(-0.55, 0.05, 0.45, 0.5) + 0.3 * blob(0.6, -0.25, 0.4, 0.3)
    tissue += 0.5 * blob(0.55, 0.4, 0.25, 0.2) - 0.25 * blob(0.0, 0.0, 0.12, 0.6)
    outline = np.hypot(x / 1.36, y / 0.9) + 0.04 * np.sin(5 * np.arctan2(y, x))
    return np.where(outline < 1, tissue, np.nan)


rng = np.random.default_rng(seed=7)
truth = make_tissue()
sensitivity = np.exp(rng.normal(0, 0.28, size=(len(truth), 1)))
sensitivity = np.repeat(sensitivity[::4], 4, axis=0)
raw = 1000 * truth * sensitivity * rng.gamma(40, 1 / 40, size=truth.shape)
matrix_ion = 400 * sensitivity * rng.gamma(20, 1 / 20, size=truth.shape)

row_signal = np.median(matrix_ion, axis=1, keepdims=True)
normalized = raw / row_signal * np.median(row_signal)

app = QApplication([])

view = QtCompareView(colormap=make_colormap(COLORS), contrast_limits=(0, float(np.nanpercentile(raw, 99.5))))
view.set_images(raw, normalized, left_name="Raw", right_name="Normalized")
view.setWindowTitle("Row normalization")
view.resize(860, 600)
THEMES.apply(view)
view.show()

app.exec()

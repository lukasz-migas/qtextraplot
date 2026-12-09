"""Example showing how to use the pyqtgraph backend."""

from __future__ import annotations

import sys

import numpy as np
from qtextra.config import THEMES
from qtpy.QtCore import QRectF
from qtpy.QtWidgets import QApplication

from qtextraplot.pyqtgraph import LegendEntry, ViewPyQtGraphCanvas


def main() -> int:
    """Run the example application."""
    app = QApplication.instance() or QApplication(sys.argv)

    view = ViewPyQtGraphCanvas(
        None,
        title="Oscillation and sampled points",
        x_label="Time (s)",
        y_label="Amplitude",
        show_toolbar=True,
    )

    x = np.linspace(0.0, 10.0, 300)
    signal_color = "#2563a6"
    reference_color = "#956025"
    sample_color = "#8a356f"
    view.plot(x, np.sin(x), gid="signal", color=signal_color, width=2)
    view.plot(x, 0.5 * np.cos(2 * x), gid="reference", color=reference_color, width=1.5)
    view.scatter(x[::12], np.sin(x[::12]), gid="samples", color=sample_color, size=6)

    grid = np.linspace(-3.0, 3.0, 256)
    xx, yy = np.meshgrid(grid, grid)
    image = np.cos(xx) * np.sin(yy) * np.exp(-0.15 * (xx**2 + yy**2))
    view.imshow(image, gid="heatmap", opacity=0.12, rect=QRectF(0, -1.3, 10, 2.6), aspect="auto")

    view.add_vline(3.0, gid="cursor", color="#64748b")
    view.add_hline(0.0, color="#64748b")
    view.figure.set_legend(
        [
            LegendEntry("Signal", signal_color),
            LegendEntry("Reference", reference_color),
            LegendEntry("Samples", sample_color),
        ],
    )

    view.widget.resize(900, 560)
    view.widget.show()
    THEMES.apply(view.widget)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

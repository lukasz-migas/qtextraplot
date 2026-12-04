# qtextraplot

[![License](https://img.shields.io/pypi/l/qtextraplot.svg?color=green)](https://github.com/lukasz-migas/qtextraplot/raw/main/LICENSE)
[![PyPI](https://img.shields.io/pypi/v/qtextraplot.svg?color=green)](https://pypi.org/project/qtextraplot)
[![Python Version](https://img.shields.io/pypi/pyversions/qtextraplot.svg?color=green)](https://python.org)
[![Test](https://github.com/lukasz-migas/qtextraplot/actions/workflows/test_and_deploy.yml/badge.svg?branch=main)](https://github.com/lukasz-migas/qtextraplot/actions/workflows/test_and_deploy.yml)

Plotting widgets for Qt apps, built on top of [`qtextra`](https://github.com/lukasz-migas/qtextra).
Wraps several plotting backends behind a consistent view API so they can be
embedded in PyQt6/PySide6 applications.

## Backends

| Module                    | Backend      | Views                                                                                 | Extra       |
| ------------------------- | ------------ | ------------------------------------------------------------------------------------- | ----------- |
| `qtextraplot.napari`      | napari       | `NapariImageView`                                                                     | `2d`        |
| `qtextraplot.napari_plot` | napari-plot  | `NapariLineView`                                                                      | `1d`        |
| `qtextraplot.mpl`         | matplotlib   | `ViewMplLine`                                                                         | `mpl`       |
| `qtextraplot.vispy`       | vispy        | `ViewVispyLine`, `ViewVispyScatter`                                                   | `1d`        |
| `qtextraplot.pyqtgraph`   | pyqtgraph    | `ViewPyQtGraphCanvas`, `ViewPyQtGraphLine`, `ViewPyQtGraphScatter`, `ViewPyQtGraphImage` | `pyqtgraph` |

The napari views also come with extra overlays (colorbar, crosshair, legend).

## Installation

```bash
pip install "qtextraplot[pyqt6,mpl]"   # pick the backends you need
pip install "qtextraplot[all]"         # napari, napari-plot, pyqtgraph and PyQt6
```

## Quick start

```python
import numpy as np
from qtpy.QtWidgets import QApplication

from qtextraplot.mpl import ViewMplLine

app = QApplication([])
view = ViewMplLine(None, title="Example", x_label="x", y_label="y")

x = np.linspace(0, 10, 400)
view.plot(x, np.sin(x), color="k")
view.add_line(x, 0.5 * np.cos(x), gid="secondary", color="tab:red")
view.add_vline(2.5, gid="cursor")

view.widget.show()
app.exec()
```

More examples for each backend are in [`examples/`](examples).

## Development

```bash
git clone https://github.com/lukasz-migas/qtextraplot.git
cd qtextraplot
uv sync --group dev --extra all
just test   # or: uv run pytest
```

Contributions are welcome.

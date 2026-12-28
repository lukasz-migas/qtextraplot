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

## Widgets

`qtextraplot.widgets` has widgets that need no plotting backend.

- [QtCompareView](docs/widgets/compare_view.md): compare two images with a divider and other views.
- [QtLegend](docs/widgets/legend.md): an interactive legend to show, hide and highlight classes.
- [QtStatCards](docs/widgets/stat_cards.md): a row of cards with key numbers.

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

### PyQtGraph controls

Pass `show_toolbar=True` to any PyQtGraph view to add fit, pan, box zoom, grid,
crosshair, live pointer coordinates, and image export. Embed `view.widget`
and use `view.figure` to access the underlying `PyQtGraphCanvas`.
The toolbar is optional for compact embeds. Run the [plot gallery](examples/pyqtgraph_view.py) with
`uv run --extra pyqtgraph --extra pyqt6 python examples/pyqtgraph_view.py` to try
the plot types and interactive styling controls with synthetic data.

### Mixing plot types

`ViewPyQtGraphCanvas` can combine lines, scatter, images, bars, histograms,
steps, filled bands, and error bars in one set of axes. Give each series a
`gid` to update or remove it independently.

```python
from qtpy.QtWidgets import QApplication

from qtextraplot.pyqtgraph import ViewPyQtGraphCanvas

app = QApplication([])
view = ViewPyQtGraphCanvas(title="Replicate measurements", show_toolbar=True)
view.set_labels(x_label="Time (s)", y_label="Intensity")

x = [0, 1, 2, 3]
y = [1.2, 2.4, 2.0, 3.1]
view.plot(x, y, gid="signal", color="#2563a6", style="dashed", width=2)
view.fill_between(x, [0.9, 2.0, 1.8, 2.8], [1.5, 2.8, 2.2, 3.4], color="#2563a6")
view.errorbar(x, y, yerr=[0.3, 0.4, 0.2, 0.3], cap_width=0.1)
view.update_item("signal", style="solid")
view.widget.show()
app.exec()
```

| Method | Options |
| --- | --- |
| `plot(y)` or `plot(x, y)` | Line color, width, style, opacity, and stacking order |
| `scatter(x, y)` | Per-point colors and sizes, marker shape, edge color, and opacity |
| `imshow(image)` | Colormap name or object, levels, display rectangle, opacity, and aspect |
| `bar(x, height)` | Width, baseline, fill and edge colors, and opacity |
| `hist(values)` | Bin count, strategy, or edges, plus weights, density, and bar styling |
| `step(x, y)` | Before, after, or explicit bin-edge steps, plus line styling |
| `fill_between(x, y1, y2)` | Scalar or array boundaries, fill and edge colors, and opacity |
| `errorbar(x, y)` | Symmetric or asymmetric x and y errors, cap width, and line styling |

Plot methods and `update_item(gid, ...)` return the native PyQtGraph item.
Use `get_item(gid)` to retrieve the current item and `remove_gid(gid)` to
remove it. Updates can replace the graphics item. They keep its visibility
and manually set axis ranges. Axes set to auto-range keep following the data.
`reset()` rebuilds the registered items from their most recent plotting options.
Plot and update keywords are typed for editor autocomplete.

Pass `label="Signal"` to show a live legend entry for a series. Click its swatch
to toggle the series, or call `set_item_visible(gid, visible)` from your own controls.
Update the label and style through `update_item` and the legend will follow.

Use `imshow(image, colorbar=True, colorbar_label="Intensity")` for scalar images.
The canvas displays one colorbar at a time, following the selected image's
colormap and levels. Pass `colorbar=False` in an update to hide it.

## Development

```bash
git clone https://github.com/lukasz-migas/qtextraplot.git
cd qtextraplot
uv sync --group dev --extra all
just test   # or: uv run pytest
```

Contributions are welcome.

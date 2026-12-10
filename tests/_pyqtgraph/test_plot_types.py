"""Tests for the mixed PyQtGraph plotting interface."""

from __future__ import annotations

from typing import get_args, get_type_hints

import numpy as np
import pytest
from pytestqt.qtbot import QtBot
from qtpy.QtCore import Qt

pg = pytest.importorskip("pyqtgraph")

from qtextraplot.pyqtgraph import ViewPyQtGraphCanvas  # noqa: E402


def test_plot_types_share_the_canvas(qtbot: QtBot) -> None:
    view = ViewPyQtGraphCanvas()
    qtbot.addWidget(view.widget)
    view.widget.resize(600, 400)
    view.widget.show()

    bars = view.bar([0, 2], [2, -3], width=[0.6, 1], bottom=1, color="blue", opacity=0.5)
    hist = view.hist([0, 0.5, 1, 2], bins=[0, 1, 3], weights=[1, 2, 3, 4], gid="counts")
    stairs = view.step([1, 2, 4], [2, 3], where="edges")
    band = view.fill_between([0, 1, 2], [1, 2, 1], 0, color="blue")
    errors = view.errorbar([0, 1], [1, 2], xerr=0.25, yerr=[[0.1, 0.5], [0.2, 0.6]], cap_width=0.1)

    assert isinstance(bars, pg.BarGraphItem)
    assert bars.dataBounds(1) == (-2, 3)
    assert bars.opacity() == pytest.approx(0.5)
    assert hist.opts["height"].tolist() == [3, 7]
    assert hist.opts["width"].tolist() == [1, 2]
    assert hist.dataBounds(0) == (0, 3)
    assert stairs.getPath().boundingRect().right() == 4
    assert band.path().boundingRect().height() == 2
    assert errors.boundingRect().left() == pytest.approx(-0.25)
    assert errors.boundingRect().bottom() == pytest.approx(2.6)

    view.set_xylim(1, 3, -1, 4)
    assert not view.widget.grab().isNull()
    view.reset()
    for gid, item in (("bar", bars), ("counts", hist), ("step", stairs), ("band", band), ("errorbar", errors)):
        rebuilt = view.get_item(gid)
        assert isinstance(rebuilt, type(item))
        assert rebuilt.scene() is view.figure.scene()
        assert item.scene() is None


def test_updates_preserve_options_and_remove_replaced_items(qtbot: QtBot) -> None:
    view = ViewPyQtGraphCanvas()
    qtbot.addWidget(view.widget)

    line = view.plot([0, 1, 0], color="red", width=2, style="dashed", opacity=0.5)
    assert line.getData()[0].tolist() == [0, 1, 2]
    assert view.update([0, 1], [5, 6]) is line
    assert line.getData()[1].tolist() == [5, 6]
    assert line.opts["pen"].style() == Qt.PenStyle.DashLine
    assert line.opts["pen"].widthF() == 2
    assert line.opacity() == 0.5

    bars = view.bar([0, 1], [1, 2], gid="series")
    assert view.update_item("series", height=[2, 3]).dataBounds(1) == (0, 3)
    assert bars.scene() is None
    view.plot([1, 3], gid="series")
    assert isinstance(view.get_item("series"), pg.PlotDataItem)
    view.add_vline(2, gid="series")
    assert isinstance(view.get_item("series"), pg.InfiniteLine)
    view.remove_gid("series")
    view.remove_line("__base__")
    view.reset()
    assert view.get_item("series") is None
    assert view.get_item("__base__") is None


def test_scatter_and_image_customization(qtbot: QtBot) -> None:
    view = ViewPyQtGraphCanvas()
    qtbot.addWidget(view.widget)

    points = view.scatter(
        [0, 1],
        [1, 2],
        size=[5, 8],
        color=["red", "green"],
        edge_color="black",
        marker="^",
        opacity=0.5,
    )
    assert [point.size() for point in points.points()] == [5, 8]
    assert [point.brush().color().name() for point in points.points()] == ["#ff0000", "#008000"]
    assert points.points()[0].pen().color().name() == "#000000"
    assert points.opts["symbol"] == "t1"
    assert points.opacity() == 0.5

    image = view.imshow(np.arange(6).reshape(2, 3), cmap="viridis", levels=(0, 5), aspect="auto")
    assert image.width() == 3
    assert image.height() == 2
    assert image.getColorMap() == pg.colormap.get("viridis")
    assert tuple(image.getLevels()) == (0, 5)
    view.set_labels(x_label="Time", y_label="Amplitude")
    assert view.figure.x_axis.labelText == "Time"
    assert view.figure.y_axis.labelText == "Amplitude"


def test_invalid_plot_updates_leave_registered_items_in_place(qtbot: QtBot) -> None:
    view = ViewPyQtGraphCanvas()
    qtbot.addWidget(view.widget)
    errors = view.errorbar([0, 1], [1, 2], yerr=0.5)
    with pytest.raises(ValueError, match="Errors must be nonnegative"):
        view.update_item("errorbar", yerr=[0.5, -0.5])
    assert view.get_item("errorbar") is errors
    points = view.scatter([0, 1], [1, 2])
    with pytest.raises(ValueError, match="one size per point"):
        view.update_item("__scatter__", size=[5, 6, 7])
    assert view.get_item("__scatter__") is points
    assert points.getData()[1].tolist() == [1, 2]
    with pytest.raises(ValueError, match="one extra x edge"):
        view.step([0, 1], [0, 1], where="edges")
    assert view.get_item("step") is None


def test_updates_preserve_zoom_and_visibility(qtbot: QtBot) -> None:
    view = ViewPyQtGraphCanvas()
    qtbot.addWidget(view.widget)
    view.widget.resize(600, 400)
    view.widget.show()
    canvas = view.figure
    view.imshow(np.arange(36).reshape(6, 6), gid="image", aspect="auto")
    view.bar([0, 3, 5], [2, 4, 6], gid="bars")
    view.set_xylim(1, 4, 2, 5)
    limits = view.get_xy_limits()
    view.set_item_visible("bars", False)
    view.set_item_visible("image", False)

    image = view.update_item("image", cmap="magma", levels=(2, 30))
    bars = view.update_item("bars", height=[5, 6, 7])
    assert not image.isVisible()
    assert not bars.isVisible()
    assert view.get_xy_limits() == pytest.approx(limits)
    assert canvas.getViewBox().autoRangeEnabled() == [False, False]

    view.reset()
    assert not view.get_item("bars").isVisible()
    assert not view.get_item("image").isVisible()
    assert view.get_xy_limits() == pytest.approx(limits)

    view.set_item_visible("bars", True)
    canvas.getViewBox().enableAutoRange(y=True)
    view.update_item("bars", height=[10, 20, 30])
    qtbot.waitUntil(lambda: view.get_ylim()[1] >= 30)
    assert view.get_xlim() == pytest.approx(limits[:2])
    assert canvas.getViewBox().autoRangeEnabled() == [False, 1.0]


def test_series_legend_tracks_item_changes_and_clicks(qtbot: QtBot) -> None:
    view = ViewPyQtGraphCanvas()
    qtbot.addWidget(view.widget)
    view.widget.resize(700, 500)
    view.widget.show()
    canvas = view.figure
    view.bar([0, 1], [1, 2], gid="bars", label="Counts", color="blue")
    points = view.scatter([0, 1], [2, 3], label="Samples", color=["red", "green"], size=[6, 10])
    band = view.fill_between([0, 1], 0, [0.2, 0.4], label="Interval")
    view.set_legend_visible(True, offset=(10, 10))
    legend = canvas._legend
    assert [label.text for _, label in legend.items] == ["Counts", "Samples", "Interval"]
    assert legend.opts["offset"] == (10, 10)

    sample = legend.items[0][0]
    qtbot.waitUntil(lambda: canvas.viewport().rect().contains(canvas.mapFromScene(sample.sceneBoundingRect().center())))
    position = canvas.mapFromScene(sample.sceneBoundingRect().center())
    qtbot.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=position)
    assert not view.get_item("bars").isVisible()
    canvas.setFocus()
    sample.setFocus()
    qtbot.keyClick(canvas, Qt.Key.Key_Space)
    assert view.get_item("bars").isVisible()
    qtbot.keyClick(canvas, Qt.Key.Key_Space)
    assert not view.get_item("bars").isVisible()

    bars = view.update_item("bars", label="Weighted counts", color="orange")
    assert not bars.isVisible()
    assert [label.text for _, label in legend.items] == ["Weighted counts", "Samples", "Interval"]
    assert [sample.item for sample, _ in legend.items] == [bars, points, band]
    assert legend.items[0][0].item.opts["brush"].color().name() == "#ffa500"
    band.hide()
    assert not view.widget.grab().isNull()

    view.set_legend_visible(False)
    assert not legend.isVisible()
    view.reset()
    assert not legend.isVisible()
    assert legend.items[0][0].item is view.get_item("bars")
    assert not view.get_item("bars").isVisible()
    view.set_legend_visible(True)
    view.update_item("bars", label=None)
    view.remove_gid("__scatter__")
    assert [label.text for _, label in legend.items] == ["Interval"]


def test_colorbar_tracks_display_scale_and_item_lifecycle(qtbot: QtBot) -> None:
    view = ViewPyQtGraphCanvas()
    qtbot.addWidget(view.widget)
    view.widget.resize(700, 500)
    view.widget.show()
    canvas = view.figure

    data = np.arange(16).reshape(4, 4)
    image = view.imshow(data, gid="image", cmap="viridis", colorbar=True, colorbar_label="Intensity")
    colorbar = canvas._colorbar
    assert colorbar.scene() is canvas.scene()
    assert colorbar.getAxis("left").labelText == "Intensity"
    assert colorbar.colorMap() == image.getColorMap()
    assert colorbar.levels() == tuple(image.getLevels())

    view.update_item("image", cmap="cividis", levels=(1, 7))
    assert colorbar.colorMap() == pg.colormap.get("cividis")
    assert colorbar.levels() == (1, 7)
    image.setLevels((2, 8))
    image.setColorMap("magma")
    assert colorbar.colorMap() == image.getColorMap()
    assert colorbar.levels() == (2, 8)

    view.imshow(data * 3, gid="second", colorbar=True, levels=(3, 15))
    view.update_item("image", levels=(0, 9))
    assert colorbar.levels() == (3, 15)
    view.reset()
    assert canvas._colorbar is colorbar
    assert canvas._colorbar.levels() == (3, 15)
    view.remove_gid("second")
    assert canvas._colorbar is None
    assert colorbar.scene() is None

    view.update_item("image", colorbar=True)
    colorbar = canvas._colorbar
    view.bar([0, 1], [1, 2], gid="image")
    assert canvas._colorbar is None
    assert colorbar.scene() is None

    with pytest.raises(ValueError, match="two-dimensional intensity image"):
        view.imshow(np.zeros((4, 4, 3)), colorbar=True)


def test_plot_options_expose_typed_keywords() -> None:
    for method, parameter, keys in (
        (ViewPyQtGraphCanvas.plot, "kwargs", {"color", "width", "label"}),
        (ViewPyQtGraphCanvas.scatter, "kwargs", {"marker", "edge_color", "size"}),
        (ViewPyQtGraphCanvas.imshow, "kwargs", {"colorbar", "cmap", "levels"}),
        (ViewPyQtGraphCanvas.hist, "options", {"density", "weights"}),
        (ViewPyQtGraphCanvas.update_item, "changes", {"height", "levels", "style", "label"}),
    ):
        (options,) = get_args(get_type_hints(method)[parameter])
        assert keys <= options.__optional_keys__

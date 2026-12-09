"""Tests for the mixed PyQtGraph plotting interface."""

from __future__ import annotations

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

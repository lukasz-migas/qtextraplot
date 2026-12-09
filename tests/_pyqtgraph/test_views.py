"""Tests for pyqtgraph-backed views."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from pytestqt.qtbot import QtBot
from qtpy.QtCore import QEvent, QPoint, QPointF, Qt
from qtpy.QtGui import QImage
from qtpy.QtWidgets import QApplication, QFileDialog, QLabel, QToolBar, QWidget

from qtextraplot.config import CANVAS

pg = pytest.importorskip("pyqtgraph")

from qtextraplot._pyqtgraph import (  # noqa: E402
    LegendEntry,
    ViewPyQtGraphCanvas,
    ViewPyQtGraphImage,
    ViewPyQtGraphLine,
    ViewPyQtGraphScatter,
)


def test_line_view_supports_lines_and_annotations(qtbot):
    parent = QWidget()
    qtbot.addWidget(parent)
    view = ViewPyQtGraphLine(parent, x_label="x", y_label="y")
    qtbot.addWidget(view.widget)

    view.plot(np.arange(5), np.arange(5), color="r")
    view.add_line(np.arange(5), np.arange(5) * 2, gid="other", color="g")
    view.add_vline(2, gid="vref")
    view.add_hline(3)
    patch = view.show_patch(1, 1, 2, 3, obj_name="roi")
    view.update_patch("roi", x=2, width=4)

    assert "__base__" in view.figure._plot_items
    assert "other" in view.figure._plot_items
    assert "vref" in view.figure._annotation_items
    assert "ax_hline" in view.figure._annotation_items
    assert patch is view.figure.get_existing_patch("roi")
    assert view.figure.get_existing_patch("roi").item.rect().x() == 2
    assert view.figure.get_existing_patch("roi").item.rect().width() == 4


def test_scatter_view_updates_data(qtbot):
    parent = QWidget()
    qtbot.addWidget(parent)
    view = ViewPyQtGraphScatter(parent)
    qtbot.addWidget(view.widget)

    view.plot(np.arange(3), np.arange(3), color="y", size=7)
    view.update(np.arange(4), np.arange(4) + 1, size=9)

    item = view.figure._plot_items["__scatter__"]
    assert isinstance(item, pg.ScatterPlotItem)
    data = item.getData()
    assert len(data[0]) == 4


def test_image_view_supports_image_and_overlaid_annotation(qtbot):
    parent = QWidget()
    qtbot.addWidget(parent)
    view = ViewPyQtGraphImage(parent)
    qtbot.addWidget(view.widget)

    image = np.arange(16).reshape(4, 4)
    view.plot(image)
    view.add_vline(1.5, gid="cursor")
    view.update(image + 1)

    item = view.figure._plot_items["__image__"]
    assert isinstance(item, pg.ImageItem)
    assert item.image.shape == image.T.shape
    assert "cursor" in view.figure._annotation_items


def test_universal_canvas_supports_mixed_items_and_reset(qtbot):
    parent = QWidget()
    qtbot.addWidget(parent)
    view = ViewPyQtGraphCanvas(parent, x_label="x", y_label="y")
    qtbot.addWidget(view.widget)

    line_x = np.arange(5)
    line_y = line_x * 2
    image = np.arange(16).reshape(4, 4)

    view.plot(line_x, line_y, gid="signal", color="r")
    view.scatter(line_x, line_x + 1, gid="points", color="y", size=8)
    view.imshow(image, gid="image", opacity=0.5)
    view.add_vline(2, gid="cursor")
    view.add_hline(1, gid="baseline")

    assert {"signal", "points", "image"} <= set(view.figure._plot_items)
    assert {"cursor", "baseline"} <= set(view.figure._annotation_items)

    view.reset()

    assert {"signal", "points", "image"} <= set(view.figure._plot_items)
    assert {"cursor", "baseline"} <= set(view.figure._annotation_items)

    view.clear()

    assert not view.figure._plot_items
    assert not view.figure._annotation_items


def test_universal_canvas_reuses_items_and_supports_per_point_colors(qtbot):
    parent = QWidget()
    qtbot.addWidget(parent)
    view = ViewPyQtGraphCanvas(parent)
    qtbot.addWidget(view.widget)

    view.plot(np.arange(3), np.arange(3), gid="signal")
    line = view.figure._plot_items["signal"]
    view.plot(np.arange(4), np.arange(4), gid="signal")
    view.scatter(np.arange(3), np.arange(3), gid="points", color=["red", "green", "blue"])
    scatter = view.figure._plot_items["points"]
    view.scatter(np.arange(2), np.arange(2), gid="points", color=["cyan", "magenta"], marker="^")

    assert view.figure._plot_items["signal"] is line
    assert view.figure._plot_items["points"] is scatter
    assert scatter.opts["symbol"] == "t1"
    assert [point.brush().color().name() for point in scatter.points()] == ["#00ffff", "#ff00ff"]


def test_canvas_supports_legend_and_colored_vertical_lines(qtbot):
    parent = QWidget()
    qtbot.addWidget(parent)
    view = ViewPyQtGraphCanvas(parent)
    qtbot.addWidget(view.widget)

    view.figure.set_legend([LegendEntry("selected", "blue"), LegendEntry("user", "black", marker="^")])
    view.add_vlines([1.0, 2.0], gid="isotopes", color=["gray", "black"])

    assert view.figure._legend is not None
    assert len(view.figure._legend.items) == 2
    lines = view.figure._annotation_items["isotopes"]
    assert [line.pen.color().name() for line in lines] == ["#808080", "#000000"]


def test_canvas_emits_ctrl_selection_and_double_click(qtbot):
    parent = QWidget()
    qtbot.addWidget(parent)
    view = ViewPyQtGraphCanvas(parent)
    qtbot.addWidget(view.widget)
    view.widget.resize(400, 300)
    view.widget.show()
    view.plot(np.arange(10), np.arange(10))
    start, end = QPoint(100, 100), QPoint(200, 180)
    selections: list[tuple[float, float, float, float]] = []
    clicks: list[tuple[float, float]] = []
    states: list[bool] = []
    view.figure.evt_ctrl_released.connect(selections.append)
    view.figure.evt_ctrl_double_click.connect(clicks.append)
    view.figure.evt_ctrl_changed.connect(states.append)

    viewport = view.figure.viewport()
    qtbot.mousePress(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, pos=start)
    qtbot.mouseMove(viewport, end)
    qtbot.mouseRelease(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, pos=end)
    qtbot.mouseDClick(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, pos=end)

    assert states == [True, False]
    assert len(selections) == 1
    assert selections[0][0] < selections[0][1]
    assert selections[0][2] < selections[0][3]
    assert clicks == [pytest.approx(view.figure._map_to_data(end))]


def test_canvas_emits_range_changes_and_updates_theme(qtbot):
    parent = QWidget()
    qtbot.addWidget(parent)
    view = ViewPyQtGraphCanvas(parent)
    qtbot.addWidget(view.widget)
    ranges: list[tuple[float, float, float, float]] = []
    view.figure.evt_range_changed.connect(ranges.append)
    previous_theme = CANVAS.theme

    try:
        view.set_xlim(1.0, 2.0)
        CANVAS.theme = "dark"
        assert ranges
        assert view.figure.backgroundBrush().color().name() == "#000000"
    finally:
        CANVAS.theme = previous_theme


def test_toolbar_navigates_without_changing_bare_canvas_api(qtbot: QtBot) -> None:
    bare = ViewPyQtGraphCanvas(None)
    qtbot.addWidget(bare.widget)
    assert bare.widget is bare.figure

    view = ViewPyQtGraphCanvas(None, show_toolbar=True)
    qtbot.addWidget(view.widget)
    view.widget.resize(800, 480)
    view.widget.show()
    view.plot(np.arange(10), np.arange(10), color="blue")
    toolbar = view.widget.findChild(QToolBar)
    actions = {action.text(): action for action in toolbar.actions()}
    box_zoom = toolbar.widgetForAction(actions["Box zoom"])
    box_zoom.setFocus()
    qtbot.keyClick(box_zoom, Qt.Key.Key_Space)
    assert view.figure.getViewBox().getState()["mouseMode"] == pg.ViewBox.RectMode
    assert actions["Box zoom"].isChecked()
    assert not actions["Pan"].isChecked()

    actions["Pan"].trigger()
    assert view.figure.getViewBox().getState()["mouseMode"] == pg.ViewBox.PanMode
    actions["Grid"].trigger()
    assert not view.figure.x_axis.grid
    assert not view.figure.y_axis.grid
    actions["Grid"].trigger()
    assert view.figure.x_axis.grid
    assert view.figure.y_axis.grid

    view.set_xylim(3, 5, 3, 5)
    actions["Fit"].trigger()
    qtbot.waitUntil(lambda: view.get_xlim()[1] >= 9 and view.get_ylim()[1] >= 9)


def test_toolbar_tracks_pointer_without_adding_plot_data(qtbot: QtBot) -> None:
    view = ViewPyQtGraphCanvas(None, show_toolbar=True)
    qtbot.addWidget(view.widget)
    view.widget.resize(800, 480)
    view.widget.show()
    view.plot(np.arange(10), np.arange(10), color="blue")
    canvas = view.figure
    panel = view.widget
    toolbar = panel.findChild(QToolBar)
    coordinates = panel.findChild(QLabel)
    action = next(action for action in toolbar.actions() if action.text() == "Crosshair")
    action.trigger()
    view_box = canvas.getViewBox()
    qtbot.waitUntil(lambda: view.get_xlim()[1] >= 9 and view.get_ylim()[1] >= 9)
    position = view_box.mapViewToScene(QPointF(3, 4))
    canvas.scene().sigMouseMoved.emit(position)
    assert coordinates.text().split() == ["X:", "3", "Y:", "4"]
    assert panel._vertical.value() == pytest.approx(3)
    assert panel._horizontal.value() == pytest.approx(4)
    assert panel._vertical.isVisible() and panel._horizontal.isVisible()
    assert view_box.addedItems == [canvas._plot_items["__base__"]]

    QApplication.sendEvent(canvas.viewport(), QEvent(QEvent.Type.Leave))
    assert coordinates.text().split() == ["X:", "-", "Y:", "-"]
    assert not panel._vertical.isVisible() and not panel._horizontal.isVisible()

    view.clear()
    view.plot(np.arange(10), np.arange(10), color="blue")
    canvas.scene().sigMouseMoved.emit(view_box.mapViewToScene(QPointF(3, 4)))
    assert panel._vertical.isVisible() and panel._horizontal.isVisible()


def test_toolbar_exports_canvas_image(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    view = ViewPyQtGraphLine(None, show_toolbar=True)
    qtbot.addWidget(view.widget)
    view.widget.resize(800, 480)
    view.widget.show()
    view.plot(np.arange(10), np.arange(10), color="blue")
    toolbar = view.widget.findChild(QToolBar)
    actions = {action.text(): action for action in toolbar.actions()}

    actions["Copy image"].trigger()
    assert QApplication.clipboard().pixmap().deviceIndependentSize() == view.figure.size()

    path = tmp_path / "figure.png"
    monkeypatch.setattr(QFileDialog, "exec", lambda self: QFileDialog.DialogCode.Accepted)
    monkeypatch.setattr(QFileDialog, "selectedFiles", lambda self: [str(path)])
    actions["Save image..."].trigger()
    image = QImage(str(path))
    assert not image.isNull()
    assert image.width() == view.figure.width() * view.figure.devicePixelRatioF()
    assert image.height() == view.figure.height() * view.figure.devicePixelRatioF()


def test_canvas_legend_replaces_entries_and_can_be_recreated(qtbot: QtBot) -> None:
    view = ViewPyQtGraphCanvas(None)
    qtbot.addWidget(view.widget)
    canvas = view.figure
    canvas.set_legend([LegendEntry("First", "blue")])
    canvas.set_legend([LegendEntry("Second", "red")], offset=(12, 12))
    legend = canvas._legend
    assert legend.scene() is canvas.scene()
    assert legend.opts["offset"] == (12, 12)
    assert [label.text for _, label in legend.items] == ["Second"]

    previous_theme = CANVAS.theme
    try:
        for theme in ("light", "dark"):
            CANVAS.theme = theme
            color = pg.mkColor(CANVAS.as_hex("label"))
            assert legend.labelTextColor() == color
            assert color.name() in legend.items[0][1].item.toHtml()
            assert legend.brush().color() == canvas.backgroundBrush().color()
    finally:
        CANVAS.theme = previous_theme

    canvas.clear()
    assert legend.scene() is None
    canvas.set_legend([LegendEntry("Third", "green")])
    assert canvas._legend.scene() is canvas.scene()
    assert [label.text for _, label in canvas._legend.items] == ["Third"]
    canvas.set_legend([])
    assert canvas._legend is None

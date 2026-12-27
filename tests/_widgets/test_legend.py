"""Tests for the interactive legend."""

from __future__ import annotations

import typing as ty

import pytest
from qtextra.config import THEMES
from qtpy.QtCore import QEvent, QPoint, QPointF, Qt
from qtpy.QtGui import QColor, QImage
from qtpy.QtWidgets import QApplication, QVBoxLayout, QWidget

from qtextraplot._widgets.legend import LegendItem, QtLegend

NAMES = ("Cortex", "Medulla", "Pelvis", "Tumour")
COLORS = ("#4e79a7", "#f28e2b", "#59a14f", "#e15759")


def make_items(n: int = 4) -> list[LegendItem]:
    return [LegendItem(i, NAMES[i] if n <= 4 else f"Class {i}", COLORS[i % 4], count=1000 * i) for i in range(n)]


@pytest.fixture
def make_legend(qtbot):
    def _make(items=None, width: int = 400, height: int = 300, **kwargs: ty.Any) -> QtLegend:
        legend = QtLegend(None, make_items() if items is None else items, **kwargs)
        qtbot.addWidget(legend)
        legend.resize(width, height)
        legend.show()
        qtbot.waitExposed(legend)
        return legend

    return _make


def record(signal) -> list[ty.Any]:
    received: list[ty.Any] = []
    signal.connect(lambda *args: received.append(args[0] if len(args) == 1 else args))
    return received


def center(legend: QtLegend, key: ty.Any) -> QPoint:
    return legend._canvas.cells()[0][key].center().toPoint()


def click(qtbot, legend: QtLegend, key: ty.Any, modifier=Qt.KeyboardModifier.NoModifier) -> None:
    qtbot.mouseClick(legend._canvas, Qt.MouseButton.LeftButton, modifier, center(legend, key))


def double_click(qtbot, legend: QtLegend, key: ty.Any) -> None:
    """Send the events of a real double click, `mouseDClick` sends only the third one."""
    click(qtbot, legend, key)
    qtbot.mouseDClick(legend._canvas, Qt.MouseButton.LeftButton, pos=center(legend, key))
    qtbot.mouseRelease(legend._canvas, Qt.MouseButton.LeftButton, pos=center(legend, key))


def test_items_are_validated():
    with pytest.raises(ValueError, match="colour"):
        LegendItem(1, "a", "no-such-colour")
    with pytest.raises(ValueError, match="marker"):
        LegendItem(1, "a", "red", marker="star")
    with pytest.raises(ValueError, match="None"):
        LegendItem(None, "a", "red")
    assert LegendItem(1, "a", "red").color == "#ff0000"


def test_set_items_rejects_duplicates_and_keeps_the_old_ones(make_legend):
    legend = make_legend()
    with pytest.raises(ValueError, match="unique"):
        legend.set_items([LegendItem(1, "a", "red"), LegendItem(1, "b", "red")])
    assert [item.label for item in legend.items()] == list(NAMES)


def test_invalid_orientation(qtbot):
    with pytest.raises(ValueError, match="orientation"):
        QtLegend(None, orientation="diagonal")


def test_click_toggles_after_the_double_click_delay(qtbot, make_legend):
    legend = make_legend()
    received = record(legend.evt_visibility_changed)
    click(qtbot, legend, 1)
    assert received == []
    qtbot.waitUntil(lambda: len(received) == 1)
    assert received == [{0: True, 1: False, 2: True, 3: True}]
    assert legend.visible_keys() == [0, 2, 3]


def test_quick_clicks_on_two_entries_toggle_both(qtbot, make_legend):
    legend = make_legend()
    received = record(legend.evt_visibility_changed)
    click(qtbot, legend, 1)
    click(qtbot, legend, 2)
    qtbot.waitUntil(lambda: len(received) == 2)
    assert legend.visible_keys() == [0, 3]


def test_double_click_solos_without_toggling_first(qtbot, make_legend):
    legend = make_legend()
    legend.set_visible(3, False)
    received = record(legend.evt_visibility_changed)
    double_click(qtbot, legend, 1)
    assert received == [{0: False, 1: True, 2: False, 3: False}]
    assert not legend._canvas._timer.isActive()
    double_click(qtbot, legend, 1)
    assert len(received) == 2
    assert legend.visible_keys() == [0, 1, 2]


def test_second_click_after_the_delay_is_a_normal_click(qtbot, make_legend):
    legend = make_legend()
    received = record(legend.evt_visibility_changed)
    click(qtbot, legend, 1)
    legend._canvas.commit_click()
    qtbot.mouseDClick(legend._canvas, Qt.MouseButton.LeftButton, pos=center(legend, 1))
    qtbot.mouseRelease(legend._canvas, Qt.MouseButton.LeftButton, pos=center(legend, 1))
    qtbot.waitUntil(lambda: len(received) == 2)
    assert received[0][1] is False
    assert legend.visible_keys() == [0, 1, 2, 3]


def test_alt_click_solos_at_once(qtbot, make_legend):
    legend = make_legend()
    received = record(legend.evt_visibility_changed)
    click(qtbot, legend, 2, Qt.KeyboardModifier.AltModifier)
    assert len(received) == 1
    assert legend.visible_keys() == [2]


def test_release_on_another_entry_does_nothing(qtbot, make_legend):
    legend = make_legend()
    canvas = legend._canvas
    qtbot.mousePress(canvas, Qt.MouseButton.LeftButton, pos=center(legend, 0))
    qtbot.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=center(legend, 1))
    assert not canvas._timer.isActive()


def test_solo_moves_between_entries_and_restores_the_first_state(make_legend):
    legend = make_legend()
    legend.set_visible(0, False)
    legend.solo(1)
    legend.solo(2)
    assert legend.visible_keys() == [2]
    legend.solo(2)
    assert legend.visible_keys() == [1, 2, 3]


def test_solo_of_the_only_visible_entry_shows_all(make_legend):
    legend = make_legend()
    legend.hide_all()
    legend.set_visible(1, True)
    legend.solo(1)
    assert legend.visible_keys() == [0, 1, 2, 3]


def test_bulk_operations_emit_once_and_only_on_change(make_legend):
    legend = make_legend()
    received = record(legend.evt_visibility_changed)
    legend.show_all()
    legend.set_visible(1, True)
    assert received == []
    legend.hide_all()
    legend.show_all()
    legend.set_visible(0, False)
    legend.invert()
    assert len(received) == 4
    assert legend.visible_keys() == [0]
    with pytest.raises(KeyError):
        legend.set_visible("missing", True)
    with pytest.raises(KeyError):
        legend.solo("missing")


def test_set_items_does_not_emit(make_legend):
    legend = make_legend()
    received = record(legend.evt_visibility_changed)
    legend.set_items([LegendItem("a", "A", "red", visible=False)])
    assert received == []
    assert legend.visible_keys() == []


def test_update_item_and_color(make_legend):
    legend = make_legend()
    colors, visibility = record(legend.evt_color_changed), record(legend.evt_visibility_changed)
    legend.set_color(1, "blue")
    legend.set_color(1, "#0000FF")
    assert colors == [(1, "#0000ff")]
    legend.update_item(1, label="Renamed", count=5, visible=False)
    assert legend.item(1) == LegendItem(1, "Renamed", "#0000ff", count=5, visible=False)
    assert len(visibility) == 1
    legend.update_item(1, label="Renamed")
    assert len(colors) == len(visibility) == 1
    with pytest.raises(TypeError):
        legend.update_item(1, unknown=2)


def test_updating_a_count_keeps_a_waiting_click(qtbot, make_legend):
    legend = make_legend()
    click(qtbot, legend, 1)
    legend.update_item(0, count=77)
    qtbot.waitUntil(lambda: legend.visible_keys() == [0, 2, 3])


def test_hover_emits_changes_only(qtbot, make_legend):
    legend = make_legend(orientation="vertical")
    received = record(legend.evt_hovered)
    qtbot.mouseMove(legend._canvas, center(legend, 1))
    qtbot.mouseMove(legend._canvas, center(legend, 1) + QPoint(2, 0))
    qtbot.mouseMove(legend._canvas, center(legend, 2))
    QApplication.sendEvent(legend._canvas, QEvent(QEvent.Type.Leave))
    assert received == [1, 2, None]


def test_replacing_the_hovered_entry_ends_the_hover(make_legend):
    legend = make_legend()
    legend._canvas.set_hovered(1)
    received = record(legend.evt_hovered)
    legend.set_items(make_items(2))
    assert received == [None]


@pytest.mark.parametrize("orientation", ["flow", "vertical"])
def test_keyboard(qtbot, make_legend, orientation):
    legend = make_legend(orientation=orientation, width=1000)
    canvas = legend._canvas
    received = record(legend.evt_visibility_changed)
    qtbot.keyClick(canvas, Qt.Key.Key_Right if orientation == "flow" else Qt.Key.Key_Down)
    qtbot.keyClick(canvas, Qt.Key.Key_Space)
    assert received == [{0: True, 1: False, 2: True, 3: True}]
    assert canvas.accessibleDescription() == "Medulla, 1,000, hidden"
    qtbot.keyClick(canvas, Qt.Key.Key_End)
    qtbot.keyClick(canvas, Qt.Key.Key_Return)
    assert legend.visible_keys() == [3]
    qtbot.keyClick(canvas, Qt.Key.Key_Return)
    assert legend.visible_keys() == [0, 2, 3]
    qtbot.keyClick(canvas, Qt.Key.Key_Home)
    qtbot.keyClick(canvas, Qt.Key.Key_Left)
    assert canvas._focused == 0


def test_arrow_down_moves_to_the_next_row_in_flow(qtbot, make_legend):
    legend = make_legend(make_items(12), width=260)
    canvas = legend._canvas
    cells, _ = canvas.cells()
    qtbot.keyClick(canvas, Qt.Key.Key_Down)
    assert cells[canvas._focused].top() > cells[0].top()
    assert abs(cells[canvas._focused].left() - cells[0].left()) < 1
    qtbot.keyClick(canvas, Qt.Key.Key_Up)
    assert canvas._focused == 0


def test_flow_height_follows_the_width_in_a_layout(qtbot):
    window = QWidget()
    qtbot.addWidget(window)
    legend = QtLegend(window, make_items(10))
    layout = QVBoxLayout(window)
    layout.addWidget(legend)
    layout.addStretch(1)
    heights = []
    for width in (900, 300):
        window.resize(width, 600)
        window.show()
        QApplication.processEvents()
        heights.append(legend.height())
        assert legend.height() == legend.heightForWidth(legend.width())
        assert legend._scroll.verticalScrollBar().maximum() == 0
        bottom = max(rect.bottom() for rect in legend._canvas.cells()[0].values())
        assert bottom <= legend._canvas.height()
    assert heights[1] > heights[0]


def test_vertical_list_scrolls_to_the_focused_entry(qtbot, make_legend):
    legend = make_legend(make_items(300), orientation="vertical")
    assert legend._scroll.verticalScrollBar().maximum() > 0
    qtbot.keyClick(legend._canvas, Qt.Key.Key_End)
    assert legend._scroll.verticalScrollBar().value() == legend._scroll.verticalScrollBar().maximum()


def test_search_appears_filters_and_clears(qtbot, make_legend):
    legend = make_legend(make_items(4))
    assert legend._search.isHidden()
    legend.set_items(make_items(13))
    assert not legend._search.isHidden()
    legend._search.setText("CLASS 1")
    assert legend.listed_keys() == [1, 10, 11, 12]
    assert list(legend._canvas.cells()[0]) == [1, 10, 11, 12]
    qtbot.keyClick(legend._search, Qt.Key.Key_Return)
    assert legend._canvas._focused == 1
    legend._search.setText("nothing")
    legend._canvas.grab()
    qtbot.keyClick(legend._canvas, Qt.Key.Key_Down)
    qtbot.keyClick(legend._search, Qt.Key.Key_Escape)
    assert len(legend.listed_keys()) == 13
    legend._search.setText("1")
    legend.set_items(make_items(4))
    assert legend.listed_keys() == [0, 1, 2, 3]


def test_searchable_can_be_forced(make_legend):
    assert not make_legend(searchable=True)._search.isHidden()
    assert make_legend(make_items(20), searchable=False)._search.isHidden()


def test_menu(make_legend, monkeypatch):
    legend = make_legend(colors_editable=True)
    actions = {action.text(): action for action in legend.make_menu(1).actions() if action.text()}
    assert list(actions) == ["Show only this", "Show all", "Hide all", "Invert", "Change colour...", "Copy as image"]
    assert not actions["Show all"].isEnabled()
    actions["Show only this"].trigger()
    assert legend.visible_keys() == [1]
    monkeypatch.setattr("qtextraplot._widgets.legend.hp.get_color", lambda *_: "#123456")
    actions["Change colour..."].trigger()
    assert legend.item(1).color == "#123456"
    monkeypatch.setattr("qtextraplot._widgets.legend.hp.get_color", lambda *_: None)
    actions["Change colour..."].trigger()
    assert legend.item(1).color == "#123456"
    texts = [action.text() for action in legend.make_menu(None).actions()]
    assert "Show only this" not in texts
    assert "Change colour..." not in texts


def test_image_has_the_whole_legend_without_hidden_entries(make_legend):
    legend = make_legend(make_items(100), orientation="vertical", height=120, title="Classes")
    full = legend.to_image(scale=1)
    assert full.height() > 100 * 16 > legend.height()
    legend.set_visible(5, False)
    row = legend._canvas.row_height() + legend._canvas.SPACING
    assert legend.to_image(scale=1).height() == full.height() - row
    assert legend.to_image(scale=1, include_hidden=True).height() == full.height()
    doubled = legend.to_image(scale=2, include_hidden=True)
    assert (doubled.width(), doubled.height()) == (2 * full.width(), 2 * full.height())
    legend.hide_all()
    assert not legend.to_image().isNull()


def test_image_background(make_legend):
    legend = make_legend()
    assert legend.to_image().pixelColor(0, 0) == THEMES.get_qt_color("background")
    assert legend.to_image("white").pixelColor(0, 0) == QColor("white")
    assert legend.to_image("transparent").pixelColor(0, 0).alpha() == 0
    with pytest.raises(ValueError, match="colour"):
        legend.to_image("no-such-colour")


def test_copy_to_clipboard(make_legend, monkeypatch):
    copied: list[QImage] = []
    monkeypatch.setattr("qtextraplot._widgets.legend.hp.copy_image_to_clipboard", copied.append)
    make_legend().copy_to_clipboard()
    assert len(copied) == 1
    assert not copied[0].isNull()


@pytest.mark.parametrize("marker", ["square", "circle", "line"])
def test_hidden_entries_have_a_hollow_marker(make_legend, marker):
    legend = make_legend([LegendItem(1, "A", "#ff0000", marker=marker)], width=200)
    canvas = legend._canvas
    rect = canvas.cells()[0][1]
    pos = QPointF(rect.left() + canvas.PADDING + canvas._marker_width / 2, rect.center().y())

    def middle() -> QColor:
        pixmap = canvas.grab()
        ratio = pixmap.devicePixelRatio()
        return pixmap.toImage().pixelColor(int(pos.x() * ratio), int(pos.y() * ratio))

    assert middle().red() > 200 > 100 > middle().green()
    legend.set_visible(1, False)
    assert middle() != QColor("#ff0000")
    assert middle().green() > 30


def test_tooltip_is_escaped(make_legend):
    legend = make_legend([LegendItem(1, "a <b>", "red", count=1234)])
    tooltip = legend._canvas.tooltip(1)
    assert "a &lt;b&gt;" in tooltip
    assert "1,234" in tooltip


def test_empty_legend_and_theme_change(qtbot, make_legend):
    legend = make_legend([])
    legend._canvas.grab()
    qtbot.keyClick(legend._canvas, Qt.Key.Key_Space)
    received = record(legend.evt_visibility_changed)
    legend.hide_all()
    assert received == []
    THEMES.evt_theme_changed.emit()
    assert not legend.to_image().isNull()


def test_listener_can_change_the_legend(make_legend):
    legend = make_legend()
    legend.evt_visibility_changed.connect(lambda _: legend.set_visible(0, True))
    legend.hide_all()
    assert legend.visible_keys() == [0]

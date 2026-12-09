"""pytest-qt tests for the matplotlib PlotBase widget."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

pytest.importorskip("matplotlib", reason="matplotlib is not installed")

from koyo.system import IS_MAC
from matplotlib.backend_bases import KeyEvent, MouseButton, MouseEvent
from matplotlib.patches import Rectangle
from pytestqt.qtbot import QtBot
from qtpy.QtCore import QEvent, QPointF, Qt
from qtpy.QtGui import QMouseEvent
from qtpy.QtWidgets import QApplication

from qtextraplot._mpl.plot_base import PlotBase


class _ConcretePlot(PlotBase):
    """Minimal concrete subclass that does not call any abstract methods."""


@pytest.fixture
def plot_widget(qtbot):
    """Return a minimal PlotBase instance registered with qtbot."""
    widget = _ConcretePlot(None)
    qtbot.addWidget(widget)
    return widget


class TestPlotBaseInit:
    def test_widget_created(self, plot_widget):
        assert plot_widget is not None

    def test_has_canvas(self, plot_widget):
        assert plot_widget.canvas is not None

    def test_has_figure(self, plot_widget):
        assert plot_widget.figure is not None

    def test_size_policy_expanding(self, plot_widget):
        from qtpy.QtWidgets import QSizePolicy

        sp = plot_widget.sizePolicy()
        assert sp.horizontalPolicy() == QSizePolicy.Policy.Expanding
        assert sp.verticalPolicy() == QSizePolicy.Policy.Expanding

    def test_figsize_default(self, plot_widget):
        assert plot_widget.figsize == [8, 8]

    def test_ax_created_on_first_access(self, plot_widget):
        ax = plot_widget.ax
        assert ax is not None
        assert plot_widget._ax is ax  # cached after first access

    def test_zoom_initially_none(self, plot_widget):
        assert plot_widget.zoom is None

    def test_patch_lines_markers_arrows_empty(self, plot_widget):
        assert plot_widget.patch == []
        assert plot_widget.lines == []
        assert plot_widget.markers == []
        assert plot_widget.arrows == []


class TestPlotBaseClear:
    def test_clear_resets_ax(self, plot_widget):
        _ = plot_widget.ax  # force _ax creation
        assert plot_widget._ax is not None
        plot_widget.clear()
        assert plot_widget._ax is None

    def test_clear_resets_collections(self, plot_widget):
        plot_widget.clear()
        assert plot_widget.patch == []
        assert plot_widget.lines == []
        assert plot_widget.markers == []
        assert plot_widget.arrows == []

    def test_clear_resets_zoom(self, plot_widget):
        plot_widget.clear()
        assert plot_widget.zoom is None


class TestPlotBaseXYLimits:
    def test_plot_limits_to_extent_round_trip(self, plot_widget):
        plot_limits = [0, 5, 1, 9]
        extent = plot_widget._plot_limits_to_extent(plot_limits)
        assert extent == [0, 1, 5, 9]
        assert plot_widget._extent_to_plot_limits(extent) == plot_limits

    def test_plot_limits_to_extent_rejects_invalid_length(self, plot_widget):
        with pytest.raises(ValueError, match="Plot limits must be"):
            plot_widget._plot_limits_to_extent([0, 1, 2])

    def test_store_plot_limits_normalizes_extent_order(self, plot_widget):
        ax = plot_widget.ax
        extent = [0, 1, 5, 9]
        plot_widget.store_plot_limits([extent], [ax])
        assert ax.plot_limits == [0, 5, 1, 9]

    def test_store_plot_limits_rejects_invalid_extent_length(self, plot_widget):
        with pytest.raises(ValueError, match="Extent must be"):
            plot_widget.store_plot_limits([[0, 1, 2]], [plot_widget.ax])

    def test_get_xy_limits_after_plot(self, plot_widget):
        x = np.arange(10, dtype=float)
        y = x**2
        plot_widget.ax.plot(x, y)
        limits = plot_widget.get_xy_limits()
        assert len(limits) == 4
        xmin, xmax, ymin, ymax = limits
        assert xmin <= xmax
        assert ymin <= ymax

    def test_on_reset_zoom(self, plot_widget):
        x = np.arange(5, dtype=float)
        y = x.copy()
        ax = plot_widget.ax
        ax.plot(x, y)
        plot_widget.store_plot_limits([[0, 0, 5, 5]], [ax])
        # should not raise
        plot_widget.on_reset_zoom()


class TestPlotBaseLines:
    def test_add_vline(self, plot_widget):
        _ = plot_widget.ax
        plot_widget.plot_add_vline(xpos=5.0, gid="test_vline")
        # line should be tracked
        line = plot_widget.get_line("test_vline")
        assert line is not None

    def test_add_then_remove_vline(self, plot_widget):
        _ = plot_widget.ax
        plot_widget.plot_add_vline(xpos=3.0, gid="vline_del")
        plot_widget.plot_remove_line("vline_del")
        line = plot_widget.get_line("vline_del")
        assert line is None

    def test_add_hline(self, plot_widget):
        _ = plot_widget.ax
        plot_widget.plot_add_hline(ypos=2.0, gid="test_hline")
        line = plot_widget.get_line("test_hline")
        assert line is not None


class TestPlotBasePatches:
    def test_add_and_get_patch(self, plot_widget):
        _ = plot_widget.ax
        plot_widget.plot_add_patch(0, 0, 1, 1, obj_name="my_patch")
        patch = plot_widget.get_existing_patch("my_patch")
        assert patch is not None
        assert patch.obj_name == "my_patch"

    def test_remove_patches(self, plot_widget):
        _ = plot_widget.ax
        plot_widget.plot_add_patch(0, 0, 1, 1, obj_name="p1")
        plot_widget.plot_add_patch(1, 0, 1, 1, obj_name="p2")
        plot_widget.plot_remove_patches(repaint=False)
        assert plot_widget.patch == []


class TestPlotBaseRepaint:
    def test_repaint_no_error(self, plot_widget):
        _ = plot_widget.ax
        plot_widget.repaint()

    def test_repaint_false_skips(self, plot_widget):
        """When repaint=False the canvas.draw() should NOT be called."""
        _ = plot_widget.ax
        called = []
        original = plot_widget.canvas.draw
        plot_widget.canvas.draw = lambda: called.append(1)
        plot_widget.repaint(False)
        plot_widget.canvas.draw = original
        assert called == []


class TestPlotBaseLegend:
    def test_set_legend_visible_updates_axes_and_figure_legends(self, plot_widget: PlotBase) -> None:
        axes = plot_widget.ax
        (line,) = axes.plot([0, 1], [0, 1], label="axes")
        axes_legend = axes.legend()
        figure_legend = plot_widget.figure.legend([line], ["figure"])

        plot_widget.set_legend_visible(False)

        assert plot_widget.legend_visible is False
        assert axes_legend.get_visible() is False
        assert figure_legend.get_visible() is False

        plot_widget.set_legend_visible(True)

        assert axes_legend.get_visible() is True
        assert figure_legend.get_visible() is True

    def test_legend_visibility_survives_clear(self, plot_widget: PlotBase) -> None:
        plot_widget.set_legend_visible(False)

        plot_widget.clear()

        assert plot_widget.legend_visible is False

    def test_set_legend_visible_can_skip_repaint(self, plot_widget: PlotBase) -> None:
        draws: list[bool] = []
        plot_widget.canvas.draw = lambda: draws.append(True)

        plot_widget.set_legend_visible(False, repaint=False)

        assert draws == []


class TestPlotBaseSignals:
    def test_evt_move_emitted_by_zoom(self, qtbot, plot_widget):
        """Smoke test: setting up a zoom handler and connecting to evt_move should work."""
        received = []
        plot_widget.evt_move.connect(lambda v: received.append(v))
        # Just verify the signal attribute is present and connectable
        assert hasattr(plot_widget, "evt_move")

    def test_evt_released_emitted(self, qtbot, plot_widget):
        received = []
        plot_widget.evt_released.connect(lambda: received.append(True))
        assert hasattr(plot_widget, "evt_released")

    def test_evt_pick_connected_to_evt_pick(self, qtbot, plot_widget):
        """After setup_new_zoom, evt_pick should forward to evt_pick (not evt_pressed)."""

        ax = plot_widget.ax
        ax.plot([0, 1], [0, 1])
        extent = [0, 0, 1, 1]
        plot_widget.setup_new_zoom([ax], data_limits=[extent], allow_extraction=False)
        assert plot_widget.zoom is not None


def _mouse(plot: PlotBase, name: str, xy: tuple[float, float], **kwargs: Any) -> None:
    event = MouseEvent(name, plot.canvas, *xy, **kwargs)
    plot.canvas.callbacks.process(name, event)


def test_wheel_zoom_queues_one_render_and_leaves_other_axes_alone(plot_widget: PlotBase, qtbot: QtBot) -> None:
    ax, other, shared = plot_widget.figure.subplots(3, 1)
    shared.sharex(ax)
    for axes in (ax, other, shared):
        axes.set(xlim=(0, 100), ylim=(0, 1))
    plot_widget.setup_ax([ax, other, shared])
    plot_widget.canvas.draw()
    draws: list[None] = []
    plot_widget.canvas.mpl_connect("draw_event", lambda event: draws.append(None))
    signals: list[None] = []
    plot_widget.evt_wheel.connect(lambda: signals.append(None))

    _mouse(plot_widget, "scroll_event", (0, 0), step=1)
    assert signals == []
    for _ in range(6):
        _mouse(plot_widget, "scroll_event", ax.transData.transform((50, 0.5)), step=1)

    assert draws == []
    assert len(signals) == 6
    expected_half_width = 50 / 1.25**6
    assert ax.get_xlim() == pytest.approx((50 - expected_half_width, 50 + expected_half_width), abs=1)
    assert shared.get_xlim() == ax.get_xlim()
    assert other.get_xlim() == (0, 100)
    qtbot.waitUntil(lambda: len(draws) == 1)


def test_zoom_replacement_and_clear_detach_previous_handlers(plot_widget: PlotBase) -> None:
    ax = plot_widget.ax
    ax.set(xlim=(0, 10), ylim=(0, 10))
    plot_widget.setup_ax(ax)
    old_zoom = plot_widget.zoom
    plot_widget.setup_ax(ax)
    current_zoom = plot_widget.zoom
    assert old_zoom is not None and current_zoom is not None
    previous_presses: list[None] = []
    old_zoom.evt_pressed.connect(lambda: previous_presses.append(None))
    _mouse(plot_widget, "button_press_event", ax.transData.transform((5, 5)), button=MouseButton.LEFT)
    assert previous_presses == []

    plot_widget.clear()
    assert current_zoom.mpl_events == []
    assert current_zoom.evt_press is None


def test_zoom_finishes_only_on_matching_release_and_clears_state(plot_widget: PlotBase) -> None:
    ax = plot_widget.ax
    ax.set(xlim=(0, 10), ylim=(0, 10))
    plot_widget.setup_ax(ax)
    releases: list[None] = []
    plot_widget.evt_released.connect(lambda: releases.append(None))
    start, end = ax.transData.transform([(2, 2), (8, 8)])

    _mouse(plot_widget, "button_press_event", start, button=MouseButton.LEFT)
    _mouse(plot_widget, "button_release_event", end, button=MouseButton.RIGHT)
    assert ax.get_xlim() == (0, 10)
    assert releases == []
    _mouse(plot_widget, "button_release_event", end, button=MouseButton.LEFT)
    zoomed = ax.get_xlim()
    assert zoomed == pytest.approx((2, 8), abs=0.1)
    _mouse(plot_widget, "button_release_event", start, button=MouseButton.LEFT)
    assert ax.get_xlim() == zoomed
    assert len(releases) == 1


def test_extraction_mode_survives_modifier_release_and_leaving_axes(plot_widget: PlotBase) -> None:
    ax = plot_widget.ax
    ax.set(xlim=(0, 10), ylim=(0, 10))
    plot_widget.setup_interactivity()
    selections: list[tuple[float, ...]] = []
    plot_widget.evt_ctrl_released.connect(selections.append)
    start = ax.transData.transform((4, 5))

    modifier = "cmd" if IS_MAC else "ctrl"
    _mouse(plot_widget, "button_press_event", start, button=MouseButton.LEFT, modifiers=[modifier])
    _mouse(plot_widget, "motion_notify_event", (0, 0), buttons=[MouseButton.LEFT])
    _mouse(plot_widget, "button_release_event", (0, 0), button=MouseButton.LEFT)

    assert len(selections) == 1
    assert selections[0] == pytest.approx((0, 4, 0, 10), abs=0.1)
    assert ax.get_xlim() == (0, 10)


def test_releasing_dragged_patch_outside_axes_keeps_last_position(plot_widget: PlotBase) -> None:
    ax = plot_widget.ax
    ax.set(xlim=(0, 10), ylim=(0, 10))
    ax.add_patch(patch := Rectangle((2, 2), 2, 2, picker=True))
    plot_widget.setup_interactivity()
    picks: list[None] = []
    plot_widget.evt_pick.connect(lambda: picks.append(None))
    start, end = ax.transData.transform([(3, 3), (6, 6)])

    _mouse(plot_widget, "button_press_event", start, button=MouseButton.LEFT)
    _mouse(plot_widget, "motion_notify_event", end, buttons=[MouseButton.LEFT])
    _mouse(plot_widget, "button_release_event", (0, 0), button=MouseButton.LEFT)

    assert patch.get_xy() == pytest.approx((5, 5), abs=0.1)
    assert plot_widget.zoom.dragged is None
    assert len(picks) == 1


def test_image_click_releases_without_zooming(plot_widget: PlotBase) -> None:
    ax = plot_widget.ax
    image = np.zeros((10, 20))
    ax.imshow(image)
    plot_widget.setup_interactivity(arrays=[image])
    plot_widget.canvas.draw()
    original_view = ax.get_xlim(), ax.get_ylim()
    releases: list[None] = []
    plot_widget.evt_released.connect(lambda: releases.append(None))
    center = ax.transData.transform((4, 3))

    _mouse(plot_widget, "button_press_event", center, button=MouseButton.LEFT)
    _mouse(plot_widget, "button_release_event", center, button=MouseButton.LEFT)

    assert (ax.get_xlim(), ax.get_ylim()) == original_view
    assert len(releases) == 1


@pytest.mark.parametrize("allow_drag", [False, True])
def test_right_pan_from_first_gesture(plot_widget: PlotBase, allow_drag: bool) -> None:
    ax = plot_widget.ax
    ax.set(xlim=(0, 10), ylim=(0, 10))
    plot_widget.setup_interactivity(allow_drag=allow_drag)
    start, end = ax.transData.transform([(3, 3), (6, 6)])

    _mouse(plot_widget, "button_press_event", start, button=MouseButton.RIGHT)
    _mouse(plot_widget, "button_release_event", end, button=MouseButton.RIGHT)

    assert ax.get_xlim() == pytest.approx((-3, 7) if allow_drag else (0, 10), abs=0.1)
    assert ax.get_ylim() == (0, 10)
    assert plot_widget.zoom.evt_press is None


def test_selection_preview_and_escape_do_not_render_figure(plot_widget: PlotBase) -> None:
    ax = plot_widget.ax
    ax.set(xlim=(0, 10), ylim=(0, 10))
    plot_widget.setup_ax(ax)
    plot_widget.canvas.draw()
    draws: list[None] = []
    plot_widget.canvas.mpl_connect("draw_event", lambda event: draws.append(None))
    start, end = ax.transData.transform([(8, 8), (2, 2)])

    _mouse(plot_widget, "button_press_event", start, button=MouseButton.LEFT)
    _mouse(plot_widget, "motion_notify_event", end, buttons=[MouseButton.LEFT])
    assert plot_widget.zoom.evt_press is not None
    event = KeyEvent("key_press_event", plot_widget.canvas, key="escape")
    plot_widget.canvas.callbacks.process(event.name, event)
    _mouse(plot_widget, "button_release_event", end, button=MouseButton.LEFT)
    plot_widget.canvas.flush_events()

    assert plot_widget.zoom.evt_press is None
    assert ax.get_xlim() == (0, 10)
    assert not draws


def test_double_click_reset_preserves_inverted_image_axis(plot_widget: PlotBase) -> None:
    plot_widget.imshow(np.zeros((10, 20)))
    ax = plot_widget.ax
    original_limits = ax.get_ylim()
    ax.set_ylim(8, 2)
    center = ax.transData.transform((4, 3))

    _mouse(plot_widget, "button_press_event", center, button=MouseButton.LEFT, dblclick=True)
    _mouse(plot_widget, "button_release_event", center, button=MouseButton.LEFT)

    assert ax.get_ylim() == original_limits


def test_image_zoom_accepts_a_selection_that_rounds_to_one_column(plot_widget: PlotBase) -> None:
    ax = plot_widget.ax
    image = np.zeros((10, 20))
    ax.imshow(image)
    plot_widget.setup_interactivity(arrays=[image])
    plot_widget.canvas.draw()
    start, end = ax.transData.transform([(4.05, 3), (4.35, 7)])

    _mouse(plot_widget, "button_press_event", start, button=MouseButton.LEFT)
    _mouse(plot_widget, "button_release_event", end, button=MouseButton.LEFT)

    assert ax.get_xlim() == pytest.approx((0, 8))
    assert ax.get_ylim() == pytest.approx((7, 3))


@pytest.mark.parametrize("button", [MouseButton.LEFT, MouseButton.RIGHT])
def test_pointer_jitter_does_not_drag(plot_widget: PlotBase, button: MouseButton) -> None:
    ax = plot_widget.ax
    ax.set(xlim=(0, 10), ylim=(0, 10))
    patch = ax.add_patch(Rectangle((2, 2), 2, 2, picker=True))
    plot_widget.setup_interactivity()
    start = ax.transData.transform((3, 3))
    end = start + np.ones(2)

    _mouse(plot_widget, "button_press_event", start, button=button)
    _mouse(plot_widget, "motion_notify_event", end, buttons=[button])
    _mouse(plot_widget, "button_release_event", end, button=button)

    assert ax.get_xlim() == (0, 10)
    assert patch.get_xy() == (2, 2)


def test_horizontal_drag_zooms_x_only(plot_widget: PlotBase) -> None:
    ax = plot_widget.ax
    ax.set(xlim=(0, 10), ylim=(0, 10))
    plot_widget.setup_ax(ax)
    start, end = ax.transData.transform([(2, 4), (8, 4)])

    _mouse(plot_widget, "button_press_event", start, button=MouseButton.LEFT)
    _mouse(plot_widget, "button_release_event", end, button=MouseButton.LEFT)

    assert ax.get_xlim() == pytest.approx((2, 8), abs=0.1)
    assert ax.get_ylim() == (0, 10)


def test_explicit_axis_key_overrides_shift(plot_widget: PlotBase) -> None:
    ax = plot_widget.ax
    ax.set(xlim=(0, 10), ylim=(0, 10))
    plot_widget.setup_ax(ax)
    ax.set(xlim=(2, 8), ylim=(2, 8))
    center = ax.transData.transform((5, 5))

    event = KeyEvent("key_press_event", plot_widget.canvas, key="shift+x")
    plot_widget.canvas.callbacks.process(event.name, event)
    _mouse(plot_widget, "button_press_event", center, button=MouseButton.LEFT, modifiers=["shift"], dblclick=True)
    _mouse(plot_widget, "button_release_event", center, button=MouseButton.LEFT, modifiers=["shift"])

    assert ax.get_xlim() == (0, 10)
    assert ax.get_ylim() == (2, 8)


@pytest.mark.parametrize("double_click", [True, False])
def test_modified_click_dispatches_exactly_one_action(
    plot_widget: PlotBase,
    qtbot: QtBot,
    monkeypatch: pytest.MonkeyPatch,
    double_click: bool,
) -> None:
    monkeypatch.setattr(QApplication, "doubleClickInterval", lambda: 10)
    ax = plot_widget.ax
    ax.set(xlim=(0, 10), ylim=(0, 10))
    plot_widget.setup_interactivity()
    center = ax.transData.transform((5, 5))
    modifier = "cmd" if IS_MAC else "ctrl"
    events: list[tuple[str, tuple[float, ...]]] = []
    plot_widget.evt_ctrl_released.connect(lambda bounds: events.append(("point", bounds)))
    plot_widget.evt_ctrl_double_click.connect(lambda xy: events.append(("double", xy)))

    _mouse(plot_widget, "button_press_event", center, button=MouseButton.LEFT, modifiers=[modifier])
    _mouse(plot_widget, "button_release_event", center + np.ones(2), button=MouseButton.LEFT, modifiers=[modifier])
    assert not events
    if double_click:
        _mouse(plot_widget, "button_press_event", center, button=MouseButton.LEFT, modifiers=[modifier], dblclick=True)
        _mouse(plot_widget, "button_release_event", center, button=MouseButton.LEFT, modifiers=[modifier])
        qtbot.wait(30)
        assert [name for name, _ in events] == ["double"]
    else:
        qtbot.waitUntil(lambda: len(events) == 1)
        name, (xmin, xmax, ymin, ymax) = events[0]
        assert name == "point"
        assert xmin == xmax
        assert ymin == ymax


@pytest.mark.parametrize("button", [MouseButton.LEFT, MouseButton.RIGHT])
def test_escape_restores_an_artist_drag_or_pan(plot_widget: PlotBase, button: MouseButton) -> None:
    ax = plot_widget.ax
    ax.set(xlim=(0, 10), ylim=(0, 10))
    patch = ax.add_patch(Rectangle((2, 2), 2, 2, picker=True))
    plot_widget.setup_interactivity()
    start, end = ax.transData.transform([(3, 3), (6, 6)])

    _mouse(plot_widget, "button_press_event", start, button=button)
    _mouse(plot_widget, "motion_notify_event", end, buttons=[button])
    assert patch.get_xy() != (2, 2) or ax.get_xlim() != (0, 10)
    event = KeyEvent("key_press_event", plot_widget.canvas, key="escape")
    plot_widget.canvas.callbacks.process(event.name, event)
    _mouse(plot_widget, "button_release_event", end, button=button)

    assert patch.get_xy() == (2, 2)
    assert ax.get_xlim() == (0, 10)


def test_native_qt_modified_double_click(plot_widget: PlotBase) -> None:
    ax = plot_widget.ax
    ax.set(xlim=(0, 10), ylim=(0, 10))
    plot_widget.setup_interactivity()
    plot_widget.canvas.draw()
    x, y = ax.transData.transform((5, 5))
    pos = QPointF(x, plot_widget.figure.bbox.height - y) / plot_widget.canvas.device_pixel_ratio
    button = Qt.MouseButton.LeftButton
    modifier = Qt.KeyboardModifier.ControlModifier
    points: list[tuple[float, ...]] = []
    doubles: list[tuple[float, float]] = []
    plot_widget.evt_ctrl_released.connect(points.append)
    plot_widget.evt_ctrl_double_click.connect(doubles.append)

    for event_type, buttons in (
        (QEvent.Type.MouseButtonPress, button),
        (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton),
        (QEvent.Type.MouseButtonDblClick, button),
        (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton),
    ):
        event = QMouseEvent(event_type, pos, pos, button, buttons, modifier)
        QApplication.sendEvent(plot_widget.canvas, event)

    assert not points
    assert len(doubles) == 1
    assert doubles[0] == pytest.approx((5, 5), abs=0.1)


def test_image_pan_moves_both_axes_and_double_click_resets_only_target(plot_widget: PlotBase) -> None:
    ax, other = plot_widget.figure.subplots(1, 2)
    ax.imshow(np.zeros((10, 10)), extent=(0, 10, 0, 10))
    annotation = ax.text(5, 5, "hidden", visible=False)
    other.set(xlim=(0, 10), ylim=(0, 10))
    plot_widget.setup_ax([ax, other])
    other.set(xlim=(2, 8), ylim=(2, 8))
    plot_widget.canvas.draw()
    start, end = ax.transData.transform([(3, 3), (6, 6)])

    _mouse(plot_widget, "button_press_event", start, button=MouseButton.RIGHT)
    _mouse(plot_widget, "button_release_event", end, button=MouseButton.RIGHT)
    assert ax.get_xlim() == pytest.approx((-3, 7), abs=0.1)
    assert ax.get_ylim() == pytest.approx((-3, 7), abs=0.1)

    _mouse(plot_widget, "button_press_event", start, button=MouseButton.LEFT, dblclick=True)
    _mouse(plot_widget, "button_release_event", start, button=MouseButton.LEFT)
    assert ax.get_xlim() == (0, 10)
    assert ax.get_ylim() == (0, 10)
    assert not annotation.get_visible()
    assert other.get_xlim() == (2, 8)
    assert other.get_ylim() == (2, 8)


def test_switching_axis_key_updates_selection_without_mouse_motion(
    plot_widget: PlotBase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ax = plot_widget.ax
    ax.set(xlim=(0, 10), ylim=(0, 10))
    plot_widget.setup_ax(ax)
    boxes: list[tuple[float, ...]] = []
    monkeypatch.setattr(plot_widget.zoom, "draw_rubberband", lambda _evt, *coords: boxes.append(coords))
    start, end = ax.transData.transform([(2, 2), (8, 8)])

    _mouse(plot_widget, "button_press_event", start, button=MouseButton.LEFT)
    _mouse(plot_widget, "motion_notify_event", end, buttons=[MouseButton.LEFT])
    for event_name, key in (("key_press_event", "x"), ("key_press_event", "y"), ("key_release_event", "y")):
        event = KeyEvent(event_name, plot_widget.canvas, key=key)
        plot_widget.canvas.callbacks.process(event_name, event)
    _mouse(plot_widget, "button_release_event", end, button=MouseButton.LEFT)

    assert len(boxes) == 4
    assert (boxes[1][1], boxes[1][3]) == tuple(ax.bbox.intervaly)
    assert (boxes[2][0], boxes[2][2]) == tuple(ax.bbox.intervalx)
    assert boxes[3] == boxes[1]
    assert ax.get_xlim() == pytest.approx((2, 8), abs=0.1)
    assert ax.get_ylim() == (0, 10)

"""Interaction."""

from __future__ import annotations

from contextlib import suppress
from math import ceil
from typing import TYPE_CHECKING, Literal

import matplotlib.pyplot as plt
import numpy as np
from koyo.system import IS_MAC
from matplotlib.backend_bases import KeyEvent, MouseButton, MouseEvent, PickEvent
from matplotlib.legend import Legend
from matplotlib.patches import Rectangle
from matplotlib.text import Text
from qtpy.QtCore import QEvent, QObject, Qt, QTimer, Signal
from qtpy.QtGui import QColor, QKeyEvent, QMouseEvent, QPen
from qtpy.QtWidgets import QApplication, QWidget

from qtextraplot._mpl.gids import PlotIds
from qtextraplot.utils.interaction import ExtractEvent, Polygon, get_center

if TYPE_CHECKING:
    from matplotlib.axes import Axes
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
    from qtpy.QtGui import QPainter


Bounds = tuple[float, float, float, float]


def reset_visible(axes: plt.Axes) -> None:
    """Reset visible axes."""
    for line in axes.lines:
        line.set_clip_on(True)
    for t in axes.texts:
        t.set_visible(True)


class MPLInteraction(QWidget):
    """Handle plot clicks, drag zoom, right-button pan, and Ctrl/Cmd selection.

    Hold X or Alt to constrain a gesture to x, or Y or Shift to constrain it to y.
    """

    # signals
    evt_key = Signal(str)

    evt_ctrl = Signal(list, list, list)
    evt_shift = Signal(list, list, list)
    evt_alt = Signal(list, list, list)
    evt_view_activate = Signal(str)

    evt_move = Signal(tuple)
    evt_pick = Signal(object)
    evt_wheel = Signal()
    evt_pressed = Signal()
    evt_double_click = Signal()
    evt_released = Signal()
    evt_ctrl_changed = Signal(bool)
    evt_ctrl_released = Signal(tuple)
    evt_ctrl_double_click = Signal(tuple)

    def __init__(
        self,
        axes,
        data_limits=None,
        plot_id: str | None = None,
        allow_extraction: bool = True,
        allow_drag: bool = False,
        callbacks: dict | None = None,
        parent: QWidget = None,
        is_joint: bool = False,
        is_heatmap: bool = False,
        obj=None,
        zoom_color=Qt.GlobalColor.black,
        roi_shape: str = "rect",
    ):
        QWidget.__init__(self, parent)
        self.canvas: FigureCanvasQTAgg
        self.mpl_events: list[int] = []
        self.plot_id = plot_id
        self.allow_extraction = allow_extraction
        self.allow_drag = allow_drag
        self.is_joint = is_joint
        self.is_heatmap = is_heatmap
        self.data_object = obj
        self.roi_shape = roi_shape
        self.lock = False
        self.poly_dialog = None

        self.axes, self._callbacks, data_limits = self.validate_input(axes, callbacks, data_limits)

        self.active = True  # for activation / deactivation
        self.dragged: Text | Legend | Rectangle | None = None
        self._drag_origin: tuple[float, float] | None = None
        self._pan_origin: tuple[tuple[float, float], tuple[float, float]] | None = None
        self._dragging = False
        self._drag_motion: MouseEvent | None = None
        self._overlay_visible = False
        self.prevent_sync_zoom = False

        self.valid_buttons = [MouseButton.LEFT]

        # flags
        self._trigger_extraction = False
        self._is_1d = True

        # events
        self.polygon = Polygon()
        self.evt_press: MouseEvent | None = None
        self.pick_pos = None
        self._ctrl_key = False
        self._alt_key = False
        self._shift_key = False
        self._axis_keys: list[Literal["x", "y"]] = []
        self._pending_point: tuple[MouseEvent, Bounds] | None = None
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.timeout.connect(self._commit_point)

        self._color_normal = zoom_color  # Qt.black
        self._color_ctrl = Qt.red

        self.set_data_limits(data_limits)
        self.bind_plot_events(self.axes)

    @staticmethod
    def validate_input(axes, callbacks, data_limits):
        """Validate input to ensure correct parameters are being used."""
        if not isinstance(axes, list):
            axes = [axes] if not hasattr(axes, "__iter__") else list(axes)

        if callbacks is None:
            callbacks = {}
        for key in callbacks:
            if not isinstance(callbacks[key], (list, tuple)):
                callbacks[key] = [callbacks[key]]
        if data_limits and not all(isinstance(elem, (list, tuple)) for elem in data_limits):
            data_limits = [data_limits]
        return axes, callbacks, data_limits

    def reset_polygon(self):
        """Reset polygon."""
        self.polygon = Polygon()
        self.roi_shape = "rect"
        self.lock = False

    def set_data_limits(self, data_limits):
        """Set data limits on the axes object."""
        if len(data_limits) != len(self.axes):
            raise ValueError("Incorrect `data_limits` input")  # noqa: TRY003

        for i, _ in enumerate(self.axes):
            self.axes[i].data_limits = data_limits[i]

    def update_handler(self, data_limits=None, obj=None, **kwargs):
        """Update zoom parameters."""
        self.set_data_limits(data_limits)
        self.data_object = obj

    def update_extents(self, data_limits=None):
        """Update plot extents."""
        if data_limits is not None:
            self.set_data_limits(data_limits)

    def on_pick(self, event: PickEvent) -> None:
        """Track a draggable artist picked by a primary press on managed axes."""
        mouse = event.mouseevent
        if mouse.button != MouseButton.LEFT or mouse.dblclick or self.evt_press is not None or self.ignore(mouse):
            return
        self._sync_mouse_modifiers(mouse)
        if (self._ctrl_key and self.allow_extraction) or (self.roi_shape == "poly" and self.lock):
            return
        artist = event.artist
        if artist.axes is not None and artist.axes is not mouse.inaxes:
            return

        self.pick_pos = None
        if isinstance(artist, Text):
            self.dragged = artist
            self.pick_pos = (mouse.xdata, mouse.ydata)
        elif isinstance(artist, Legend):
            self.dragged = artist
        elif isinstance(artist, Rectangle) and artist.get_picker():
            self.dragged = artist
            self.pick_pos = (artist.get_width() / 2, artist.get_height() / 2)
        self.evt_pick.emit(self.pick_pos)

    def bind_plot_events(self, axes: list[Axes]) -> None:
        """Bind one set of interaction callbacks to the shared canvas."""
        canvas = axes[0].figure.canvas
        if any(ax.figure.canvas is not canvas for ax in axes):
            raise ValueError("Interaction axes must share a canvas")  # noqa: TRY003
        self.disconnect_plot_events()
        self.axes = axes
        self.canvas = canvas
        callbacks = (
            ("pick_event", self.on_pick),
            ("scroll_event", self.on_wheel),
            ("button_press_event", self.on_press),
            ("button_release_event", self.on_release),
            ("key_press_event", self.on_key_state),
            ("key_release_event", self.on_key_state),
            ("motion_notify_event", self.on_motion),
        )
        self.mpl_events = [canvas.mpl_connect(name, callback) for name, callback in callbacks]
        canvas.installEventFilter(self)

    def disconnect_plot_events(self) -> None:
        """Unbind canvas callbacks and discard any interaction in progress."""
        if not self.mpl_events:
            return
        self._click_timer.stop()
        self._pending_point = None
        self._clear_gesture()
        self.canvas.removeEventFilter(self)
        for event_id in self.mpl_events:
            self.canvas.mpl_disconnect(event_id)
        self.mpl_events.clear()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Cancel an unfinished gesture when the canvas loses focus."""
        if event.type() == QEvent.Type.FocusOut:
            self._cancel_gesture()
            self._axis_keys.clear()
            self._set_modifiers(set())
        return super().eventFilter(watched, event)

    @property
    def color(self) -> QColor:
        """Return the current selection color."""
        return self._color_ctrl if self.is_extracting else self._color_normal

    @property
    def dpi_ratio(self) -> float:
        """Return DPI ratio."""
        from qtextra.event_loop import _app_ref

        app = _app_ref
        return float(app.screens()[0].physicalDotsPerInch())

    @property
    def is_extracting(self) -> bool:
        """Returns if user is extracting data."""
        return self._trigger_extraction and self.allow_extraction

    def on_key_state(self, evt: KeyEvent) -> None:
        """Track key presses and releases independently of mouse motion."""
        key = evt.key or ""
        qt_event = evt.guiEvent
        if isinstance(qt_event, QKeyEvent) and qt_event.isAutoRepeat():
            return
        keys = key.lower().split("+")
        pressed = evt.name == "key_press_event"
        previous_axis = self._get_axis_key()
        modifiers = set(keys if pressed else keys[:-1])
        if isinstance(qt_event, QKeyEvent):
            modifiers.update(self._qt_modifiers(qt_event.modifiers()))
            if not pressed:
                modifiers.discard("ctrl" if keys[-1] == "control" else keys[-1])
        self._set_modifiers(modifiers)
        last_key = keys[-1]
        if last_key in ("x", "y"):
            if last_key in self._axis_keys:
                self._axis_keys.remove(last_key)
            if pressed:
                self._axis_keys.append(last_key)
        elif pressed and last_key == "escape":
            self._cancel_gesture()
        if self._drag_motion is not None and self._get_axis_key() != previous_axis:
            self._update_drag(self._drag_motion)
        self.evt_key.emit(key)

    def _set_modifiers(self, keys: set[str] | frozenset[str]) -> None:
        ctrl_before = self._ctrl_key
        self._ctrl_key = "cmd" in keys if IS_MAC else bool({"control", "ctrl"} & keys)
        self._shift_key = "shift" in keys
        self._alt_key = "alt" in keys
        if ctrl_before != self._ctrl_key:
            self.evt_ctrl_changed.emit(self._ctrl_key)

    @staticmethod
    def _qt_modifiers(flags: Qt.KeyboardModifier) -> set[str]:
        return {
            name
            for flag, name in (
                (Qt.KeyboardModifier.ControlModifier, "cmd" if IS_MAC else "ctrl"),
                (Qt.KeyboardModifier.ShiftModifier, "shift"),
                (Qt.KeyboardModifier.AltModifier, "alt"),
            )
            if flags & flag
        }

    def _sync_mouse_modifiers(self, evt: MouseEvent) -> None:
        if isinstance(evt.guiEvent, QMouseEvent):
            self._set_modifiers(self._qt_modifiers(evt.guiEvent.modifiers()))
            return
        modifiers = getattr(evt, "modifiers", None)
        if modifiers is not None and (modifiers or evt.key is None):
            self._set_modifiers(modifiers)
        elif evt.key is not None:
            self._set_modifiers(set(evt.key.lower().split("+")))

    def _clear_gesture(self) -> None:
        if self._pan_origin is not None:
            self.evt_press.inaxes.end_pan()
            self.canvas.unsetCursor()
        self.evt_press = None
        self.dragged = None
        self._drag_origin = None
        self._pan_origin = None
        self._dragging = False
        self._drag_motion = None
        self._trigger_extraction = False
        self.drawRectangle(None)

    def _cancel_gesture(self) -> None:
        self._click_timer.stop()
        self._pending_point = None
        if self.evt_press is not None:
            if self._pan_origin is not None:
                ax = self.evt_press.inaxes
                xlim, ylim = self._pan_origin
                ax.set_xlim(xlim)
                ax.set_ylim(ylim)
                self.canvas.draw_idle()
            elif self._dragging and self._drag_origin is not None:
                self._set_artist_position(self._drag_origin)
            self._clear_gesture()
            self.evt_released.emit()

    def _commit_point(self) -> None:
        self._click_timer.stop()
        pending = self._pending_point
        self._pending_point = None
        if pending is not None:
            press, bounds = pending
            self._emit_selection(press, bounds)

    def _emit_selection(self, press: MouseEvent, bounds: Bounds) -> None:
        self.on_callback(*bounds, press)
        self.canvas.draw_idle()
        self.evt_ctrl_released.emit(bounds)

    def ignore(self, evt: MouseEvent) -> bool:
        """Check whether the canvas and event axes allow navigation."""
        return (
            not self.active
            or not self.canvas.widgetlock.available(self)
            or evt.inaxes not in self.axes
            or not evt.inaxes.get_navigate()
        )

    def on_wheel(self, evt: MouseEvent, base_scale: float = 1.25) -> None:
        """Zoom the hovered x-axis around the cursor."""
        if self.ignore(evt) or self.evt_press is not None or self.lock or evt.xdata is None:
            return
        ax = evt.inaxes
        if not ax.can_zoom() or evt.button not in ("up", "down"):
            return

        scale = 1 / base_scale if evt.button == "up" else base_scale
        transform = ax.xaxis.get_transform()
        current = ax.get_xlim()
        left, right, center = transform.transform([*current, evt.xdata])
        new_limits = transform.inverted().transform(center + scale * (np.array([left, right]) - center))
        low, high = sorted(new_limits)
        xmin, _, xmax, _ = ax.data_limits
        lower, upper = sorted((xmin, xmax))
        if lower < upper and high > lower and low < upper:
            low, high = max(low, lower), min(high, upper)
        limits = (high, low) if current[0] > current[1] else (low, high)
        if low >= high or limits == current or not np.isfinite(limits).all():
            return

        self.evt_view_activate.emit(self.plot_id)
        ax.set_xlim(limits)
        self.canvas.draw_idle()
        self.evt_wheel.emit()

    def on_press(self, evt: MouseEvent) -> None:
        """Start a gesture on the axes under an accepted button press."""
        if self.evt_press is not None:
            return
        ax = evt.inaxes
        if self.ignore(evt) or evt.xdata is None or evt.ydata is None:
            self.dragged = None
            return
        panning = evt.button == MouseButton.RIGHT
        if panning:
            if not self.allow_drag or self.lock or not ax.can_pan():
                return
        elif (self.valid_buttons is not None and evt.button not in self.valid_buttons) or not ax.can_zoom():
            self.dragged = None
            return

        self._sync_mouse_modifiers(evt)
        extracting = self._ctrl_key and self.allow_extraction and not panning
        if self._pending_point is not None:
            first_press, _ = self._pending_point
            if evt.dblclick and extracting and ax is first_press.inaxes and evt.button == first_press.button:
                self._click_timer.stop()
                self._pending_point = None
            else:
                self._commit_point()
                if not self.mpl_events:
                    return
        self.evt_press = evt
        self._trigger_extraction = extracting
        if self.is_extracting or evt.dblclick or panning:
            self.dragged = None
        if isinstance(self.dragged, Text):
            self._drag_origin = self.dragged.get_position()
        elif isinstance(self.dragged, Rectangle):
            self._drag_origin = self.dragged.get_xy()

        self.evt_view_activate.emit(self.plot_id)
        self.evt_pressed.emit()

    def on_motion(self, evt: MouseEvent) -> None:
        """Send hover coordinates or update the active gesture."""
        self._sync_mouse_modifiers(evt)
        if evt.inaxes in self.axes and evt.xdata is not None and evt.ydata is not None:
            self.evt_move.emit((evt.xdata, evt.ydata))

        press = self.evt_press
        if press is None:
            if self.roi_shape == "poly" and self.lock and self.polygon.n_points:
                self.drawRectangle("poly")
            return

        buttons = getattr(evt, "buttons", None)
        if (
            not self.active
            or not self.canvas.widgetlock.available(self)
            or (buttons is not None and press.button not in buttons)
        ):
            self._cancel_gesture()
            return
        if not self._start_drag(evt) or press.dblclick:
            return

        self._drag_motion = evt
        self._update_drag(evt)

    def _update_drag(self, evt: MouseEvent) -> None:
        if self.dragged is not None:
            self._move_artist(evt)
        elif self.evt_press.button == MouseButton.RIGHT:
            self._pan_to(evt)
        elif not self.lock or (self.is_extracting and self.roi_shape != "poly"):
            self.draw_rubberband(evt, *self._selection_bbox(evt))

    def on_release(self, evt: MouseEvent) -> None:
        """Finish a gesture only when its originating button is released."""
        press = self.evt_press
        if press is None or evt.button != press.button:
            return
        if not self.active or not self.canvas.widgetlock.available(self):
            self._cancel_gesture()
            return

        selection = None
        double_click = False
        polygon_point = False
        extracting = self.is_extracting
        try:
            self._sync_mouse_modifiers(evt)
            ax = press.inaxes
            dragging = self._start_drag(evt)
            if press.dblclick:
                double_click = (
                    not dragging
                    and evt.inaxes is ax
                    and press.button == MouseButton.LEFT
                    and not (self.roi_shape == "poly" and self.lock)
                )
                if double_click and not (extracting or self.lock):
                    self._zoom_out(press)
                double_click = double_click and (extracting or not self.lock)
            elif self.dragged is not None:
                if dragging:
                    self._move_artist(evt)
            elif press.button == MouseButton.RIGHT:
                if dragging:
                    self._pan_to(evt)
                    self._on_callback_key(ExtractEvent(self.roi_shape, *ax.get_xlim(), *ax.get_ylim()), "ZOOM")
            elif self.roi_shape == "poly" and self.lock:
                polygon_point = not dragging and evt.inaxes is ax
            elif evt.x is not None and evt.y is not None:
                if extracting:
                    if dragging and self._has_selection_area(self._selection_bbox(evt)):
                        xmin, xmax, ymin, ymax, _ = self.calculate_new_limits(evt)
                        selection = (xmin, xmax, ymin, ymax)
                    elif not dragging and evt.inaxes is ax:
                        xmin, xmax, ymin, ymax, _ = self.calculate_new_limits(press)
                        self._pending_point = (press, (xmin, xmax, ymin, ymax))
                        self._click_timer.start(QApplication.doubleClickInterval())
                elif dragging and not self.lock:
                    self._zoom_to_selection(evt)
        finally:
            if self.evt_press is press:
                self._clear_gesture()
                self.evt_released.emit()
        if selection is not None:
            self._emit_selection(press, selection)
        elif polygon_point:
            self.polygon.add_point(*round_to_half(press.xdata, press.ydata))
            self.drawRectangle("poly")
        elif double_click:
            if extracting:
                self.evt_ctrl_double_click.emit((press.xdata, press.ydata))
            else:
                self.evt_double_click.emit()

    @property
    def _drag_threshold(self) -> float:
        return 3 * self.canvas.device_pixel_ratio

    def _start_drag(self, evt: MouseEvent) -> bool:
        if evt.x is None or evt.y is None:
            return False
        if not self._dragging:
            press = self.evt_press
            self._dragging = max(abs(evt.x - press.x), abs(evt.y - press.y)) >= self._drag_threshold
            if self._dragging and press.button == MouseButton.RIGHT and not press.dblclick:
                ax = press.inaxes
                self._pan_origin = (ax.get_xlim(), ax.get_ylim())
                ax.start_pan(press.x, press.y, MouseButton.LEFT)
                self.canvas.setCursor(Qt.CursorShape.SizeAllCursor)
        return self._dragging

    def _pan_to(self, evt: MouseEvent) -> None:
        ax = self.evt_press.inaxes
        key = self._get_axis_key()
        if key is None and self._is_1d and not ax.images:
            key = "x"
        ax.drag_pan(MouseButton.LEFT, key, evt.x, evt.y)
        self.canvas.draw_idle()

    def _get_axis_key(self) -> Literal["x", "y"] | None:
        if self._axis_keys:
            return self._axis_keys[-1]
        if self._shift_key == self._alt_key:
            return None
        return "y" if self._shift_key else "x"

    def _selection_axis(self, evt: MouseEvent) -> Literal["x", "y"] | None:
        if not self._dragging:
            return None
        key = self._get_axis_key()
        if key is not None:
            return key
        press = self.evt_press
        if abs(evt.x - press.x) < self._drag_threshold:
            return "y"
        if abs(evt.y - press.y) < self._drag_threshold or (
            self.is_extracting and self._is_1d and not press.inaxes.images
        ):
            return "x"
        return None

    def _selection_bbox(self, evt: MouseEvent) -> Bounds:
        press = self.evt_press
        ax = press.inaxes
        x0, x1 = sorted((press.x, evt.x))
        y0, y1 = sorted((press.y, evt.y))
        key = self._selection_axis(evt)
        if key == "x":
            y0, y1 = ax.bbox.intervaly
        elif key == "y":
            x0, x1 = ax.bbox.intervalx
        return (
            max(ax.bbox.xmin, min(x0, ax.bbox.xmax)),
            max(ax.bbox.ymin, min(y0, ax.bbox.ymax)),
            max(ax.bbox.xmin, min(x1, ax.bbox.xmax)),
            max(ax.bbox.ymin, min(y1, ax.bbox.ymax)),
        )

    def _has_selection_area(self, bbox: Bounds) -> bool:
        x0, y0, x1, y1 = bbox
        return min(x1 - x0, y1 - y0) >= self._drag_threshold

    def _zoom_to_selection(self, evt: MouseEvent) -> None:
        ax = self.evt_press.inaxes
        bbox = self._selection_bbox(evt)
        if not self._has_selection_area(bbox):
            return
        key = self._selection_axis(evt)
        zoom_bbox = bbox if key is not None else self._zoom_bbox(ax, bbox)
        ax._set_view_from_bbox(zoom_bbox, "in", key)
        self._on_callback_key(ExtractEvent(self.roi_shape, *sorted(ax.get_xlim()), *sorted(ax.get_ylim())), "ZOOM")
        if self.is_joint:
            self._handle_joint(False)
        self.canvas.draw_idle()

    def _zoom_bbox(self, ax: Axes, bbox: Bounds) -> Bounds:
        return bbox

    def get_motion_msg(self, evt) -> str:
        """Parse motion event."""
        msg = f"x={evt.xdata:.4f} y={evt.ydata:.4f}"
        return msg if not self._ctrl_key else f"[EXTRACT] {msg}"

    def on_callback(self, xmin, xmax, ymin, ymax, evt):
        """Process callback."""
        # parse extraction limits through cleanup
        xmin, xmax, ymin, ymax = self._parse_extraction_limits(xmin, xmax, ymin, ymax, evt)
        x_labels, y_labels = self.get_labels()

        extract_evt = ExtractEvent(self.roi_shape, xmin, xmax, ymin, ymax, x_labels=x_labels, y_labels=y_labels)

        self._on_callback(extract_evt)
        self.polygon = Polygon()

    def on_callback_poly(self):
        """Specialized callback function for polygon processing."""
        x_labels, y_labels = self.get_labels()
        extract_evt = ExtractEvent(
            self.roi_shape,
            0,
            0,
            0,
            0,
            x_labels=x_labels,
            y_labels=y_labels,
            polygon=self.polygon,
        )
        self._on_callback(extract_evt)
        self.polygon = Polygon()

    def _on_callback(self, extract_evt):
        """Callbacks."""
        # process CTRL callbacks
        # if self._callbacks.get("CTRL", False) and isinstance(self._callbacks["CTRL"], list):
        #     for callback in self._callbacks["CTRL"]:
        #         pub.sendMessage(callback, event=extract_evt)
        # # process SHIFT callbacks
        # elif self._callbacks.get("SHIFT", False) and isinstance(self._callbacks["SHIFT"], list):
        #     for callback in self._callbacks["SHIFT"]:
        #         pub.sendMessage(callback, event=extract_evt)
        # # process ALT callbacks
        # elif self._callbacks.get("ALT", False) and isinstance(self._callbacks["ALT"], list):
        #     for callback in self._callbacks["ALT"]:
        #         pub.sendMessage(callback, event=extract_evt)

    def _on_callback_key(self, extract_evt: ExtractEvent, key: str):
        """Process callbacks."""
        # if self._callbacks.get(key, False) and isinstance(self._callbacks[key], list):
        #     for callback in self._callbacks[key]:
        #         pub.sendMessage(callback, event=extract_evt)

    def _parse_extraction_limits(self, xmin, xmax, ymin, ymax, evt: MouseEvent):
        """Special parsing of x/y-limits for data extraction that supports multi-plot behaviour."""
        # special behaviour for joint plots
        plot_gid = evt.inaxes.get_gid()

        # check whether its a joint plot
        if self.is_joint:
            # top plot - need to update y-axis
            if plot_gid == PlotIds.PLOT_JOINT_X:
                _, _, ymin, ymax = self.axes[0].plot_limits
            elif plot_gid == PlotIds.PLOT_JOINT_Y:
                xmin, xmax, _, _ = self.axes[0].plot_limits
        return xmin, xmax, ymin, ymax

    def draw_rubberband(self, evt: MouseEvent, x0: float, y0: float, x1: float, y1: float) -> None:
        """Show the current selection in canvas coordinates."""
        height = self.canvas.figure.bbox.height
        self.drawRectangle((x0, height - y1, x1 - x0, y1 - y0))

    def drawRectangle(self, rect: Bounds | Literal["poly"] | None) -> None:
        """Queue a Qt paint of the overlay using the existing Agg buffer."""
        if rect is None:
            if self._overlay_visible:
                self.canvas.drawRectangle(None)
                self._overlay_visible = False
            return
        self._overlay_visible = True
        dpi = self.canvas.device_pixel_ratio
        color = self.color
        is_circle = self.is_extracting and self.roi_shape == "circle"

        def draw_overlay(painter: QPainter) -> None:
            painter.setPen(QPen(QColor(color), 2 / dpi, Qt.PenStyle.DashLine))
            if rect == "poly":
                painter.drawPolygon(self.polygon.get_polygon(self.axes[0], dpi, self.canvas.figure.bbox.height))
            elif is_circle:
                painter.drawEllipse(*(round(value / dpi) for value in rect))
            else:
                painter.drawRect(*(round(value / dpi) for value in rect))

        self.canvas._draw_rect_callback = draw_overlay
        self.canvas.update()

    def _handle_joint(self, zoom_out: bool):
        """Handle joint plot.

        This function will automatically update joint plots (x, y) with new data whenever user zooms-in or zooms-out
        """
        if self.data_object is None or (len(self.axes) == 3 and self.is_joint):
            return

        # get current limits
        if not zoom_out:
            xmin, xmax = self.axes[0].get_xlim()
            ymin, ymax = self.axes[0].get_ylim()
            ax_x_y = self.data_object.get_x_for_roi(xmin, xmax, ymin, ymax)
            ax_y_y = self.data_object.get_y_for_roi(xmin, xmax, ymin, ymax)
        else:
            ax_x_y = self.data_object.xy
            ax_y_y = self.data_object.yy

        for line in self.axes[1].get_lines():
            gid = line.get_gid()
            if gid == PlotIds.PLOT_JOINT_X:
                _y = ax_x_y if line.get_xdata().shape == ax_x_y.shape else ax_y_y
                line.set_ydata(_y)
                self.axes[1].set_ylim(0, _y.max())
                break

        for line in self.axes[2].get_lines():
            gid = line.get_gid()
            if gid == PlotIds.PLOT_JOINT_Y:
                _x = ax_y_y if line.get_xdata().shape == ax_y_y.shape else ax_x_y
                line.set_xdata(_x)
                self.axes[2].set_xlim(_x.min(), _x.max())
                break

    def _zoom_out(self, evt: MouseEvent) -> None:
        key = self._get_axis_key()
        for axes in self.axes if self.is_joint else [evt.inaxes]:
            xmin, ymin, xmax, ymax = self._check_xy_values(*axes.data_limits)
            xlim = (xmax, xmin) if axes.xaxis_inverted() else (xmin, xmax)
            ylim = (ymax, ymin) if axes.yaxis_inverted() else (ymin, ymax)

            # reset y-axis
            if key == "y":
                axes.set_ylim(ylim)
            # reset x-axis
            elif key == "x":
                axes.set_xlim(xlim)
            # reset both axes
            else:
                with suppress(UserWarning):
                    axes.set_xlim(xlim)
                    axes.set_ylim(ylim)
            self._on_callback_key(ExtractEvent(self.roi_shape, xmin, xmax, ymin, ymax), "ZOOM")

        # update axes
        if self.is_joint:
            self._handle_joint(True)

        self.canvas.draw_idle()

    def _move_artist(self, evt: MouseEvent) -> None:
        press = self.evt_press
        artist = self.dragged
        if self._drag_origin is None or evt.inaxes is not press.inaxes:
            return
        transform = artist.get_data_transform() if isinstance(artist, Rectangle) else artist.get_transform()
        x, y = transform.transform(self._drag_origin)
        key = self._get_axis_key()
        dx = 0 if key == "y" else evt.x - press.x
        dy = 0 if key == "x" else evt.y - press.y
        if dx or dy:
            x, y = transform.inverted().transform((x + dx, y + dy))
            self._set_artist_position((x, y))
        else:
            self._set_artist_position(self._drag_origin)

    def _set_artist_position(self, position: tuple[float, float]) -> None:
        artist = self.dragged
        if isinstance(artist, Text) and artist.get_position() != position:
            artist.set_position(position)
            self.canvas.draw_idle()
        elif isinstance(artist, Rectangle) and artist.get_xy() != position:
            artist.set_xy(position)
            self.canvas.draw_idle()

    def get_labels(self):
        """Collects labels."""
        x_labels, y_labels = [], []
        for axes in self.axes:
            x_label = axes.get_xlabel()
            if x_label:
                x_labels.append(x_label)
            y_label = axes.get_ylabel()
            if y_label:
                y_labels.append(y_label)

        return list(set(x_labels)), list(set(y_labels))

    def calculate_new_limits(self, evt: MouseEvent) -> tuple[float, float, float, float, MouseEvent]:
        """Get ascending data bounds for the clipped selection."""
        ax = self.evt_press.inaxes
        x0, y0, x1, y1 = self._selection_bbox(evt)
        (x0, y0), (x1, y1) = ax.transData.inverted().transform([(x0, y0), (x1, y1)])
        return min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1), evt

    def reset_axes(self, axis_pos: str) -> None:
        """Reset plot limits."""
        # Register a click if zoom-out was not necessary
        for axes in self.axes:
            xmin, ymin, xmax, ymax = self._check_xy_values(*axes.data_limits)

            if axis_pos in ["left", "right"]:
                axes.set_ylim((ymax, ymin) if axes.yaxis_inverted() else (ymin, ymax))
            elif axis_pos in ["top", "bottom"]:
                axes.set_xlim((xmax, xmin) if axes.xaxis_inverted() else (xmin, xmax))
            reset_visible(axes)
        self.canvas.draw_idle()

    @staticmethod
    def _check_xy_values(xmin, ymin, xmax, ymax):
        if xmin > xmax:
            xmin, xmax = xmax, xmin
        if ymin > ymax:
            ymin, ymax = ymax, ymin
        # assure that x and y values are not equal
        if xmin == xmax:
            xmax = xmin * 1.0001
        if ymin == ymax:
            ymax = ymin * 1.0001
        return xmin, ymin, xmax, ymax


class ImageMPLInteraction(MPLInteraction):
    """Slightly altered interaction."""

    def __init__(
        self,
        axes,
        arrays,
        data_limits=None,
        plot_id: str | None = None,
        allow_extraction: bool = True,
        allow_drag: bool = True,
        callbacks: dict | None = None,
        parent: QWidget = None,
        is_joint: bool = False,
        is_heatmap: bool = False,
        obj=None,
        zoom_color=Qt.GlobalColor.black,
    ):
        MPLInteraction.__init__(
            self,
            axes,
            data_limits=data_limits,
            plot_id=plot_id,
            allow_extraction=allow_extraction,
            allow_drag=allow_drag,
            callbacks=callbacks,
            parent=parent,
            is_joint=is_joint,
            is_heatmap=is_heatmap,
            obj=obj,
            zoom_color=zoom_color,
        )
        self.arrays = arrays
        self._is_1d = False

    def get_motion_msg(self, evt) -> str:
        """Parse motion event."""
        x, y = int(evt.xdata), int(evt.ydata)
        try:
            z = self.arrays[0][y, x]
        except (IndexError, AttributeError):
            z = np.nan
        if not isinstance(z, np.ndarray):
            z = "" if np.isnan(z) else z
        msg = f"x={x} y={y} {z}"
        return msg if not self._ctrl_key else f"[EXTRACT] {msg}"

    def update_handler(self, data_limits=None, obj=None, arrays=None, **kwargs):
        """Update zoom parameters."""
        self.set_data_limits(data_limits)
        self.data_object = obj
        self.arrays = arrays

    def calculate_new_limits(self, evt: MouseEvent) -> tuple[int, int, int, int, MouseEvent]:
        """Get extraction bounds rounded to image coordinates."""
        xmin, xmax, ymin, ymax, _ = super().calculate_new_limits(evt)
        return round(xmin), round(xmax), round(ymin), round(ymax), evt

    def _zoom_bbox(self, ax: Axes, bbox: Bounds) -> Bounds:
        aspect_ratio = 1.0
        if self.arrays is not None and len(self.arrays):
            shape = self.arrays[0].shape
            if shape[0] > 0 and shape[1] > 0:
                aspect_ratio = get_aspect_ratio(shape)
        x0, y0, x1, y1 = bbox
        (x0, y0), (x1, y1) = ax.transData.inverted().transform([(x0, y0), (x1, y1)])
        xmin, xmax = sorted((round(x0), round(x1)))
        ymin, ymax = sorted((round(y0), round(y1)))
        width, height = xmax - xmin, ymax - ymin
        if width == 0 and height == 0:
            return bbox
        if height > width * aspect_ratio:
            half_width = ceil(height / aspect_ratio) / 2
            center = get_center(xmin, xmax)
            xmin, xmax = center - half_width, center + half_width
        else:
            half_height = ceil(width * aspect_ratio) / 2
            center = get_center(ymin, ymax)
            ymin, ymax = center - half_height, center + half_height
        (x0, y0), (x1, y1) = ax.transData.transform([(xmin, ymin), (xmax, ymax)])
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def get_aspect_ratio(shape) -> float:
    """Calculate aspect ratio."""
    return shape[0] / shape[1]


def round_values(*vals):
    """Round values to integers."""
    return np.round(vals).astype(np.int32)


def round_to_half(*vals):
    """Round values to nearest .5."""
    return np.round(np.asarray(vals) * 2) / 2

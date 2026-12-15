"""Qt widget that embeds the canvas."""

from __future__ import annotations

import typing as ty
from contextlib import suppress

import numpy as np
import qtextra.helpers as hp
from napari._qt._qapp_model.qactions import init_qactions as init_napari_qactions
from napari._qt.qt_main_window import _QtMainWindow as _NapariQtMainWindow
from napari._qt.widgets.qt_dims import QtDims
from napari._vispy.utils.qt_font import QtFontManager
from napari.utils.key_bindings import KeymapHandler
from napari_plot._qt._qapp_model import init_qactions as init_napari_plot_qactions
from napari_plot._qt.qt_layer_list import QtLayerList
from napari_plot._qt.qt_main_window import Window, _QtMainWindow
from napari_plot._qt.qt_viewer import QtViewer as _QtViewer
from napari_plot._vispy.overlays import register_vispy_overlays as register_napari_plot_vispy_overlays
from qtpy.QtCore import QCoreApplication, QEvent, Qt
from qtpy.QtGui import QGuiApplication
from qtpy.QtWidgets import QWidget

from qtextraplot._napari._layer_visibility import bind_layer_visibility_shortcut
from qtextraplot._napari._qt_viewer_utils import (
    QtViewerInstanceTracker,
    calc_status_from_cursor,
    cleanup_qt_viewer,
    copy_screenshot_to_clipboard,
    set_mouse_over_status,
    show_controls_dialog,
    toggle_controls_dialog,
)
from qtextraplot._napari._vispy import register_vispy_overlays as register_qtextraplot_vispy_overlays
from qtextraplot._napari.layer_controls.qt_layer_controls_container import QtLayerControlsContainer
from qtextraplot._napari.line._vispy.canvas import VispyCanvas
from qtextraplot._napari.line.component_controls.qt_view_toolbar import QtViewLeftToolbar, QtViewRightToolbar
from qtextraplot._napari.line.layer_controls.qt_layer_buttons import QtLayerButtons, QtViewerButtons
from qtextraplot.config import CANVAS, CanvasThemes

if ty.TYPE_CHECKING:
    from pathlib import Path

    from napari_plot.viewer import ViewerModel as Viewer
    from qtpy.QtGui import QImage

register_napari_plot_vispy_overlays()
register_qtextraplot_vispy_overlays()


def as_array(name: str, canvas: CanvasThemes) -> np.ndarray:
    """Return color array."""
    from napari.utils.colormaps.standardize_color import transform_color

    color = getattr(canvas.active, name)
    return transform_color(color.as_hex())[0]


class QtViewer(QtViewerInstanceTracker, QWidget):
    """Qt view for the napari Viewer model."""

    _layers_controls_dialog = None

    def __init__(
        self,
        viewer: Viewer,
        parent=None,
        disable_controls: bool = False,
        add_toolbars: bool = True,
        allow_extraction: bool = True,
        allow_tools: bool = False,
        allow_legend: bool = True,
        connect_theme: bool = True,
        **kwargs: ty.Any,
    ):
        self._disable_controls = disable_controls
        self._theme_connected: bool = False

        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAcceptDrops(True)
        QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_UseStyleSheetPropagationInWidgetStyles, True)

        self.viewer = viewer
        # essential that these are set because we need to use the providers for in_and_out
        self._register_instance(
            _NapariQtMainWindow._instances,
            _QtMainWindow._instances,
            _QtViewer._instances,
        )
        self._qt_viewer = self._qt_window = self

        self.dims = QtDims(self.viewer.dims)
        self._controls = None
        self._layers = None
        self._layersButtons = None
        self._viewerButtons = None
        self._key_map_handler = KeymapHandler()
        self._key_map_handler.keymap_providers = [self.viewer]
        self._font_manager = QtFontManager()
        self._overlay_font = QGuiApplication.font().family()
        self._console_backlog = []
        self._console = None

        self.canvas = VispyCanvas(
            viewer=self.viewer,
            parent=self,
            key_map_handler=self._key_map_handler,
            size=self.viewer.canvas.size,
            autoswap=True,
            font_manager=self._font_manager,
            font_family=self._overlay_font,
        )
        self._welcome_widget = self.canvas.native  # we don't need welcome widget

        # this is the line that initializes any Qt-based app-model Actions that
        # were defined somewhere in the `_qt` module and imported in init_qactions
        init_napari_qactions()
        init_napari_plot_qactions()

        with suppress(IndexError):
            viewer.cursor.events.position.disconnect(viewer.update_status_from_cursor)
        viewer.cursor.events.position.connect(self.update_status_and_tooltip)

        self._on_active_change()
        self.viewer.layers.selection.events.active.connect(self._on_active_change)
        self.viewer.layers.events.inserted.connect(self._on_add_layer_change)
        # self.viewer.events.zoom.connect(self._on_update_zoom)
        # self.viewer.layers.events.removed.connect(self._remove_layer)

        # bind shortcuts stored in settings last.
        _QtViewer._bind_shortcuts(self)

        for layer in self.viewer.layers:
            self._add_layer(layer)

        self._set_layout(
            add_toolbars=add_toolbars,
            allow_extraction=allow_extraction,
            allow_tools=allow_tools,
            allow_legend=allow_legend,
            **kwargs,
        )

        self.viewer_left_toolbar.connect_toolbar()
        self.viewer_right_toolbar.connect_toolbar()

        if connect_theme:
            CANVAS.evt_theme_changed.connect(self.toggle_theme)
            self._theme_connected = True
            self.toggle_theme()  # force theme change

    def _set_layout(self, add_toolbars: bool, **kwargs):
        # set in main canvas
        # widget showing layer controls
        self.controls = QtLayerControlsContainer(self, self.viewer)
        # widget showing current layers
        self.layers = QtLayerList(self.viewer.layers)
        bind_layer_visibility_shortcut(self.layers, self.viewer.layers)
        # widget showing layer buttons (e.g. add new shape)
        self.layerButtons = QtLayerButtons(self.viewer)
        # viewer buttons to control 2d/3d, grid, transpose, etc
        self.viewerButtons = QtViewerButtons(self.viewer, self)
        # toolbar
        self.viewer_left_toolbar = QtViewLeftToolbar(self.canvas.view, self.viewer, self, **kwargs)
        self.viewer_right_toolbar = QtViewRightToolbar(self.canvas.view, self.viewer, self, **kwargs)

        image_layout = hp.make_v_layout(margin=(0, 2, 0, 2))
        image_layout.addWidget(self.canvas.native, stretch=True)

        # view widget
        main_layout = hp.make_h_layout(spacing=1 if add_toolbars else 0, margin=2, parent=self)
        main_layout.addLayout(image_layout, stretch=True)
        if add_toolbars:
            main_layout.insertWidget(0, self.viewer_left_toolbar)
            main_layout.addWidget(self.viewer_right_toolbar)
        else:
            self.viewer_left_toolbar.setVisible(False)
            self.viewer_right_toolbar.setVisible(False)
        self._release_on_destroyed(self.layers, self.controls, self.layerButtons, self.viewerButtons, self.dims)

    def _on_active_change(self):
        _QtViewer._on_active_change(self)

    def _on_add_layer_change(self, event):
        _QtViewer._on_add_layer_change(self, event)

    def _add_layer(self, layer):
        _QtViewer._add_layer(self, layer)

    def update_status_and_tooltip(self) -> None:
        """Set statusbar."""
        with suppress(Exception):
            status_and_tooltip = calc_status_from_cursor(self.viewer)
            _QtMainWindow.set_status_and_tooltip(self, status_and_tooltip)

    def toggle_theme(self, _=None):
        """Update theme."""
        self.canvas.bgcolor = as_array("canvas", CANVAS)
        self.viewer.axis.label_color = as_array("axis", CANVAS)
        self.viewer.axis.tick_color = as_array("axis", CANVAS)
        self.viewer.text_overlay.color = as_array("label", CANVAS)

    def _disconnect_theme(self) -> None:
        """Disconnect the theme signal when it is connected."""
        if not self._theme_connected:
            return
        self._theme_connected = False
        CANVAS.evt_theme_changed.disconnect(self.toggle_theme)

    @property
    def x_axis(self):
        """Return x-axis."""
        return self.canvas.x_axis

    @property
    def y_axis(self):
        """Return y-axis."""
        return self.canvas.y_axis

    @property
    def text_overlay(self):
        """Return the visual of the text overlay in the first plot cell."""
        return self.canvas._overlay_to_visual[self.viewer.text_overlay][0]

    @property
    def layer_to_visual(self):
        """Mapping of Napari layer to Vispy layer. Added for backward compatibility."""
        return self.canvas.layer_to_visual

    def _on_boxzoom(self, event):
        """Update boxzoom visibility."""
        self.viewer.span.visible = event.visible
        if not event.visible:
            self.viewer.span.position = 0, 0
        # self.viewer.boxzoom.visible = event.visible
        # if not event.visible:  # reset so next time its displayed it will be not visible to the user
        #     self.viewer.boxzoom.rect = 0, 0, 0, 0

    def _on_boxzoom_move(self, event):
        """Update boxzoom."""
        rect = event.rect
        self.viewer.span.position = rect[0], rect[1]

    def on_open_controls_dialog(self, event=None):
        """Open dialog responsible for layer settings."""
        from qtextraplot._napari.line.component_controls.qt_layers_dialog import DialogLineControls

        show_controls_dialog(self, DialogLineControls)

    def on_save_figure(self, path=None):
        """Export figure."""
        from napari._qt.dialogs.screenshot_dialog import ScreenshotDialog

        dialog = ScreenshotDialog(self.screenshot, self, history=[])
        if dialog.exec():
            pass

    def screenshot(
        self,
        path: str | Path | None = None,
        size: tuple[int, int] | None = None,
        scale: float | None = None,
        flash: bool = True,
        canvas_only: bool = False,
    ) -> np.ndarray:
        """Capture the embedded viewer or canvas, optionally saving it to a file.

        Size and scale apply only to canvas captures.
        """
        return Window.screenshot(self, path=path, flash=flash, size=size, scale=scale, canvas_only=canvas_only)

    resize_canvas = _QtViewer.resize_canvas
    # Older napari-plot viewers call resize_canvas directly during capture.
    if hasattr(_QtViewer, "_capture_view"):
        _capture_view = _QtViewer._capture_view

    def _screenshot(
        self,
        size: tuple[int, int] | None = None,
        scale: float | None = None,
        flash: bool = True,
        canvas_only: bool = False,
        fit_to_data_extent: bool = False,
    ) -> QImage:
        """Capture the widget or render the plot canvas at the requested resolution."""
        if not canvas_only:
            return Window._screenshot(self, flash=flash)

        # The embedded widget is also its own _qt_viewer, so capture the canvas directly.
        return _QtViewer._screenshot(
            self,
            size=size,
            scale=1.0 if scale is None else scale,
            flash=flash,
            fit_to_data_extent=fit_to_data_extent,
        )

    def clipboard(
        self,
        size: tuple[int, int] | None = None,
        scale: float | None = None,
        flash: bool = True,
        canvas_only: bool = False,
        fit_to_data_extent: bool = False,
    ):
        """Take a screenshot of the currently displayed screen and copy the image to the clipboard."""
        copy_screenshot_to_clipboard(
            self._screenshot,
            flash=flash,
            canvas_only=canvas_only,
            size=size,
            scale=scale,
            fit_to_data_extent=fit_to_data_extent,
        )

    def on_toggle_controls_dialog(self, _event=None) -> None:
        """Toggle between on/off state of the layer settings."""
        toggle_controls_dialog(self, self.on_open_controls_dialog)

    def enterEvent(self, event: QEvent) -> None:
        """Emit our own event when mouse enters the canvas."""
        set_mouse_over_status(self.viewer, True)
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        """Emit our own event when mouse leaves the canvas."""
        set_mouse_over_status(self.viewer, False)
        super().leaveEvent(event)

    def closeEvent(self, event):
        """Cleanup and close.

        Parameters
        ----------
        event : qtpy.QtCore.QEvent
            Event from the Qt context.
        """
        cleanup_qt_viewer(
            event,
            canvas_native=self.canvas.native,
            disconnect=self._disconnect_theme,
        )

    def keyPressEvent(self, event):
        """Called whenever a key is pressed.

        Parameters
        ----------
        event : qtpy.QtCore.QEvent
            Event from the Qt context.
        """
        if hasattr(event, "native"):
            event = event.native
        self.canvas._scene_canvas._backend._keyEvent(self.canvas._scene_canvas.events.key_press, event)
        event.accept()

    def keyReleaseEvent(self, event):
        """Called whenever a key is released.

        Parameters
        ----------
        event : qtpy.QtCore.QEvent
            Event from the Qt context.
        """
        if hasattr(event, "native"):
            event = event.native
        self.canvas._scene_canvas._backend._keyEvent(self.canvas._scene_canvas.events.key_release, event)
        event.accept()

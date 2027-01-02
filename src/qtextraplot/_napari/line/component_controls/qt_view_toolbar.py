"""Toolbar."""

import typing as ty
from weakref import ref

import qtextra.helpers as hp
from napari.utils.events import Event
from napari_plot._qt.qt_toolbar import create_tools_menu
from napari_plot.components.dragtool import DragMode
from qtextra.helpers import make_radio_btn_group, show_menu
from qtextra.widgets.qt_toolbar_mini import QtMiniToolbar
from qtpy.QtCore import Qt

try:
    from napari_plot._qt.component_controls import qt_plot_display_controls
except ModuleNotFoundError as error:
    if error.name != "napari_plot._qt.component_controls.qt_plot_display_controls":
        raise
    # napari-plot 0.4.2 does not include these controls.
    qt_plot_display_controls = None

if ty.TYPE_CHECKING:
    from napari_plot.viewer import Viewer
    from vispy.scene import Grid

    from qtextraplot._napari.line.qt_viewer import QtViewer


class QtViewLeftToolbar(QtMiniToolbar):
    """Mini toolbar."""

    default_value: float = 0.0
    default_window: float = 0.1
    default_auto_scale: bool = True

    def __init__(self, view: "Grid", viewer: "Viewer", qt_viewer: "QtViewer", **kwargs: ty.Any):
        super().__init__(parent=qt_viewer, orientation=Qt.Orientation.Vertical, add_spacer=False)
        self.ref_view: ty.Callable[[], Grid] = ref(view)
        self.ref_viewer: ty.Callable[[], Viewer] = ref(viewer)
        self.ref_qt_viewer: ty.Callable[[], QtViewer] = ref(qt_viewer)  # type: ignore[assignment]
        self.allow_tools = kwargs.get("allow_tools", False)

        self.zoom_btn = self.insert_qta_tool(
            "marker",
            tooltip="Zoom-in on region of interest",
            checkable=False,
            func=self.on_open_zoom,
        )

        if self.allow_tools:
            self.tools_zoom = self.add_qta_tool(
                "zoom",
                tooltip="Click here to enable default zoom interaction",
                checkable=True,
                func=lambda _: setattr(self.ref_viewer().drag_tool, "active", DragMode.AUTO),
                check=True,
            )
            self.tools_select_box = self.add_qta_tool(
                "rectangle",
                tooltip="Click to select data points using box shaped region of interest.",
                checkable=True,
                func=lambda _: setattr(self.ref_viewer().drag_tool, "active", DragMode.BOX_SELECT),
            )
            self.tools_select_poly = self.add_qta_tool(
                "polygon",
                tooltip="Click to select data points using lasso region of interest.",
                checkable=True,
                func=lambda _: setattr(self.ref_viewer().drag_tool, "active", DragMode.POLYGON),
            )
            self.tools_select_lasso = self.add_qta_tool(
                "lasso",
                tooltip="Click to select data points using lasso region of interest.",
                checkable=True,
                func=lambda _: setattr(self.ref_viewer().drag_tool, "active", DragMode.LASSO),
            )

            _radio_group = make_radio_btn_group(
                qt_viewer,
                [self.tools_select_lasso, self.tools_select_poly, self.tools_select_box, self.tools_zoom],
            )
            viewer.drag_tool.events.active.connect(self._on_active_tool_change)

        self.add_spacer()
        if self.itemCount() == 0:
            self.setVisible(False)

    def connect_toolbar(self) -> None:
        """Connect events."""

    def _on_active_tool_change(self, event: Event) -> None:
        """Change currently active tool."""
        if not self.allow_tools:
            return

        tool = event.value
        if tool == DragMode.BOX:
            self.tools_zoom.setChecked(True)
        elif tool == DragMode.BOX_SELECT:
            self.tools_select_box.setChecked(True)
        elif tool == DragMode.POLYGON:
            self.tools_select_poly.setChecked(True)
        elif tool == DragMode.LASSO:
            self.tools_select_lasso.setChecked(True)

    def on_open_zoom(self) -> None:
        """Open zoom dialog."""
        from qtextraplot._napari.widgets.zoom_widget import XZoomPopup

        dlg = XZoomPopup(
            self.ref_viewer(),
            self,
            default_value=self.default_value,
            default_window=self.default_window,
            default_auto_scale=self.default_auto_scale,
        )
        dlg.show_right_of_mouse()


class QtViewRightToolbar(QtMiniToolbar):
    """Qt toolbars."""

    # dialogs
    _dlg_shapes, _dlg_region = None, None

    def __init__(self, view: "Grid", viewer: "Viewer", qt_viewer: "QtViewer", **_kwargs: ty.Any):
        super().__init__(parent=qt_viewer, orientation=Qt.Orientation.Vertical, add_spacer=False)
        self.ref_qt_viewer: ty.Callable[[], QtViewer] = ref(qt_viewer)  # type: ignore[assignment]
        self.ref_viewer: ty.Callable[[], Viewer] = ref(viewer)
        self.ref_view: ty.Callable[[], Grid] = ref(view)
        self.allow_legend = _kwargs.get("allow_legend", True)

        self.layers_btn = self.add_qta_tool(
            "layers",
            tooltip="Display layer controls",
            checkable=False,
            func=qt_viewer.on_toggle_controls_dialog,
        )
        self.tools_tool_btn = self.add_qta_tool(
            "mdi6.cursor-default-click-outline",
            tooltip="Select plot interaction tool.",
            checkable=False,
            func=self._open_tools_menu,
        )
        if self.allow_legend:
            self.tools_legend_btn = self.add_qta_tool(
                "legend",
                tooltip="Show/hide legend. Right-click on the button to change legend settings.",
                checkable=True,
                check=viewer.legend.visible,
                func=self._toggle_legend_visible,
                func_menu=self.on_open_legend_config,
            )
            viewer.legend.events.visible.connect(self._sync_legend_button)
        self.tools_text_btn = self.add_qta_tool(
            "text",
            tooltip="Show/hide text label. Right-click on the button to change text settings.",
            checkable=True,
            check=viewer.text_overlay.visible,
            func=self._toggle_text_visible,
            func_menu=self.on_open_text_config,
        )
        self.tools_axes_btn = self.add_qta_tool(
            "axes",
            tooltip="Show/hide axes. Right-click on the button to change axes settings.",
            checkable=True,
            check=viewer.axis.visible,
            func=self._toggle_axes_visible,
            func_menu=self.on_open_axes_config,
        )
        self.tools_grid_btn = self.add_qta_tool(
            "coordinate_grid",
            tooltip="Show/hide plot grid lines",
            checkable=True,
            check=viewer.grid_lines.visible,
            func=self._toggle_grid_lines_visible,
            func_menu=self._open_grid_lines_controls,
        )
        if qt_plot_display_controls is not None:
            self.display_controls = qt_plot_display_controls.QtPlotDisplayControls(
                self,
                viewer,
                open_grid_settings=self.on_open_grid_config,
                open_label_settings=self.on_open_layer_labels_config,
            )
            # Place shared display controls in the same order as in the image toolbar.
            first_overlay = self.tools_legend_btn if self.allow_legend else self.tools_text_btn
            self.insert_button(self.display_controls.grid_btn, self.layout_.indexOf(first_overlay), set_size=False)
            self.insert_button(
                self.display_controls.layer_labels_btn,
                self.layout_.indexOf(self.tools_axes_btn),
                set_size=False,
            )
        self.tools_clip_btn = self.add_qta_tool(
            "screenshot",
            tooltip="Copy figure to clipboard. Right-click on the button to open export settings.",
            func=self.on_clipboard,
            func_menu=self.on_open_save_figure,
        )
        self.tools_save_btn = self.add_qta_tool(
            "save",
            tooltip="Save figure. Right-click on the button to open export settings.",
            func=qt_viewer.on_save_figure,
            func_menu=self.on_open_save_figure,
        )
        self.tools_zoomout_btn = self.add_qta_tool(
            "mdi6.fit-to-screen-outline",
            tooltip="Reset view. Right-click on the button to open camera settings.",
            func=viewer.reset_view,
            func_menu=self.on_open_camera_config,
        )
        self.tools_erase_btn = self.add_qta_tool(
            "erase",
            tooltip="Clear image",
            func=viewer.clear_canvas,
        )
        self.tools_erase_btn.hide()
        self.add_spacer()

        if self.itemCount() == 0:
            self.setVisible(False)

    def connect_toolbar(self) -> None:
        """Connect events."""
        self.ref_qt_viewer().viewer.grid_lines.events.visible.connect(
            lambda x: self.tools_grid_btn.setChecked(self.ref_qt_viewer().viewer.grid_lines.visible),
        )
        self.ref_qt_viewer().viewer.text_overlay.events.visible.connect(
            lambda x: self.tools_text_btn.setChecked(self.ref_qt_viewer().viewer.text_overlay.visible),
        )
        self.ref_qt_viewer().viewer.axis.events.visible.connect(
            lambda x: self.tools_axes_btn.setChecked(self.ref_qt_viewer().viewer.axis.visible),
        )

    def _toggle_grid_lines_visible(self, state: bool) -> None:
        self.ref_qt_viewer().viewer.grid_lines.visible = state

    def on_open_grid_config(self) -> None:
        """Open the tiled grid settings."""
        from qtextraplot._napari.component_controls.qt_grid_controls import QtGridControls

        dlg = QtGridControls(self.ref_viewer(), self.ref_qt_viewer())
        dlg.show_left_of_widget(self.display_controls.grid_btn)

    def on_open_layer_labels_config(self) -> None:
        """Open the layer label settings."""
        from qtextraplot._napari.component_controls.qt_layer_name_overlay_controls import QtLayerNameOverlayControls

        dlg = QtLayerNameOverlayControls(self.ref_viewer(), self.ref_qt_viewer())
        dlg.show_left_of_widget(self.display_controls.layer_labels_btn)

    def _toggle_legend_visible(self, state: bool) -> None:
        self.ref_qt_viewer().viewer.set_legend_visible(state)
        self._sync_legend_button()

    def _sync_legend_button(self, _event=None) -> None:
        if not self.allow_legend:
            return
        with hp.qt_signals_blocked(self.tools_legend_btn):
            self.tools_legend_btn.setChecked(self.ref_qt_viewer().viewer.legend.visible)

    def _toggle_text_visible(self, state: bool) -> None:
        self.ref_qt_viewer().viewer.text_overlay.visible = state

    def on_open_text_config(self) -> None:
        """Open text config."""
        from qtextraplot._napari.component_controls.qt_text_overlay_controls import QtTextOverlayControls

        dlg = QtTextOverlayControls(self.ref_viewer(), self.ref_qt_viewer())
        dlg.show_left_of_mouse()

    def on_open_legend_config(self) -> None:
        """Open legend config."""
        from napari_plot._qt.component_controls.qt_legend_controls import QtLegendControls

        dlg = QtLegendControls(self.ref_viewer(), self.ref_qt_viewer())
        dlg.show_left_of_widget(self.tools_legend_btn)

    def _open_grid_lines_controls(self) -> None:
        """Open grid line overlay controls beside the toolbar button."""
        from napari_plot._qt.component_controls.qt_grid_lines_controls import QtGridLinesControls

        dlg = QtGridLinesControls(self.ref_viewer(), self.ref_qt_viewer())
        dlg.show_left_of_widget(self.tools_grid_btn, x_offset=dlg.width() * 2)

    def _toggle_axes_visible(self, state: bool) -> None:
        self.ref_qt_viewer().viewer.axis.visible = state

    def _open_tools_menu(self):
        """Open menu of available tools."""
        show_menu(menu=create_tools_menu(self))

    def on_open_axes_config(self) -> None:
        """Open axes config."""
        from napari_plot._qt.component_controls.qt_axis_controls import QtAxisControls

        dlg = QtAxisControls(self.ref_viewer(), self.ref_qt_viewer())
        dlg.show_left_of_widget(self.tools_axes_btn)

    def on_open_camera_config(self) -> None:
        """Open camera config."""
        from napari_plot._qt.component_controls.qt_camera_controls import QtCameraControls

        dlg = QtCameraControls(self.ref_viewer(), self.ref_qt_viewer())
        dlg.show_left_of_widget(self.tools_zoomout_btn)

    def on_clipboard(self) -> None:
        """Copy figure to clipboard."""
        self.ref_qt_viewer().clipboard()

    def on_open_save_figure(self) -> None:
        """Show save config."""
        from qtextraplot._napari.widgets import QtScreenshotDialog

        dlg = QtScreenshotDialog(self.ref_qt_viewer(), self)
        dlg.show_above_widget(self.tools_save_btn)
